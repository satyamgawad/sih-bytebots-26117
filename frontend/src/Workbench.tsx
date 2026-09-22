import { FormEvent, useEffect, useRef, useState } from "react";
import { FormattedAnswer } from "./App";

type FileRecord = { document_id: string; original_filename: string; file_type: string; page_count: number; ocr_required: boolean; indexed: boolean; supports_visual_analysis: boolean; supports_ocr: boolean };
type Table = { headers: string[]; rows: string[][]; total_rows?: number };
type Source = { filename: string; section?: string; page_number?: number; excerpt?: string; score?: number };
type Result = { result_id: string; question: string; answer: string; table: Table | null; table_error?: string; sources: Source[]; steps: { label: string; duration_ms?: number }[]; statistics: Record<string, string>; mode: string; duration_ms: number };
type Artifact = { format: string; filename: string; download_url: string; byte_size: number; total_rows: number; sections: { title: string; rows: string[][]; truncated: boolean }[]; preview_limited: boolean };
type Message = { id: string; role: "user" | "assistant"; content: string; result?: Result; artifacts?: Artifact[]; error?: string; progress?: string };
type Conversation = { id: string; title: string; messages: Message[]; documentId: string };
type Schema = { sheets: string[]; sheet_name: string; headers: string[]; row_count: number; preview: string[][] };
type Ready = { status: string; services: Record<string, { status: string; detail: string }> };
const api = (import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000").replace(/\/$/, "");
const historyKey = "sih.conversations.v2";
const fresh = (): Conversation => ({ id: crypto.randomUUID(), title: "New conversation", messages: [], documentId: "" });

function readHistory(): Conversation[] {
  try {
    const saved = JSON.parse(localStorage.getItem(historyKey) ?? "null");
    if (Array.isArray(saved) && saved.length && saved.every(c => typeof c.id === "string" && Array.isArray(c.messages))) return saved.map(c => ({ ...c, messages: c.messages.map((m: Message) => m.progress ? { ...m, progress: undefined, error: "The previous request was interrupted. You can ask again." } : m) }));
  } catch { /* A blocked or damaged browser store must not prevent startup. */ }
  return [fresh()];
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`${api}${path}`, options);
  const payload = await response.json();
  if (!response.ok) {
    const detail = payload.detail;
    throw new Error(typeof detail === "string" ? detail : Array.isArray(detail) ? detail.map(d => d.msg).join(" ") : "The request failed. Please retry.");
  }
  return payload;
}

function DataTable({ table }: { table: Table }) {
  return <div className="wb-table"><table><thead><tr>{table.headers.map((h, i) => <th key={i} scope="col">{h}</th>)}</tr></thead>
    <tbody>{table.rows.map((row, i) => <tr key={i}>{table.headers.map((_, j) => <td key={j}>{row[j] || "—"}</td>)}</tr>)}</tbody></table>
    {!table.rows.length && <p>No matching rows.</p>}</div>;
}

