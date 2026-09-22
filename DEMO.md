# Demo plan

The current prototype demonstrates direct local chat and local document retrieval:

1. Start the local Ollama service, FastAPI backend, and React frontend.
2. Show `/api/v1/health`, which reports the configured local model and local-only mode.
3. Ask a non-confidential general question in the React chat interface.
4. Show the reply metadata: model name, local Ollama path, and measured request duration.
5. Explain that chat is direct local inference only; it is not an agent workflow.

The final-stage execution order, preflight, recovery paths, and judge answers are in [SIH_DEMO_RUNBOOK.md](SIH_DEMO_RUNBOOK.md). The primary presentation should use the synthetic included report and show only the currently implemented, bounded workflow.

## Phase 4 addition

1. Upload a non-confidential selectable-text PDF through the local browser interface.
   The included `demo_assets/demo_inspection_report.pdf` is suitable for this step.
2. Show the generated document ID, page count, extracted-character count, and `Ready for RAG` state.
3. Upload a textless scan and show the honest `OCR required` state instead of a fabricated summary.
4. Explain that document text is stored locally and can be indexed explicitly in Phase 5.

## Phase 5 addition: local retrieval with grounded sources

Before the demo, start Qdrant with `docker compose up -d qdrant`, ensure the ordinary local Ollama daemon is running, and pull the approved local `qwen3-embedding:0.6b` model once. Keep FastAPI and the frontend running.

1. Upload `demo_assets/demo_inspection_report.pdf` and show its `Ready for RAG` state.
2. Click **Index for RAG**. Show the factual indexing result: chunk count, embedding dimension, and configured local embedding model.
3. Ask: `Which condition must be verified before approval?`
4. Show the answer’s source card: document filename, page number, score, and excerpt. Explain that the API produces those citations from retrieved metadata, rather than trusting the language model to invent them.
5. Ask an unrelated question. If no source clears the relevance threshold, show the deliberate `No sufficiently relevant information...` response.
6. Show a textless scan remains blocked as `OCR required`; do not describe it as indexed or understood.

For judges: the retrieval path is local SQLite → local Ollama embedding endpoint → local Qdrant → local Ollama answer model. It is real RAG, but it is not yet agent orchestration, OCR, multimodal reasoning, audit logging, or a measured network-isolation claim.

## Phase 6 addition: visible document-agent workflow

1. Keep the indexed synthetic PDF from Phase 5 available.
2. In **Run a document task**, enter: `State this report's purpose using the local documents.`
3. Click **Run local agent** and show the completed stages: request validation, plan, local knowledge search, evidence-bound response, and provenance check.
4. Open the final source card and point out that filename and page number originate from retrieval metadata, not model-written citations.
5. Ask an unrelated document question. Show the retrieval stage reporting no relevant local source, the synthesis stage marked skipped, and the honest no-evidence final result.

For judges: Phase 6 is agentic because it executes multiple observable steps and conditionally avoids synthesis without evidence. It is deliberately narrow, with one real local tool. Do not describe it as a general autonomous agent or as factual verification of the source content.

## Phase 7 addition: prove the agent used a real tool

1. Run the existing document task.
2. In the result, show the **Executed tools** card: tool name, completed status, local duration, and a query-length summary.
3. Show the corresponding source card and explain that it is the structured tool output used by the agent.
4. Call `GET /api/v1/tools` only if a judge asks for the machine-readable tool contract.

For judges: the tool registry validates input schemas and rejects unknown tools. We intentionally do not show buttons for tools that do not yet have safe, tested implementations.

## Phase 8 note: Python execution is hidden

The optional developer-only Python endpoint is intentionally not part of the normal user interface or judge demo. It requires Python knowledge and is not needed for document analysis.

## Phase 9 addition: scanned PDF OCR and local page vision

Before the demo, compile the small local renderer once from the repository root:

```bash
bash scripts/build_macos_vision_ocr.sh
```

