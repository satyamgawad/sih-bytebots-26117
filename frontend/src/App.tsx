import { FormEvent, type ReactNode, useEffect, useRef, useState } from "react";

type Role = "user" | "assistant";

type ChatMessage = {
  id: string;
  role: Role;
  content: string;
};

type HealthResponse = {
  status: string;
  configured_chat_model: string;
  local_only_mode: boolean;
  inference_location: string;
};

type ServiceReadiness = {
  status: "ready" | "unavailable" | "models_missing";
  detail: string;
  missing_models: string[];
};

type ReadinessResponse = {
  status: "ready" | "degraded";
  local_only_mode: boolean;
  services: Record<"ollama" | "qdrant", ServiceReadiness>;
};

type ChatResponse = {
  reply: string;
  model: string;
  inference_location: string;
  total_duration_ms: number | null;
};

type DocumentSummary = {
  document_id: string;
  original_filename: string;
  file_type: string;
  page_count: number;
  text_char_count: number;
  ingestion_status: "ready_for_rag" | "ocr_required";
  ocr_required: boolean;
  supports_ocr: boolean;
  supports_visual_analysis: boolean;
};

type IndexResponse = {
  original_filename: string;
  chunk_count: number;
  embedding_dimension: number;
  embedding_model: string;
};

type RetrievedSource = {
  document_id: string;
  filename: string;
  page_number: number;
  section: string;
  chunk_number: number;
  excerpt: string;
  score: number;
};

type KnowledgeAnswer = {
  answer: string;
  grounded: boolean;
  model: string | null;
  sources: RetrievedSource[];
};

type AgentStage = {
  stage_id: string;
  label: string;
  status: "completed" | "skipped";
  summary: string;
  tool: string | null;
};

type AgentToolCall = {
  name: string;
  status: "completed";
  duration_ms: number;
  input_summary: string;
};

type AgentRun = {
  run_id: string;
  goal: string;
  stages: AgentStage[];
  tool_calls: AgentToolCall[];
  answer: string;
  grounded: boolean;
  model: string | null;
  sources: RetrievedSource[];
};

type AgentExecutionMode = "auto" | "document_search" | "data_analysis";

type OcrDocumentResponse = {
  document_id: string;
  original_filename: string;
  engine: string;
  processed_pages: number[];
  remaining_ocr_pages: number[];
  ingestion_status: "ready_for_rag" | "ocr_required";
  text_char_count: number;
};

type VisionPageResponse = {
  document_id: string;
  original_filename: string;
  page_number: number;
  answer: string;
  model: string;
  inference_location: string;
  total_duration_ms: number;
};

type DeliverableFormat = "docx" | "xlsx" | "pptx";

type GroundedResultTable = {
  headers: string[];
  rows: string[][];
};

type GroundedResult = {
  answer: string;
  sources: Pick<RetrievedSource, "filename" | "page_number">[];
};

type GeneratedDeliverable = {
  format: DeliverableFormat;
  filename: string;
  byte_size: number;
  download_url: string;
};

type InspectionPackageResponse = {
  deliverable_id: string;
  generated_at: string;
  files: GeneratedDeliverable[];
};

type DeliverablePreviewSection = {
  title: string;
  rows: string[][];
  truncated: boolean;
};

type GeneratedDeliverablePreview = {
  format: DeliverableFormat;
  filename: string;
  sections: DeliverablePreviewSection[];
};

type InspectionPackagePreviewResponse = {
  deliverable_id: string;
  files: GeneratedDeliverablePreview[];
};

const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000").replace(/\/$/, "");
const maxVisibleHistory = 8;
function servicePillClass(service: ServiceReadiness | undefined): "online" | "warning" | "offline" | "checking" {
  if (!service) return "checking";
  return service.status === "ready" ? "online" : service.status === "models_missing" ? "warning" : "offline";
}

function servicePillLabel(name: string, service: ServiceReadiness | undefined): string {
  if (!service) return `Checking ${name}…`;
  if (service.status === "ready") return `${name} ready`;
  if (service.status === "models_missing") return `${name} models missing`;
  return `${name} unavailable`;
}

function explainLocalError(message: string): string {
  const normalized = message.trim();
  const lower = normalized.toLowerCase();
  if (lower.includes("no local documents have been indexed")) {
    return "No indexed files yet. Upload a file, wait for Ready for RAG, then click Index for RAG before asking a question.";
  }
  if (lower.includes("qdrant") && !lower.includes("docker compose")) {
    return `${normalized} Start Qdrant with: docker compose up -d qdrant`;
  }
  if (lower.includes("ollama") && !lower.includes("ollama serve")) {
    return `${normalized} Start Ollama, then confirm the configured local models with: ollama list`;
  }
  return normalized;
}

function displayApiError(detail: unknown, fallback: string): string {
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => (
        item && typeof item === "object" && "msg" in item && typeof item.msg === "string"
          ? item.msg
          : ""
      ))
      .filter(Boolean);
    if (messages.length) return messages.join(" ");
  }
  return fallback;
}