export default function Workbench() {
  const [conversations, setConversations] = useState<Conversation[]>(readHistory);
  const [activeId, setActiveId] = useState(() => conversations[0].id);
  const conversation = conversations.find(c => c.id === activeId) ?? conversations[0];
  const [files, setFiles] = useState<FileRecord[]>([]);
  const [fileSearch, setFileSearch] = useState("");
  const [fileStatus, setFileStatus] = useState<Record<string, string>>({});
  const [fileError, setFileError] = useState("");
  const [busyFiles, setBusyFiles] = useState(false);
  const [question, setQuestion] = useState("");
  const [mode, setMode] = useState("auto");
  const [page, setPage] = useState(1);
  const [sheet, setSheet] = useState("");
  const [headerRow, setHeaderRow] = useState("");
  const [schema, setSchema] = useState<Schema | null>(null);
  const [schemaError, setSchemaError] = useState("");
  const [sheetOptions, setSheetOptions] = useState<string[]>([]);
  const [loadingSchema, setLoadingSchema] = useState(false);
  const [running, setRunning] = useState(false);
  const [exporting, setExporting] = useState("");
  const [ready, setReady] = useState<Ready | null>(null);
  const [backendError, setBackendError] = useState("");
  const [historyError, setHistoryError] = useState("");
  const [elapsed, setElapsed] = useState(0);
  const [plan, setPlan] = useState<string[]>([]);
  const abort = useRef<AbortController | null>(null);
  const runId = useRef("");
  const feed = useRef<HTMLDivElement>(null);
  const selectedFile = files.find(f => f.document_id === conversation.documentId);
  const isData = !!selectedFile && ["CSV", "XLSX"].includes(selectedFile.file_type);

  const updateConversation = (id: string, change: (c: Conversation) => Conversation) => setConversations(current => current.map(c => c.id === id ? change(c) : c));
  const updateMessage = (cid: string, id: string, change: Partial<Message> | ((m: Message) => Message)) => updateConversation(cid, c => ({ ...c, messages: c.messages.map(m => m.id === id ? typeof change === "function" ? change(m) : { ...m, ...change } : m) }));

  useEffect(() => {
    const timer = window.setTimeout(() => { try {
      localStorage.setItem(historyKey, JSON.stringify(conversations));
      setHistoryError("");
    } catch { setHistoryError("Browser storage is full or unavailable. New conversation changes cannot be saved after refresh."); } }, 150);
    return () => window.clearTimeout(timer);
  }, [conversations]);

  useEffect(() => { void loadFiles(); void checkServices(); }, []);
  useEffect(() => {
    const element = feed.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [conversation.messages, activeId]);
  useEffect(() => {
    if (!running) return;
    const started = Date.now();
    const timer = window.setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 1000);
    return () => window.clearInterval(timer);
  }, [running]);
  useEffect(() => { setSheet(""); setSheetOptions([]); setHeaderRow(""); setPage(1); setPlan([]); }, [conversation.documentId]);
  useEffect(() => {
    setSchema(null); setSchemaError("");
    if (!isData) return;
    const controller = new AbortController();
    setLoadingSchema(true);
    const params = new URLSearchParams();
    if (sheet) params.set("sheet_name", sheet);
    if (headerRow) params.set("header_row", headerRow);
    request<Schema>(`/api/v1/assistant/documents/${conversation.documentId}/schema?${params}`, { signal: controller.signal })
      .then(data => { setSchema(data); setSheetOptions(data.sheets); }).catch(error => { if (!controller.signal.aborted) setSchemaError(error.message); })
      .finally(() => { if (!controller.signal.aborted) setLoadingSchema(false); });
    return () => controller.abort();
  }, [conversation.documentId, sheet, headerRow, isData]);

  async function checkServices() {
    try { setReady(await request<Ready>("/api/v1/readiness")); setBackendError(""); }
    catch { setReady(null); setBackendError("Backend is unavailable. Start the backend, then click Check connection."); }
  }

  async function loadFiles() {
    try { setFiles(await request<FileRecord[]>("/api/v1/documents")); }
    catch (error) { setFileError((error as Error).message); }
  }

  async function upload(selected: FileList | null) {
    if (!selected || busyFiles) return;
    setBusyFiles(true); setFileError("");
    for (const file of Array.from(selected)) {
      setFileStatus(s => ({ ...s, [file.name]: "Uploading…" }));
      try {
        if (file.size > 50 * 1024 * 1024) throw new Error("Maximum size is 50 MB per file.");
        const form = new FormData(); form.append("file", file);
        const record = await request<FileRecord>("/api/v1/documents", { method: "POST", body: form });
        setFileStatus(s => ({ ...s, [file.name]: record.original_filename !== file.name ? `Already stored as ${record.original_filename}` : "Stored (identical files are reused)" }));
        updateConversation(activeId, c => ({ ...c, documentId: record.document_id }));
      } catch (error) { setFileStatus(s => ({ ...s, [file.name]: `Failed: ${(error as Error).message}` })); }
    }
    await loadFiles(); setBusyFiles(false);
  }

  async function prepare(file: FileRecord) {
    setBusyFiles(true); setFileError("");
    try {
      if (file.ocr_required) {
        setFileStatus(s => ({ ...s, [file.original_filename]: "Reading scanned text…" }));
        await request(`/api/v1/documents/${file.document_id}/ocr`, { method: "POST" });
      }
      setFileStatus(s => ({ ...s, [file.original_filename]: "Preparing for questions…" }));
      await request(`/api/v1/knowledge-base/index/${file.document_id}`, { method: "POST" });
      setFileStatus(s => ({ ...s, [file.original_filename]: "Ready for questions" }));
    } catch (error) { setFileStatus(s => ({ ...s, [file.original_filename]: `Failed: ${(error as Error).message}` })); }
    finally { await loadFiles(); setBusyFiles(false); }
  }

  async function remove(file: FileRecord) {
    if (!window.confirm(`Delete ${file.original_filename} and its search index? Previously saved answers and exports will remain.`)) return;
    setBusyFiles(true);
    try {
      const response = await fetch(`${api}/api/v1/documents/${file.document_id}`, { method: "DELETE" });
      if (!response.ok) { const body = await response.json(); throw new Error(body.detail ?? "Could not delete this file."); }
      setConversations(cs => cs.map(c => c.documentId === file.document_id ? { ...c, documentId: "" } : c));
      await loadFiles();
    } catch (error) { setFileError((error as Error).message); }
    finally { setBusyFiles(false); }
  }

  async function previewPlan() {
    try {
      const response = await request<{ steps: string[] }>("/api/v1/assistant/data-plan", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ document_id: conversation.documentId, question, sheet_name: sheet || schema?.sheet_name, header_row: headerRow ? Number(headerRow) : null }) });
      setPlan(response.steps); setSchemaError("");
    } catch (error) { setPlan([]); setSchemaError((error as Error).message); }
  }

  async function send(event: FormEvent) {
    event.preventDefault();
    if (!question.trim() || running) return;
    const cid = conversation.id, mid = crypto.randomUUID(), prompt = question.trim();
    const controller = new AbortController(); abort.current = controller; runId.current = crypto.randomUUID();
    const history = conversation.messages.filter(m => m.content.trim() && !m.error && (!m.result || m.result.mode === "chat")).slice(-6).map(m => ({ role: m.role, content: m.content.slice(0, 8000) }));
    updateConversation(cid, c => ({ ...c, title: c.messages.length ? c.title : prompt.slice(0, 48), messages: [...c.messages, { id: crypto.randomUUID(), role: "user", content: prompt }, { id: mid, role: "assistant", content: "", progress: "Starting…" }] }));
    setQuestion(""); setRunning(true); setElapsed(0); setPlan([]);
    let complete = false;
    try {
      const response = await fetch(`${api}/api/v1/assistant/runs`, { method: "POST", headers: { "Content-Type": "application/json" }, signal: controller.signal,
        body: JSON.stringify({ request_id: runId.current, question: prompt, document_id: conversation.documentId || null, mode, page_number: page, sheet_name: sheet || schema?.sheet_name || null, header_row: headerRow ? Number(headerRow) : null, history }) });
      if (!response.ok) { const data = await response.json(); throw new Error(typeof data.detail === "string" ? data.detail : "The question could not be processed."); }
      if (!response.body) throw new Error("Your browser could not open the answer stream.");
      const reader = response.body.getReader(), decoder = new TextDecoder();
      let buffer = "";
      function consume(line: string) {
        if (!line.trim()) return;
        const event = JSON.parse(line);
        if (event.type === "token") updateMessage(cid, mid, m => ({ ...m, content: m.content + event.text }));
        if (event.type === "progress") updateMessage(cid, mid, { progress: event.message });
        if (event.type === "result") updateMessage(cid, mid, { result: event.result, content: event.result.answer });
        if (event.type === "artifact") updateMessage(cid, mid, m => ({ ...m, artifacts: [...(m.artifacts ?? []), event.artifact] }));
        if (event.type === "error" || event.type === "export_error") updateMessage(cid, mid, { error: event.message });
        if (event.type === "done" || event.type === "error") complete = true;
      }
      while (true) {
        const part = await reader.read();
        buffer += decoder.decode(part.value, { stream: !part.done });
        const lines = buffer.split("\n"); buffer = lines.pop() ?? ""; lines.forEach(consume);
        if (part.done) { consume(buffer); break; }
      }
      if (!complete) throw new Error("Connection ended before completion. You can retry this question.");
    } catch (error) { updateMessage(cid, mid, { error: controller.signal.aborted ? "Stopped. An in-progress local calculation may finish, but further steps are cancelled." : (error as Error).message }); }
    finally { updateMessage(cid, mid, { progress: undefined }); setRunning(false); abort.current = null; }
  }

  async function stop() {
    void request(`/api/v1/assistant/runs/${runId.current}/cancel`, { method: "POST" }).catch(() => undefined);
    abort.current?.abort();
  }

  async function exportResult(message: Message, format: string) {
    if (!message.result) return;
    const cid = conversation.id;
    setExporting(message.id);
    try {
      const artifact = await request<Artifact>(`/api/v1/assistant/results/${message.result.result_id}/export`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ format }) });
      updateMessage(cid, message.id, m => ({ ...m, error: undefined, artifacts: [...(m.artifacts ?? []).filter(a => a.format !== format), artifact] }));
    } catch (error) { updateMessage(cid, message.id, { error: (error as Error).message }); }
    finally { setExporting(""); }
  }

  function newConversation() {
    const next = fresh(); setConversations(cs => [next, ...cs]); setActiveId(next.id); setQuestion(""); setMode("auto");
  }

  return <main className="wb">
    <header className="wb-header"><div><span className="wb-eyebrow">SOVEREIGN AI WORKBENCH</span><h1>Your files. One assistant.</h1><p>Ask, review the result, then save it as Excel, Word, or PowerPoint.</p></div>
      <div className="wb-health"><span>{backendError ? "Backend offline" : ready?.status === "ready" ? "Local services ready" : ready ? "Some services need attention" : "Checking connection…"}</span><button onClick={() => void checkServices()}>Check connection</button></div></header>
    {backendError && <p className="wb-error" role="alert">{backendError}</p>}
    {ready?.status === "degraded" && <details className="wb-notice"><summary>Show service details</summary>{Object.entries(ready.services).map(([name, s]) => <p key={name}>{name}: {s.detail}</p>)}</details>}
    {historyError && <p className="wb-error" role="alert">{historyError}</p>}
    <div className="wb-layout">
      <aside className="wb-sidebar" aria-label="Conversations and files">
        <section><div className="wb-section-heading"><h2>Conversations</h2><button disabled={running} onClick={newConversation}>New</button></div>
          <div className="wb-conversations">{conversations.map(c => <button disabled={running} className={c.id === conversation.id ? "selected" : ""} key={c.id} onClick={() => { setActiveId(c.id); setQuestion(""); }}>{c.title}</button>)}</div>
          <small>History is saved in this browser on this computer.</small>
          <button className="wb-link" disabled={running} onClick={() => { if (window.confirm("Remove this conversation from browser history? Uploaded files and saved exports remain.")) { const remaining = conversations.filter(c => c.id !== conversation.id); const next = remaining.length ? remaining : [fresh()]; setConversations(next); setActiveId(next[0].id); } }}>Remove conversation</button>
        </section>
        <section><h2>Files</h2><label className="wb-upload">Add files<input type="file" multiple disabled={busyFiles} accept=".pdf,.docx,.xlsx,.csv,.pptx,.png,.jpg,.jpeg" onChange={e => { void upload(e.target.files); e.target.value = ""; }} /></label>
          <small>PDF, DOCX, XLSX, CSV, PPTX, PNG, JPG · 50 MB each. Identical uploads reuse the stored file.</small>
          <input aria-label="Search files" placeholder="Search filenames…" value={fileSearch} onChange={e => setFileSearch(e.target.value)} />
          {fileError && <p className="wb-error" role="alert">{fileError}</p>}
          <div className="wb-files">{files.filter(f => f.original_filename.toLowerCase().includes(fileSearch.toLowerCase())).map(file => <article key={file.document_id} className={conversation.documentId === file.document_id ? "selected" : ""}>
            <button className="wb-file-name" disabled={running} onClick={() => updateConversation(activeId, c => ({ ...c, documentId: file.document_id }))}>{file.original_filename}</button>
            <small>{file.file_type} · {file.page_count} {file.file_type === "PDF" ? "pages" : "parts"}</small>
            <span className="wb-file-state">{["CSV", "XLSX"].includes(file.file_type) ? "Ready for data analysis" : file.indexed ? "Ready for questions" : file.ocr_required ? "Ready for image analysis · text needs OCR" : "Uploaded · prepare to search"}</span>
            <div className="wb-actions">{!["CSV", "XLSX"].includes(file.file_type) && !file.indexed && <button disabled={busyFiles} onClick={() => void prepare(file)}>Prepare for questions</button>}<button className="wb-delete" disabled={busyFiles || running} onClick={() => void remove(file)}>Delete</button></div>
          </article>)}</div>
          {!files.length && <p>Upload a file to start asking about it.</p>}
          {!!Object.keys(fileStatus).length && <details className="wb-upload-status" open><summary>Upload and processing status</summary>{Object.entries(fileStatus).map(([name, state]) => <p key={name}><strong>{name}</strong><br />{state}</p>)}</details>}
        </section>
      </aside>
      <section className="wb-workspace" aria-label="Assistant">
        <div className="wb-context"><div><label htmlFor="wb-file">Use files</label><select id="wb-file" disabled={running} value={conversation.documentId} onChange={e => updateConversation(activeId, c => ({ ...c, documentId: e.target.value }))}><option value="">All prepared files / general chat</option>{files.map(f => <option key={f.document_id} value={f.document_id}>{f.original_filename}</option>)}</select></div>
          <div><label htmlFor="wb-mode">Task</label><select id="wb-mode" disabled={running} value={mode} onChange={e => setMode(e.target.value)}><option value="auto">Choose automatically</option><option value="chat">General conversation</option><option value="search">Search document text</option><option value="data">Analyze spreadsheet</option><option value="vision">Read a page or image</option></select></div>
          {selectedFile?.supports_visual_analysis && <div><label htmlFor="wb-page">Page</label><input id="wb-page" type="number" min={1} max={selectedFile.page_count} value={page} disabled={running} onChange={e => setPage(Number(e.target.value))} /></div>}
        </div>
        {isData && <details className="wb-schema" open><summary>Worksheet and column preview {loadingSchema ? "· Reading…" : schema ? `· ${schema.row_count.toLocaleString()} rows` : ""}</summary>
          <div className="wb-context"><div><label htmlFor="wb-sheet">Worksheet</label><select id="wb-sheet" disabled={running} value={sheet || schema?.sheet_name || ""} onChange={e => { setSheet(e.target.value); setHeaderRow(""); }}>{sheetOptions.map(s => <option key={s}>{s}</option>)}</select></div><div><label htmlFor="wb-heading">Heading row</label><input id="wb-heading" type="number" min={1} max={1000} placeholder="Automatic" value={headerRow} disabled={running} onChange={e => setHeaderRow(e.target.value)} /></div></div>
          {schema && <DataTable table={{ headers: schema.headers, rows: schema.preview }} />}
          <small>Check the headings before asking. “Descending” sorts letters Z–A; “best first” ranks grades A–F.</small>
          {schemaError && <p className="wb-error" role="alert">{schemaError}</p>}
        </details>}
        <div className="wb-feed" ref={feed} role="log" aria-label="Conversation results" aria-live="polite">
          {!conversation.messages.length && <div className="wb-empty"><h2>What would you like to find?</h2><p>Select a file above and ask in your own words.</p><p>For example: “Find male members aged 26–49, sort by age descending, show the count and average age, then prepare an Excel file.”</p></div>}
          {conversation.messages.map(message => <article className={`wb-message ${message.role}`} key={message.id}>
            <div className="wb-message-title"><strong>{message.role === "user" ? "You" : "Assistant"}</strong>{message.result && <small>{message.result.mode} · {(message.result.duration_ms / 1000).toFixed(1)}s</small>}</div>
            {message.result?.table ? <><p>{message.result.question}</p><DataTable table={message.result.table} /><p className="wb-caption">Showing {message.result.table.rows.length} of {message.result.table.total_rows?.toLocaleString()} result rows. Excel exports every result row and column.</p><details><summary>Answer and interpretation</summary><FormattedAnswer text={message.content} /></details></> : <FormattedAnswer text={message.content} />}
            {message.progress && <p className="wb-progress" role="status">{message.progress} · {elapsed}s</p>}
            {message.result && <>
              {!!Object.keys(message.result.statistics).length && <dl className="wb-statistics">{Object.entries(message.result.statistics).map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}</dl>}
              {!!message.result.steps.length && <details><summary>Work completed</summary><ol>{message.result.steps.map((s, i) => <li key={i}>{s.label}</li>)}</ol></details>}
              {!!message.result.sources.length && <details><summary>Sources ({message.result.sources.length})</summary>{message.result.sources.map((s, i) => <div className="wb-source" key={i}><strong>{s.filename}</strong><p>{s.section ?? `Page ${s.page_number}`}{typeof s.score === "number" ? ` · similarity ${s.score.toFixed(2)}` : ""}</p>{s.excerpt && <p>{s.excerpt}</p>}</div>)}</details>}
              <div className="wb-export"><span>Save this result</span>{["xlsx", "docx", "pptx"].map((format, i) => <button key={format} disabled={!!exporting || running || !!message.result?.table_error} onClick={() => void exportResult(message, format)}>{exporting === message.id ? "Preparing…" : ["Excel", "Word", "PowerPoint"][i]}</button>)}</div>
              {message.result.table_error && <p className="wb-error">{message.result.table_error}</p>}
            </>}
            {message.artifacts?.map(artifact => <details className="wb-artifact" key={artifact.format} open><summary>{artifact.filename} · {(artifact.byte_size / 1024).toFixed(1)} KB · {artifact.total_rows} result rows</summary>
              <p>Preview read from the generated file. Long files show an excerpt here.</p>
              <div className="wb-artifact-preview">{artifact.sections.map((section, i) => <section key={i}><h4>{section.title}</h4><div className="wb-table"><table><tbody>{section.rows.map((row, j) => <tr key={j}>{row.map((cell, k) => <td key={k}>{cell}</td>)}</tr>)}</tbody></table></div>{section.truncated && <small>Preview shortened. The download includes the complete generated content.</small>}</section>)}</div>
              {artifact.preview_limited && <p>Only the first 12 preview sections are shown.</p>}
              <a className="wb-download" href={`${api}${artifact.download_url}`}>Download {artifact.filename}</a>
            </details>)}
            {message.error && <p className="wb-error" role="alert">{message.error}</p>}
          </article>)}
        </div>
        <form className="wb-composer" onSubmit={send}><label htmlFor="wb-question">Your question</label><textarea id="wb-question" maxLength={2000} placeholder="Ask about your file, or start a conversation…" value={question} onChange={e => { setQuestion(e.target.value); setPlan([]); }} disabled={running} rows={3} />
          {!!plan.length && <div className="wb-plan"><strong>Interpreted steps</strong><ol>{plan.map((p, i) => <li key={i}>{p}</li>)}</ol></div>}
          <div className="wb-composer-actions"><small>{selectedFile ? `Using ${selectedFile.original_filename}` : "Using prepared documents when available. Choose General conversation for ordinary chat."}</small><div>{isData && <button type="button" disabled={running || !question.trim() || loadingSchema} onClick={() => void previewPlan()}>Preview steps</button>}{running ? <button type="button" className="wb-delete" onClick={() => void stop()}>Stop</button> : <button className="wb-primary" disabled={!question.trim() || (isData && loadingSchema)} type="submit">Ask assistant</button>}</div></div>
        </form>
      </section>
    </div>
  </main>;
}