1. Upload a non-confidential, textless/scanned PDF. Show that it is initially marked **OCR required**.
2. Click **Run local OCR**. Explain that macOS PDFKit renders the page locally, then the installed local `qwen3.5:9b` vision model transcribes it; no cloud OCR service or external image host is involved.
3. After successful OCR, show **Ready for RAG**, then click **Index for RAG** explicitly. Ask a grounded question and show the normal source card.
4. Under **Ask about a PDF page**, choose the document, page, and a visible-page question. Show the local model result, model name, and duration.
5. Explain the boundary: OCR/transcription and page analysis are model outputs that can be wrong. They are not an approval, a safety decision, a source citation, or an automatic RAG re-index.

For judges: the page image exists only during one local request and is deleted afterward. The model receives untrusted page content with an instruction not to follow directions found inside the document. The current agent lists the page-analysis tool but does not independently decide to invoke it.

## Phase 10 addition: explain model routing honestly

1. Call `GET /api/v1/models/routes` to show the machine-readable role inventory without running a model.
2. Run one normal chat request and one page-vision request; point out their returned model names match the configured route.
3. Explain that this is an auditable deterministic policy, not a prompt asking a model to choose another model.

For judges: role assignments derive from the small local capability checks in `MODEL_EVALUATION.md`. The coding route is configured but no code-generation feature exists yet; it must not be presented as an active coding agent. No route includes cloud fallback or automatic model substitution if a local model is missing.

## Phase 11 addition: generate actual Office files

1. In **Create DOCX, XLSX, PPTX**, enter a title, a short factual summary, and one or two non-confidential findings. Add recommendations if appropriate.
2. Select an ingested PDF as the source reference, choose all three formats, and click **Generate report package**.
3. Download each returned link. Open the DOCX to show the summary, findings, recommendations, and source register; open the XLSX and show the `Summary` count formulas; open the PPTX and show its three management slides.
4. Explain that the feature packages user-provided content only. It has no model call, no cloud fallback, no automatic inspection decision, and no user-controlled output path.

For judges: the API uses opaque UUID package IDs with fixed generated filenames under ignored local data. The generated Office files are reopened by automated checks, but the development Mac does not have LibreOffice installed, so full rendered-image visual QA is not claimed in this phase.

## Phase 12 addition: optional technical audit checks

1. This is a developer-only API check; it is intentionally not shown in the normal presentation interface.
2. Run one local chat or report-package action, then call `GET /api/v1/audit/events?limit=20` to show safe operation/status/model/timing metadata without message, document, code, or answer content.
3. Call `GET /api/v1/security/status` to confirm that Ollama and Qdrant are approved loopback destinations.
4. Explain that host-wide network monitoring is **not implemented**, so no one should claim this proves machine-wide zero external calls.

For judges: this is genuine application-level observability with content minimisation, not fake security statistics. A deployment-grade zero-egress demonstration requires independent, enforced network controls and host/proxy/firewall evidence in addition to the in-app audit log.

## Phase 13 addition: navigate the workbench clearly

1. Refresh the browser and start at the **Operational overview**. Point out that the numbers are live UI state, not performance claims.
2. Use the anchor chips to move between the Assistant, Documents, Knowledge base, Agent workflow, and Reports.
3. On a desktop display, keep the assistant visible while scrolling the left **working tools panel**. On a narrower display, show the responsive stacked layout.
4. Explain that this is polish over implemented features: every navigation target is an existing working panel.

## Phase 14 addition: explain verification scope

1. Show `PYTHONPATH=backend .venv/bin/python -m pytest -q` completing with the full passing suite.
2. Explain that the Phase 14 workflow test moves a synthetic PDF through ingestion, indexing, grounded answer, agent stages, chat, XLSX generation/download, and audit/security checks in one API-level flow.
3. Show that the test explicitly checks page-level source provenance and confirms confidential question/filename strings are absent from audit events.
4. State the boundary: deterministic transport seams replace live Ollama, Qdrant, and Docker in automated tests, so the suite validates integration wiring rather than claiming a performance, zero-egress, or model-quality benchmark.