function renderInlineMarkdown(text: string): ReactNode[] {
  return text
    .split(/(\*\*[^*]+\*\*|`[^`]+`)/g)
    .filter(Boolean)
    .map((part, index) => {
      const key = `${index}-${part.slice(0, 16)}`;
      if (part.startsWith("**") && part.endsWith("**")) {
        return <strong key={key}>{part.slice(2, -2)}</strong>;
      }
      if (part.startsWith("`") && part.endsWith("`")) {
        return <code key={key}>{part.slice(1, -1)}</code>;
      }
      return <span key={key}>{part}</span>;
    });
}

function splitMarkdownTableRow(line: string): string[] {
  return line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => cell.trim());
}

function isMarkdownTableDivider(line: string): boolean {
  const cells = splitMarkdownTableRow(line);
  return cells.length > 1 && cells.every((cell) => /^:?-{3,}:?$/.test(cell));
}

function plainTextFromMarkdown(text: string): string {
  return text
    .replace(/\*\*([^*]+)\*\*/g, "$1")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/^#{1,4}\s+/gm, "")
    .replace(/^\s*[-*+]\s+/gm, "")
    .replace(/^\s*\d+[.)]\s+/gm, "")
    .trim();
}

function extractGroundedResultForExport(answer: string): {
  result_answer: string | undefined;
  result_table: GroundedResultTable | undefined;
} {
  const lines = answer.replace(/\r/g, "").split("\n");
  for (let lineIndex = 0; lineIndex < lines.length - 1; lineIndex += 1) {
    if (!lines[lineIndex].includes("|") || !isMarkdownTableDivider(lines[lineIndex + 1])) continue;
    const headers = splitMarkdownTableRow(lines[lineIndex]).map(plainTextFromMarkdown);
    const rows: string[][] = [];
    let rowIndex = lineIndex + 2;
    while (rowIndex < lines.length && lines[rowIndex].trim().includes("|")) {
      const cells = splitMarkdownTableRow(lines[rowIndex]).map(plainTextFromMarkdown);
      if (cells.length === headers.length) rows.push(cells);
      rowIndex += 1;
    }
    const prose = plainTextFromMarkdown(
      [...lines.slice(0, lineIndex), ...lines.slice(rowIndex)].join("\n"),
    );
    return {
      result_answer: prose || undefined,
      result_table: rows.length > 0 ? { headers, rows } : undefined,
    };
  }
  return { result_answer: plainTextFromMarkdown(answer) || undefined, result_table: undefined };
}

export function FormattedAnswer({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  let paragraphLines: string[] = [];
  let listItems: string[] = [];
  let listType: "ordered" | "unordered" | null = null;

  const flushParagraph = () => {
    const content = paragraphLines.join(" ").trim();
    if (content) {
      blocks.push(<p key={`paragraph-${blocks.length}`}>{renderInlineMarkdown(content)}</p>);
    }
    paragraphLines = [];
  };

  const flushList = () => {
    if (listType && listItems.length > 0) {
      const items = listItems.map((item, index) => <li key={`${index}-${item.slice(0, 20)}`}>{renderInlineMarkdown(item)}</li>);
      blocks.push(
        listType === "ordered"
          ? <ol key={`list-${blocks.length}`}>{items}</ol>
          : <ul key={`list-${blocks.length}`}>{items}</ul>,
      );
    }
    listItems = [];
    listType = null;
  };

  const lines = text.replace(/\r/g, "").split("\n");
  for (let lineIndex = 0; lineIndex < lines.length; lineIndex += 1) {
    const rawLine = lines[lineIndex];
    const line = rawLine.trim();
    if (!line) {
      flushParagraph();
      flushList();
      continue;
    }

    if (line.includes("|") && isMarkdownTableDivider(lines[lineIndex + 1] ?? "")) {
      flushParagraph();
      flushList();
      const headers = splitMarkdownTableRow(line);
      const rows: string[][] = [];
      lineIndex += 2;
      while (lineIndex < lines.length) {
        const rowLine = lines[lineIndex].trim();
        if (!rowLine || !rowLine.includes("|")) break;
        rows.push(splitMarkdownTableRow(rowLine));
        lineIndex += 1;
      }
      lineIndex -= 1;
      blocks.push(
        <div className="table-scroll" key={`table-${blocks.length}`}>
          <table>
            <thead>
              <tr>{headers.map((header, index) => <th key={`${index}-${header}`}>{renderInlineMarkdown(header)}</th>)}</tr>
            </thead>
            <tbody>
              {rows.map((row, rowIndex) => (
                <tr key={`row-${rowIndex}`}>
                  {headers.map((_, columnIndex) => (
                    <td key={`cell-${rowIndex}-${columnIndex}`}>{renderInlineMarkdown(row[columnIndex] || "—")}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }

    const heading = line.match(/^#{1,4}\s+(.+)$/);
    if (heading) {
      flushParagraph();
      flushList();
      blocks.push(<h4 key={`heading-${blocks.length}`}>{renderInlineMarkdown(heading[1])}</h4>);
      continue;
    }

    const unorderedItem = line.match(/^[-*+]\s+(.+)$/);
    const orderedItem = line.match(/^\d+[.)]\s+(.+)$/);
    if (unorderedItem || orderedItem) {
      const nextListType = orderedItem ? "ordered" : "unordered";
      flushParagraph();
      if (listType && listType !== nextListType) flushList();
      listType = nextListType;
      listItems.push((orderedItem ?? unorderedItem)![1]);
      continue;
    }

    flushList();
    paragraphLines.push(line);
  }

  flushParagraph();
  flushList();
  return <div className="formatted-answer">{blocks}</div>;
}

function SourceList({ sources }: { sources: RetrievedSource[] }) {
  return (
    <div className="source-list">
      <div className="source-list-header">
        <strong>Retrieved evidence</strong>
        <span>{sources.length} local source{sources.length === 1 ? "" : "s"}</span>
      </div>
      {sources.map((source, index) => (
        <article key={`${source.document_id}-${source.page_number}-${source.chunk_number}`}>
          <div className="source-card-heading">
            <div>
              <b>Source {index + 1} · {source.filename}</b>
              <span>{source.section || `Page ${source.page_number}`} · chunk {source.chunk_number}</span>
            </div>
            <span className="source-score">{Math.round(source.score * 100)}% match</span>
          </div>
          <details>
            <summary>View retrieved excerpt</summary>
            <p>{source.excerpt}</p>
          </details>
        </article>
      ))}
    </div>
  );
}

export default function App() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const messageListRef = useRef<HTMLDivElement>(null);
  const [draft, setDraft] = useState("");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [readiness, setReadiness] = useState<ReadinessResponse | null>(null);
  const [isRefreshingReadiness, setIsRefreshingReadiness] = useState(false);
  const [isSending, setIsSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lastReplyMeta, setLastReplyMeta] = useState<string | null>(null);
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [isUploading, setIsUploading] = useState(false);
  const [documentError, setDocumentError] = useState<string | null>(null);
  const [uploadStatus, setUploadStatus] = useState<string | null>(null);
  const [uploadInputKey, setUploadInputKey] = useState(0);
  const [indexingDocumentId, setIndexingDocumentId] = useState<string | null>(null);
  const [deletingDocumentId, setDeletingDocumentId] = useState<string | null>(null);
  const [knowledgeQuestion, setKnowledgeQuestion] = useState("");
  const [knowledgeAnswer, setKnowledgeAnswer] = useState<KnowledgeAnswer | null>(null);
  const [knowledgeError, setKnowledgeError] = useState<string | null>(null);
  const [isAskingKnowledge, setIsAskingKnowledge] = useState(false);
  const [agentGoal, setAgentGoal] = useState("");
  const [agentDocumentId, setAgentDocumentId] = useState("");
  const [agentExecutionMode, setAgentExecutionMode] = useState<AgentExecutionMode>("auto");
  const [agentRun, setAgentRun] = useState<AgentRun | null>(null);
  const [agentError, setAgentError] = useState<string | null>(null);
  const [isRunningAgent, setIsRunningAgent] = useState(false);
  const [ocringDocumentId, setOcringDocumentId] = useState<string | null>(null);
  const [visionDocumentId, setVisionDocumentId] = useState("");
  const [visionPageNumber, setVisionPageNumber] = useState("1");
  const [visionQuestion, setVisionQuestion] = useState("Summarize the visible page and identify any important safety requirements.");
  const [visionResult, setVisionResult] = useState<VisionPageResponse | null>(null);
  const [visionError, setVisionError] = useState<string | null>(null);
  const [isRunningVision, setIsRunningVision] = useState(false);
  const [searchExportFormats, setSearchExportFormats] = useState<Record<DeliverableFormat, boolean>>({
    docx: true,
    xlsx: true,
    pptx: true,
  });
  const [isExportingSearchResult, setIsExportingSearchResult] = useState(false);
  const [searchExportError, setSearchExportError] = useState<string | null>(null);
  const [searchExportStatus, setSearchExportStatus] = useState<string | null>(null);
  const [deliverableResult, setDeliverableResult] = useState<InspectionPackageResponse | null>(null);
  const [deliverablePreview, setDeliverablePreview] = useState<InspectionPackagePreviewResponse | null>(null);
  const [deliverablePreviewFormat, setDeliverablePreviewFormat] = useState<DeliverableFormat | null>(null);
  const [deliverablePreviewError, setDeliverablePreviewError] = useState<string | null>(null);
  const [isLoadingDeliverablePreview, setIsLoadingDeliverablePreview] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    fetch(`${apiBaseUrl}/api/v1/health`, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error("Backend health check failed.");
        return response.json() as Promise<HealthResponse>;
      })
      .then(setHealth)
      .catch(() => setHealth(null));
    return () => controller.abort();
  }, []);

  async function loadReadiness() {
    setIsRefreshingReadiness(true);
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 8_000);
    try {
      const response = await fetch(`${apiBaseUrl}/api/v1/readiness`, { signal: controller.signal });
      if (!response.ok) throw new Error("Local service readiness check failed.");
      setReadiness(await response.json() as ReadinessResponse);
    } catch {
      setReadiness(null);
    } finally {
      window.clearTimeout(timeout);
      setIsRefreshingReadiness(false);
    }
  }

  useEffect(() => {
    void loadReadiness();
  }, []);

  async function loadDocuments() {
    try {
      const response = await fetch(`${apiBaseUrl}/api/v1/documents`);
      if (!response.ok) throw new Error("Could not load local document inventory.");
      const inventory = (await response.json()) as DocumentSummary[];
      setDocuments(inventory);
      const visualDocuments = inventory.filter((document) => document.supports_visual_analysis);
      setVisionDocumentId((current) => (
        visualDocuments.some((document) => document.document_id === current)
          ? current
          : visualDocuments[0]?.document_id || ""
      ));
    } catch {
      setDocumentError("Document inventory is unavailable until the backend is running.");
    }
  }

  useEffect(() => {
    void loadDocuments();
  }, []);

  useEffect(() => {
    const messageList = messageListRef.current;
    if (messageList) {
      messageList.scrollTop = messageList.scrollHeight;
    }
  }, [messages.length, isSending]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const content = draft.trim();
    if (!content || isSending) return;

    const userMessage: ChatMessage = { id: crypto.randomUUID(), role: "user", content };
    const conversation = [...messages.slice(-(maxVisibleHistory - 1)), userMessage];
    setMessages((current) => [...current, userMessage]);
    setDraft("");
    setError(null);
    setLastReplyMeta(null);
    setIsSending(true);

    try {
      const response = await fetch(`${apiBaseUrl}/api/v1/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          messages: conversation.map(({ role, content: messageContent }) => ({
            role,
            content: messageContent,
          })),
        }),
      });
      const payload = (await response.json()) as ChatResponse & { detail?: string };
      if (!response.ok) throw new Error(payload.detail ?? "The local model could not respond.");

      setMessages((current) => [
        ...current,
        { id: crypto.randomUUID(), role: "assistant", content: payload.reply },
      ]);
      setLastReplyMeta(
        `${payload.model} · ${payload.inference_location.replace("_", " ")} · ${payload.total_duration_ms ?? "—"} ms`,
      );
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Unable to send message.");
    } finally {
      setIsSending(false);
    }
  }

  async function handleDocumentUpload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedFile || isUploading) return;

    setIsUploading(true);
    setDocumentError(null);
    setUploadStatus(null);
    try {
      const formData = new FormData();
      formData.append("file", selectedFile);
      const response = await fetch(`${apiBaseUrl}/api/v1/documents`, {
        method: "POST",
        body: formData,
      });
      const payload = (await response.json()) as DocumentSummary & { detail?: string };
      if (!response.ok) throw new Error(payload.detail ?? "The file could not be ingested.");

      setUploadStatus(
        payload.ocr_required
          ? `${payload.original_filename} is stored locally; local OCR is required before it can be indexed.`
          : `${payload.original_filename} is stored locally and ready for RAG indexing.`,
      );
      setSelectedFile(null);
      setUploadInputKey((current) => current + 1);
      await loadDocuments();
    } catch (uploadError) {
      setDocumentError(uploadError instanceof Error ? uploadError.message : "The file upload failed.");
    } finally {
      setIsUploading(false);
    }
  }

  async function handleIndexDocument(document: DocumentSummary) {
    if (indexingDocumentId) return;
    setIndexingDocumentId(document.document_id);
    setDocumentError(null);
    setUploadStatus(null);
    try {
      const response = await fetch(
        `${apiBaseUrl}/api/v1/knowledge-base/index/${document.document_id}`,
        { method: "POST" },
      );
      const payload = (await response.json()) as IndexResponse & { detail?: string };
      if (!response.ok) throw new Error(payload.detail ?? "The document could not be indexed.");
      setUploadStatus(
        `${payload.original_filename}: indexed ${payload.chunk_count} local chunk${payload.chunk_count === 1 ? "" : "s"} with ${payload.embedding_model}.`,
      );
    } catch (indexError) {
      setDocumentError(indexError instanceof Error ? indexError.message : "The document index failed.");
    } finally {
      setIndexingDocumentId(null);
    }
  }

  async function handleDeleteDocument(document: DocumentSummary) {
    if (deletingDocumentId || !window.confirm(`Delete “${document.original_filename}”? This permanently removes the PDF and its RAG search index.`)) return;

    setDeletingDocumentId(document.document_id);
    setDocumentError(null);
    setUploadStatus(null);
    try {
      const response = await fetch(`${apiBaseUrl}/api/v1/documents/${document.document_id}`, {
        method: "DELETE",
      });
      if (!response.ok) {
        const payload = (await response.json()) as { detail?: string };
        throw new Error(payload.detail ?? "The document could not be deleted.");
      }
      setVisionDocumentId((current) => current === document.document_id ? "" : current);
      setAgentDocumentId((current) => current === document.document_id ? "" : current);
      setUploadStatus(`${document.original_filename} was removed from this Mac and the local knowledge base.`);
      await loadDocuments();
    } catch (deleteError) {
      setDocumentError(deleteError instanceof Error ? deleteError.message : "The document could not be deleted.");
    } finally {
      setDeletingDocumentId(null);
    }
  }

  async function handleDocumentOcr(document: DocumentSummary) {
    if (ocringDocumentId) return;
    setOcringDocumentId(document.document_id);
    setDocumentError(null);
    setUploadStatus(null);
    try {
      const response = await fetch(`${apiBaseUrl}/api/v1/documents/${document.document_id}/ocr`, {
        method: "POST",
      });
      const payload = (await response.json()) as OcrDocumentResponse & { detail?: string };
      if (!response.ok) throw new Error(payload.detail ?? "Local OCR could not process this document.");
      const remaining = payload.remaining_ocr_pages.length;
      setUploadStatus(
        remaining
          ? `${payload.original_filename}: OCR completed for ${payload.processed_pages.length} page(s); ${remaining} page(s) still need attention.`
          : `${payload.original_filename}: local OCR completed. You can now index it for RAG.`,
      );
      await loadDocuments();
    } catch (ocrError) {
      setDocumentError(ocrError instanceof Error ? ocrError.message : "Local OCR could not process this document.");
    } finally {
      setOcringDocumentId(null);
    }
  }

  async function handleVisionAnalysis(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const documentId = visionDocumentId;
    const question = visionQuestion.trim();
    const pageNumber = Number.parseInt(visionPageNumber, 10);
    if (!documentId || !question || !Number.isInteger(pageNumber) || pageNumber < 1 || isRunningVision) return;

    setIsRunningVision(true);
    setVisionError(null);
    setVisionResult(null);
    try {
      const response = await fetch(`${apiBaseUrl}/api/v1/documents/${documentId}/vision`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ page_number: pageNumber, question }),
      });
      const payload = (await response.json()) as VisionPageResponse & { detail?: string };
      if (!response.ok) throw new Error(payload.detail ?? "The local vision model could not analyze this page.");
      setVisionResult(payload);
    } catch (analysisError) {
      setVisionError(analysisError instanceof Error ? analysisError.message : "The local vision model could not analyze this page.");
    } finally {
      setIsRunningVision(false);
    }
  }

  async function handleKnowledgeQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const question = knowledgeQuestion.trim();
    if (!question || isAskingKnowledge) return;

    setIsAskingKnowledge(true);
    setKnowledgeError(null);
    setKnowledgeAnswer(null);
    try {
      const response = await fetch(`${apiBaseUrl}/api/v1/knowledge-base/answer`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, top_k: 5 }),
      });
      const payload = (await response.json()) as KnowledgeAnswer & { detail?: string };
      if (!response.ok) throw new Error(payload.detail ?? "Knowledge-base retrieval failed.");
      setKnowledgeAnswer(payload);
    } catch (ragError) {
      setKnowledgeError(explainLocalError(ragError instanceof Error ? ragError.message : "Knowledge-base retrieval failed."));
    } finally {
      setIsAskingKnowledge(false);
    }
  }

  async function handleAgentRun(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const goal = agentGoal.trim();
    if (!goal || isRunningAgent) return;
    setIsRunningAgent(true);
    setAgentError(null);
    setAgentRun(null);
    try {
      const response = await fetch(`${apiBaseUrl}/api/v1/agent/runs`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          goal,
          top_k: 5,
          document_id: agentDocumentId || null,
          execution_mode: agentExecutionMode,
        }),
      });
      const payload = (await response.json()) as AgentRun & { detail?: string };
      if (!response.ok) throw new Error(payload.detail ?? "The local document agent could not finish.");
      setAgentRun(payload);
    } catch (runError) {
      setAgentError(explainLocalError(runError instanceof Error ? runError.message : "The local document agent could not finish."));
    } finally {
      setIsRunningAgent(false);
    }
  }

  async function exportGroundedResult(question: string, result: GroundedResult) {
    const formats = (Object.entries(searchExportFormats) as [DeliverableFormat, boolean][])
      .filter(([, selected]) => selected)
      .map(([format]) => format);
    if (!formats.length || isExportingSearchResult) return;

    const exportedResult = extractGroundedResultForExport(result.answer);
    if (!exportedResult.result_answer && !exportedResult.result_table) {
      setSearchExportError("There is no visible grounded answer to export yet.");
      return;
    }

    const sourceKeys = new Set<string>();
    const sources = result.sources.filter((source) => {
      const key = `${source.filename}:${source.page_number}`;
      if (sourceKeys.has(key)) return false;
      sourceKeys.add(key);
      return true;
    }).map((source) => ({ filename: source.filename, page_number: source.page_number }));

    setIsExportingSearchResult(true);
    setSearchExportError(null);
    setSearchExportStatus(null);
    setDeliverableResult(null);
    setDeliverablePreview(null);
    setDeliverablePreviewFormat(null);
    setDeliverablePreviewError(null);
    try {
      const response = await fetch(`${apiBaseUrl}/api/v1/deliverables/inspection-package`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: `Search result - ${question.replace(/\s+/g, " ").slice(0, 90)}`,
          summary: question,
          findings: ["Grounded local search result exported exactly as displayed in this workspace."],
          recommendations: [],
          sources,
          formats,
          ...exportedResult,
        }),
      });
      const payload = (await response.json()) as InspectionPackageResponse & { detail?: unknown };
      if (!response.ok) throw new Error(displayApiError(payload.detail, "The displayed result could not be exported."));
      setDeliverableResult(payload);
      await loadDeliverablePreview(payload.deliverable_id);
      setSearchExportStatus("Your result is ready. Review the real file in the Reports panel before downloading it.");
      window.requestAnimationFrame(() => document.getElementById("reports")?.scrollIntoView({ behavior: "smooth", block: "start" }));
    } catch (exportError) {
      setSearchExportError(
        exportError instanceof Error ? exportError.message : "The grounded result could not be exported.",
      );
    } finally {
      setIsExportingSearchResult(false);
    }
  }

  async function loadDeliverablePreview(deliverableId: string) {
    setIsLoadingDeliverablePreview(true);
    setDeliverablePreviewError(null);
    try {
      const response = await fetch(`${apiBaseUrl}/api/v1/deliverables/${deliverableId}/preview`);
      const payload = (await response.json()) as InspectionPackagePreviewResponse & { detail?: unknown };
      if (!response.ok) throw new Error(displayApiError(payload.detail, "The generated files could not be previewed."));
      setDeliverablePreview(payload);
      setDeliverablePreviewFormat(payload.files[0]?.format ?? null);
    } catch (previewError) {
      setDeliverablePreview(null);
      setDeliverablePreviewError(
        previewError instanceof Error ? previewError.message : "The generated files could not be previewed.",
      );
    } finally {
      setIsLoadingDeliverablePreview(false);
    }
  }

  const readyDocumentCount = documents.filter((document) => !document.ocr_required).length;
  const selectedDeliverablePreview = deliverablePreview?.files.find(
    (file) => file.format === deliverablePreviewFormat,
  ) ?? deliverablePreview?.files[0] ?? null;
  return (
    <main className="workspace-shell">
      <header className="topbar">
        <div className="title-group">
          <p className="eyebrow">SIH 2026 · LOCAL-ONLY PROTOTYPE</p>
          <h1>Sovereign AI Workbench</h1>
          <p className="hero-copy">A local-first workspace for document evidence, controlled tools, and review-ready outputs.</p>
        </div>
        <div className="status-stack">
          <div className={`status-pill ${health ? "online" : "offline"}`}>
            <span aria-hidden="true" />
            {health ? "Local backend reachable" : "Backend unavailable"}
          </div>
          <div className={`status-pill ${servicePillClass(readiness?.services.ollama)}`} title={readiness?.services.ollama.detail}>
            <span aria-hidden="true" />
            {servicePillLabel("Ollama", readiness?.services.ollama)}
          </div>
          <div className={`status-pill ${servicePillClass(readiness?.services.qdrant)}`} title={readiness?.services.qdrant.detail}>
            <span aria-hidden="true" />
            {servicePillLabel("Qdrant", readiness?.services.qdrant)}
          </div>
          <span className="local-chip">Cloud fallback disabled</span>
          <button type="button" className="status-refresh" onClick={() => void loadReadiness()} disabled={isRefreshingReadiness}>
            {isRefreshingReadiness ? "Checking services…" : "Refresh services"}
          </button>
        </div>
      </header>

      <section className="workspace-overview" aria-label="Workbench overview">
        <div className="overview-intro">
          <p className="panel-label">Operational overview</p>
          <h2>Evidence in. Local processing. Reviewable results.</h2>
          <p>Every feature below exposes its real local boundary and status. Nothing here represents hidden model reasoning.</p>
        </div>
        <div className="metric-grid">
          <article>
            <span>Documents ready</span>
            <strong>{readyDocumentCount}<small> / {documents.length}</small></strong>
            <em>{documents.some((document) => document.ocr_required) ? "OCR review pending" : "Ready for retrieval"}</em>
          </article>
          <article>
            <span>Export formats</span>
            <strong>3</strong>
            <em>DOCX · XLSX · PPTX</em>
          </article>
        </div>
      </section>

      <nav className="workspace-nav" aria-label="Workbench sections">
        <a href="#assistant">Assistant</a>
        <a href="#documents">Documents</a>
        <a href="#analysis">Page analysis</a>
        <a href="#knowledge">Knowledge base</a>
        <a href="#agent">Agent workflow</a>
        <a href="#reports">Reports</a>
      </nav>

      <section className="chat-layout" aria-label="Local chat workspace">
        <aside className="context-panel">
          <section className="documents-panel" id="documents" aria-labelledby="documents-heading">
            <p className="panel-label">Start here</p>
            <h2 id="documents-heading">Upload and index files</h2>
            <form onSubmit={handleDocumentUpload} className="upload-form">
              <input
                key={uploadInputKey}
                type="file"
                accept=".pdf,.docx,.xlsx,.csv,.pptx,.png,.jpg,.jpeg,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,text/csv,application/vnd.openxmlformats-officedocument.presentationml.presentation,image/png,image/jpeg"
                onChange={(event) => setSelectedFile(event.target.files?.[0] ?? null)}
                disabled={isUploading}
              />
              <button type="submit" disabled={!selectedFile || isUploading}>
                {isUploading ? "Ingesting…" : "Upload file"}
              </button>
            </form>
            <p className="upload-hint">PDF, DOCX, XLSX, CSV, PPTX, PNG, JPG, JPEG · max 50 MB · stored on this machine. Delete removes the file and its search index.</p>
            {documentError && <p className="document-error" role="alert">{documentError}</p>}
            {uploadStatus && <p className="upload-status" role="status">{uploadStatus}</p>}
            <div className="document-list">
              {documents.length === 0 && <p className="empty-documents">No local files uploaded yet.</p>}
              {documents.map((document) => (
                <article className="document-item" key={document.document_id}>
                  <strong title={document.original_filename}>{document.original_filename}</strong>
                  <span>{document.file_type} · {document.page_count} part{document.page_count === 1 ? "" : "s"} · {document.text_char_count} chars</span>
                  <em className={document.ocr_required ? "needs-ocr" : "ready"}>
                    {document.ocr_required ? "OCR required" : "Ready for RAG"}
                  </em>
                  <div className="document-actions">
                    {document.ocr_required && document.supports_ocr && (
                      <button
                        type="button"
                        className="index-button"
                        onClick={() => void handleDocumentOcr(document)}
                        disabled={ocringDocumentId !== null || deletingDocumentId !== null}
                      >
                        {ocringDocumentId === document.document_id ? "Running OCR…" : "Run local OCR"}
                      </button>
                    )}
                    <button
                      type="button"
                      className="index-button"
                      onClick={() => void handleIndexDocument(document)}
                      disabled={document.ocr_required || indexingDocumentId !== null || deletingDocumentId !== null}
                    >
                      {indexingDocumentId === document.document_id ? "Indexing…" : "Index for RAG"}
                    </button>
                    <button
                      type="button"
                      className="delete-button"
                      onClick={() => void handleDeleteDocument(document)}
                      disabled={deletingDocumentId !== null || indexingDocumentId !== null || ocringDocumentId !== null}
                    >
                      {deletingDocumentId === document.document_id ? "Removing…" : "Delete"}
                    </button>
                  </div>
                </article>
              ))}
            </div>
          </section>

          <section className="vision-panel" id="analysis" aria-labelledby="vision-heading">
            <p className="panel-label">Local multimodal analysis</p>
            <h2 id="vision-heading">Ask about a PDF page or image</h2>
            <form onSubmit={handleVisionAnalysis} className="vision-form">
              <label>
                Document
                <select
                  value={visionDocumentId}
                  onChange={(event) => setVisionDocumentId(event.target.value)}
                  disabled={isRunningVision || !documents.some((document) => document.supports_visual_analysis)}
                >
                  {!documents.some((document) => document.supports_visual_analysis) && <option value="">Upload a PDF or image first</option>}
                  {documents.filter((document) => document.supports_visual_analysis).map((document) => (
                    <option key={document.document_id} value={document.document_id}>{document.original_filename}</option>
                  ))}
                </select>
              </label>
              <label>
                Page
                <input
                  type="number"
                  min="1"
                  value={visionPageNumber}
                  onChange={(event) => setVisionPageNumber(event.target.value)}
                  disabled={isRunningVision}
                />
              </label>
              <textarea
                value={visionQuestion}
                onChange={(event) => setVisionQuestion(event.target.value)}
                maxLength={2000}
                rows={4}
                disabled={isRunningVision || !documents.some((document) => document.supports_visual_analysis)}
              />
              <button type="submit" disabled={isRunningVision || !visionDocumentId || !visionQuestion.trim()}>
                {isRunningVision ? "Analyzing locally…" : "Analyze page locally"}
              </button>
            </form>
            <p className="upload-hint">The page image stays on this Mac and is deleted as soon as the local model answers.</p>
            {visionError && <p className="document-error" role="alert">{visionError}</p>}
          </section>

          <section className="deliverable-panel" id="reports" aria-labelledby="deliverable-heading">
            <p className="panel-label">Saved results</p>
            <h2 id="deliverable-heading">Preview and download</h2>
            <p className="upload-hint">Use Save this answer or Save this page result. Your generated DOCX, XLSX, and PPTX files appear here for review before download.</p>
            {deliverableResult && (
              <div className="deliverable-result" aria-live="polite">
                <strong>Package generated · review the actual file before downloading</strong>
                {isLoadingDeliverablePreview && <p>Preparing the local file preview…</p>}
                {deliverablePreviewError && (
                  <div>
                    <p className="document-error" role="alert">{deliverablePreviewError}</p>
                    <button type="button" onClick={() => void loadDeliverablePreview(deliverableResult.deliverable_id)}>
                      Try preview again
                    </button>
                  </div>
                )}
                {selectedDeliverablePreview && (
                  <section className="report-preview" aria-labelledby="report-preview-heading">
                    <div className="report-preview-heading">
                      <div>
                        <p className="panel-label">Actual generated file</p>
                        <h3 id="report-preview-heading">{selectedDeliverablePreview.filename}</h3>
                      </div>
                    </div>
                    {deliverablePreview && deliverablePreview.files.length > 1 && (
                      <div className="preview-format-tabs" aria-label="Generated file previews">
                        {deliverablePreview.files.map((file) => (
                          <button
                            type="button"
                            className={file.format === selectedDeliverablePreview.format ? "active" : ""}
                            key={file.format}
                            onClick={() => setDeliverablePreviewFormat(file.format)}
                          >
                            {file.format.toUpperCase()}
                          </button>
                        ))}
                      </div>
                    )}
                    {selectedDeliverablePreview.sections.map((section) => {
                      const isSpreadsheet = selectedDeliverablePreview.format === "xlsx";
                      const [header, ...body] = section.rows;
                      const rows = isSpreadsheet ? body : section.rows;
                      return (
                        <div className="report-preview-section" key={section.title}>
                          <strong>{section.title}</strong>
                          {section.rows.length ? (
                            <div className="report-preview-table">
                              <table>
                                {isSpreadsheet && header && (
                                  <thead><tr>{header.map((cell, index) => <th key={`${section.title}-header-${index}`}>{cell}</th>)}</tr></thead>
                                )}
                                <tbody>
                                  {rows.map((row, rowIndex) => (
                                    <tr key={`${section.title}-${rowIndex}`}>
                                      {row.map((cell, cellIndex) => <td key={`${section.title}-${rowIndex}-${cellIndex}`}>{cell}</td>)}
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          ) : <p>No visible content in this section.</p>}
                          {section.truncated && <p>Preview shortened; download the file to view the remaining content.</p>}
                        </div>
                      );
                    })}
                    <p className="report-preview-note">This preview was parsed from the generated local {selectedDeliverablePreview.format.toUpperCase()} file, not copied from the form.</p>
                  </section>
                )}
                {selectedDeliverablePreview && (
                  <div className="deliverable-downloads">
                    {deliverableResult.files.map((file) => (
                      <a key={file.format} href={`${apiBaseUrl}${file.download_url}`} target="_blank" rel="noreferrer" download>
                        Download {file.filename} ({Math.max(1, Math.round(file.byte_size / 1024))} KB)
                      </a>
                    ))}
                  </div>
                )}
              </div>
            )}
          </section>

          <section className="knowledge-panel" id="knowledge" aria-labelledby="knowledge-heading">
            <p className="panel-label">Local knowledge base</p>
            <h2 id="knowledge-heading">Grounded question</h2>
            <form onSubmit={handleKnowledgeQuestion} className="knowledge-form">
              <textarea
                value={knowledgeQuestion}
                onChange={(event) => setKnowledgeQuestion(event.target.value)}
                placeholder="Ask about an indexed document…"
                maxLength={2000}
                rows={3}
                disabled={isAskingKnowledge}
              />
              <button type="submit" disabled={isAskingKnowledge || !knowledgeQuestion.trim()}>
                {isAskingKnowledge ? "Retrieving…" : "Answer from sources"}
              </button>
            </form>
            <p className="upload-hint">For sorting, filtering, totals, counts, or averages in XLSX/CSV files, use <strong>Agent workspace</strong>. Grounded questions search document text; they do not calculate or sort data.</p>
            {knowledgeError && <p className="document-error" role="alert">{knowledgeError}</p>}
          </section>

          <section className="agent-panel" id="agent" aria-labelledby="agent-heading">
            <p className="panel-label">Agent workspace</p>
            <h2 id="agent-heading">Search documents or analyze data</h2>
            <p className="agent-guidance">Choose a local spreadsheet for no-code data analysis, or search indexed documents. PDF/image questions belong in Local multimodal analysis, so the same feature is not shown twice.</p>
            <form onSubmit={handleAgentRun} className="agent-form">
              <label>
                Selected file (optional for document search)
                <select
                  value={agentDocumentId}
                  onChange={(event) => setAgentDocumentId(event.target.value)}
                  disabled={isRunningAgent}
                >
                  <option value="">Search every indexed document</option>
                  {documents.map((document) => (
                    <option key={document.document_id} value={document.document_id}>
                      {document.original_filename} ({document.file_type})
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Task type
                <select
                  value={agentExecutionMode}
                  onChange={(event) => setAgentExecutionMode(event.target.value as AgentExecutionMode)}
                  disabled={isRunningAgent}
                >
                  <option value="auto">Let the agent choose the approved tool</option>
                  <option value="document_search">Search indexed documents</option>
                  <option value="data_analysis">Analyze selected XLSX or CSV data</option>
                </select>
              </label>
              <textarea
                value={agentGoal}
                onChange={(event) => setAgentGoal(event.target.value)}
                placeholder="Example: State this report's purpose using the local documents."
                maxLength={2000}
                rows={4}
                disabled={isRunningAgent}
              />
              <button type="submit" disabled={isRunningAgent || !agentGoal.trim()}>
                {isRunningAgent ? "Running workflow…" : "Run local agent"}
              </button>
            </form>
            <p className="upload-hint">For XLSX/CSV try: “average age by city”, “count by status”, “sort performance grade in descending order”, or “show rows where age is greater than 25”. No Python knowledge is required. Stages are safe summaries of executed work, not private model reasoning.</p>
            {agentError && <p className="document-error" role="alert">{agentError}</p>}
          </section>
        </aside>

        <div className="assistant-column">
        <section className="chat-card" id="assistant" aria-labelledby="chat-heading">
          <div className="chat-heading">
            <div>
              <p className="panel-label">Conversation</p>
              <h2 id="chat-heading">Ask the local assistant</h2>
            </div>
            <div className="chat-state">
              <span>Local model only</span>
              {lastReplyMeta && <small>{lastReplyMeta}</small>}
            </div>
          </div>

          <div className="message-list" aria-live="polite" ref={messageListRef}>
            {messages.length === 0 && (
              <div className="empty-state">
                <p>Start a local conversation.</p>
                <span>Ask a general question, or upload and index a document to ask grounded questions about it.</span>
              </div>
            )}
            {messages.map((message) => (
              <article className={`message ${message.role}`} key={message.id}>
                <p>{message.role === "user" ? "You" : "Local assistant"}</p>
                {message.role === "assistant" ? <FormattedAnswer text={message.content} /> : <div>{message.content}</div>}
              </article>
            ))}
            {isSending && <p className="typing">The configured local model is responding…</p>}
          </div>

          {error && <p className="error" role="alert">{error}</p>}
          <form onSubmit={handleSubmit} className="composer">
            <label htmlFor="message">Message</label>
            <textarea
              id="message"
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              placeholder="Ask a general question…"
              maxLength={8000}
              rows={3}
              disabled={isSending}
            />
            <div className="composer-footer">
              <span>Messages are sent to the configured local Ollama model.</span>
              <button type="submit" disabled={isSending || !draft.trim()}>
                {isSending ? "Generating…" : "Send"}
              </button>
            </div>
          </form>
        </section>

        {(knowledgeAnswer || agentRun || visionResult) && (
          <section className="tool-results-card" aria-labelledby="tool-results-heading">
            <div className="tool-results-heading">
              <div>
                <p className="panel-label">Separate workspace</p>
                <h2 id="tool-results-heading">Tool results</h2>
              </div>
              <span>RAG · Agent · Multimodal</span>
            </div>
          {knowledgeAnswer && (
            <section className="knowledge-result" aria-live="polite">
              <p className="panel-label">Knowledge-base answer</p>
              <FormattedAnswer text={knowledgeAnswer.answer} />
              {knowledgeAnswer.grounded ? (
                <>
                  <SourceList sources={knowledgeAnswer.sources} />
                  <div className="grounded-export">
                    <div>
                      <strong>Save this answer</strong>
                      <p>Creates a DOCX, XLSX, or PPTX from this exact answer and its local source pages. It does not ask the AI again.</p>
                    </div>
                    <div className="format-options" aria-label="Formats for this grounded result">
                      {(["docx", "xlsx", "pptx"] as DeliverableFormat[]).map((format) => (
                        <label key={format}>
                          <input
                            type="checkbox"
                            checked={searchExportFormats[format]}
                            onChange={(event) => setSearchExportFormats((current) => ({ ...current, [format]: event.target.checked }))}
                            disabled={isExportingSearchResult}
                          />
                          {format.toUpperCase()}
                        </label>
                      ))}
                    </div>
                    <button
                      type="button"
                      onClick={() => void exportGroundedResult(knowledgeQuestion.trim(), knowledgeAnswer)}
                      disabled={isExportingSearchResult || !Object.values(searchExportFormats).some(Boolean)}
                    >
                      {isExportingSearchResult ? "Preparing file preview…" : "Save this answer"}
                    </button>
                    {searchExportError && <p className="document-error" role="alert">{searchExportError}</p>}
                    {searchExportStatus && <p className="upload-status">{searchExportStatus}</p>}
                  </div>
                </>
              ) : (
                <p className="no-sources">No sources met the local relevance threshold.</p>
              )}
            </section>
          )}
          {agentRun && (
            <section className="agent-result" aria-live="polite">
              <p className="panel-label">Agent run · {agentRun.run_id.slice(0, 8)}</p>
              <h3>{agentRun.goal}</h3>
              <ol className="agent-stage-list">
                {agentRun.stages.map((stage) => (
                  <li className={stage.status} key={stage.stage_id}>
                    <div>
                      <strong>{stage.status === "completed" ? "✓" : "–"} {stage.label}</strong>
                      {stage.tool && <span>Tool: {stage.tool.replaceAll("_", " ")}</span>}
                    </div>
                    <p>{stage.summary}</p>
                  </li>
                ))}
              </ol>
              <div className="tool-call-list">
                <strong>Executed tools</strong>
                {agentRun.tool_calls.map((toolCall) => (
                  <article key={toolCall.name}>
                    <b>✓ {toolCall.name.replaceAll("_", " ")}</b>
                    <span>{toolCall.status} · {toolCall.duration_ms.toFixed(2)} ms</span>
                    <p>{toolCall.input_summary}</p>
                  </article>
                ))}
              </div>
              <div className="agent-final-answer">
                <div className="answer-heading">
                  <strong>Final result{agentRun.model ? ` · ${agentRun.model}` : ""}</strong>
                  <span>{agentRun.grounded ? "Evidence-backed" : "No matching evidence"}</span>
                </div>
                <FormattedAnswer text={agentRun.answer} />
              </div>
              {agentRun.grounded ? (
                <>
                  <SourceList sources={agentRun.sources} />
                  <div className="grounded-export">
                    <div>
                      <strong>Save this agent result</strong>
                      <p>Creates files from this evidence-backed result and its local source pages. It does not run the agent again.</p>
                    </div>
                    <div className="format-options" aria-label="Formats for this agent result">
                      {(["docx", "xlsx", "pptx"] as DeliverableFormat[]).map((format) => (
                        <label key={format}>
                          <input
                            type="checkbox"
                            checked={searchExportFormats[format]}
                            onChange={(event) => setSearchExportFormats((current) => ({ ...current, [format]: event.target.checked }))}
                            disabled={isExportingSearchResult}
                          />
                          {format.toUpperCase()}
                        </label>
                      ))}
                    </div>
                    <button
                      type="button"
                      onClick={() => void exportGroundedResult(agentRun.goal, agentRun)}
                      disabled={isExportingSearchResult || !Object.values(searchExportFormats).some(Boolean)}
                    >
                      {isExportingSearchResult ? "Preparing file preview…" : "Save this agent result"}
                    </button>
                    {searchExportError && <p className="document-error" role="alert">{searchExportError}</p>}
                    {searchExportStatus && <p className="upload-status">{searchExportStatus}</p>}
                  </div>
                </>
              ) : (
                <p className="no-sources">No sources met the local relevance threshold.</p>
              )}
            </section>
          )}
          {visionResult && (
            <section className="vision-result" aria-live="polite">
              <p className="panel-label">Local vision result</p>
              <strong>{visionResult.original_filename} · page {visionResult.page_number}</strong>
              <small>{visionResult.model} · {visionResult.inference_location.replace("_", " ")} · {visionResult.total_duration_ms.toFixed(2)} ms</small>
              <FormattedAnswer text={visionResult.answer} />
              <div className="grounded-export">
                <div>
                  <strong>Save this page result</strong>
                  <p>Creates a DOCX, XLSX, or PPTX from this displayed table and the analyzed local file/page. It does not analyze the page again.</p>
                </div>
                <div className="format-options" aria-label="Formats for this page result">
                  {(["docx", "xlsx", "pptx"] as DeliverableFormat[]).map((format) => (
                    <label key={format}>
                      <input
                        type="checkbox"
                        checked={searchExportFormats[format]}
                        onChange={(event) => setSearchExportFormats((current) => ({ ...current, [format]: event.target.checked }))}
                        disabled={isExportingSearchResult}
                      />
                      {format.toUpperCase()}
                    </label>
                  ))}
                </div>
                <button
                  type="button"
                  onClick={() => void exportGroundedResult(
                    `Page analysis: ${visionResult.original_filename}, page ${visionResult.page_number}`,
                    {
                      answer: visionResult.answer,
                      sources: [{ filename: visionResult.original_filename, page_number: visionResult.page_number }],
                    },
                  )}
                  disabled={isExportingSearchResult || !Object.values(searchExportFormats).some(Boolean)}
                >
                  {isExportingSearchResult ? "Preparing file preview…" : "Save this page result"}
                </button>
                {searchExportError && <p className="document-error" role="alert">{searchExportError}</p>}
                {searchExportStatus && <p className="upload-status">{searchExportStatus}</p>}
              </div>
            </section>
          )}
          </section>
        )}
        </div>
      </section>
    </main>
  );
}
