# Architecture

The workbench uses a local-first layered design:

```text
React UI → FastAPI → Agent state machine → local model/router + local RAG + controlled tools
                                      ↓
                         SQLite, local files, Qdrant, audit log
```

The agent will expose safe stage summaries, not hidden reasoning. Each future tool will have a schema, validation, structured result, and audit event. Model selection is configuration-driven and local-only mode rejects cloud fallback.

## Phase boundaries

Phase 2 adds a narrow local Ollama transport. It permits only unauthenticated HTTP loopback endpoints and rejects model names explicitly marked `:cloud`. It does not yet select models, provide a chat endpoint, or make system-wide network-security claims.

Phase 3 adds this direct path:

```text
React chat (browser-only history) → POST /api/v1/chat → FastAPI validation
→ local Ollama client → configured local model → concise reply + factual timing
```

This is basic chat, not an agent. The route does not access files, RAG, tools, or a database. OCR, sandbox, agent workflow, and generated-document components will be added and tested one at a time in later phases.

## Phase 4 document ingestion path

```text
PDF upload → extension/signature/size validation → generated local filename
→ pypdf text extraction per page → local SQLite metadata + page text
→ ready_for_rag OR ocr_required
```

Only document metadata is returned by the inventory API. Extracted page text remains in local SQLite for the later chunking and retrieval phases. A textless page is marked `ocr_required`; it is not treated as successfully understood.

## Phase 5 local RAG path

```text
Ready PDF in SQLite (page text)
→ bounded overlapping chunks (page + filename + document ID metadata)
→ local Ollama /api/embed
→ local Qdrant vector collection
→ similarity retrieval with score threshold
→ retrieved context only → local Ollama chat model
→ answer plus citations generated from retrieval metadata
```

Indexing is explicit: a user chooses **Index for RAG** for a successfully extracted document. The API refuses documents with unresolved OCR pages. Both Ollama and Qdrant clients enforce unauthenticated HTTP loopback URLs; model names ending in `:cloud` are rejected. The answer model sees only the retrieved chunks, while the API creates filename/page citations directly from Qdrant payload metadata, so the model cannot invent a source reference.

Qdrant is a persistent local Docker service with storage under `data/qdrant/`. It listens only on `127.0.0.1:6333`; telemetry and remote snapshot URL recovery are disabled. The FastAPI service remains a host process during this phase because a container's loopback address cannot reach a host-installed Ollama service.

## Phase 6 document-agent workflow

```text
User goal
→ validate bounded text and optional selected local document
→ inspectable planner selects one approved local workflow
  ├─ document_search → search_knowledge_base → evidence-bound local synthesis
  ├─ data_analysis → analyze_spreadsheet → deterministic result table
→ verify the selected tool returned its expected local result
→ safe stage summaries + answer/table + source information
```

`POST /api/v1/agent/runs` implements this small custom state machine. Its planner is deterministic and inspectable: it routes only to registered agent tools and only one workflow runs per request. XLSX/CSV requests can use the local deterministic spreadsheet tool for counts, averages, totals, min/max, grouping, simple numeric filters, and ascending/descending sorting; no user-written Python is accepted. Document questions use local RAG. PDF/image page analysis is deliberately kept in the separate multimodal workspace rather than duplicated in the agent controls. The API does not emit hidden chain-of-thought. Its final verification checks response/provenance plumbing, **not** whether every claim is factually correct; that stronger assessment remains future work.

## Phase 7 tool-calling boundary

```text
Agent plan → ToolRegistry → typed input schema
→ LocalRagService/Qdrant or controlled local spreadsheet/page service → structured tool output
→ agent synthesis + tool-call record → React execution view
```

The registry owns the complete list of callable tools. It rejects unknown names (for example `analyze_image`) before any execution occurs, and each registered tool validates its own Pydantic input schema. `GET /api/v1/tools` returns only the tool definitions actually registered by the server. This prevents the interface from claiming that arbitrary-file, external-service, arbitrary-code, or deliverable-generation tools already exist.

## Phase 8 Docker Python sandbox

```text
Bounded Python code → temporary unique main.py on host
→ docker run (local image, --pull=never)
→ no network + read-only root/workspace + non-root process
→ resource limits + timeout + capped stdout/stderr
→ structured result → temporary job directory removed
```

The `run_python` tool and `POST /api/v1/sandbox/python` use the same `DockerPythonSandbox` service. The FastAPI process never invokes host Python with user-provided code. The runtime command includes `--network=none`, `--read-only`, a read-only bind mount containing only one temporary Python file, `--user=10001:10001`, `--cap-drop=ALL`, `no-new-privileges`, memory/CPU/PID limits, a 10-second timeout, and output caps. A timed-out or output-limited workload is force-removed by its unique container name.

This is defence in depth, not a claim of perfect isolation: Docker daemon access is powerful, and a serious deployment should additionally restrict API access, harden Docker Desktop/host settings, and monitor host egress.

## Phase 9 local OCR and PDF-page vision

```text
Stored PDF + requested page
→ fixed macOS PDFKit helper renders one bounded PNG locally
→ local Ollama vision model
→ OCR transcription OR page-specific response
→ OCR text stored in SQLite only after a non-empty result
→ temporary PNG directory removed
```

`POST /api/v1/documents/{document_id}/ocr` handles only pages that remain marked `ocr_required`; it cannot access an arbitrary filesystem path. It renders each pending page locally and asks the explicitly configured local vision model for a transcription. Successful text clears that page's OCR flag and updates the document's character count; unresolved pages remain blocked from RAG. The user must still choose **Index for RAG**, so there is no silent re-indexing.

`POST /api/v1/documents/{document_id}/vision` accepts a bounded question and one valid page number. It uses the same short-lived renderer and local model but never writes the rendered PNG into SQLite, Qdrant, browser storage, or an audit stream. `analyze_document_page` is a registered, schema-validated direct multimodal tool; it is intentionally not selected by the agent workspace.

## Phase 10 deterministic model router

```text
Enum-defined task
→ LocalModelRouter
→ one configured local model role + keep-alive setting
→ existing local Ollama client
```

The router is intentionally a small deterministic mapping, not an LLM deciding which model to invoke. `chat` and `rag_answer` use the general text route; `embedding` uses the dedicated embedding route; `ocr` and `vision_analysis` use the vision route; `code_generation` reserves the local coding route for a later phase. The API exposes `GET /api/v1/models/routes` so a judge can inspect every assignment without causing inference. No route contains a fallback list, and configuration rejects `:cloud` values in local-only mode.

## Phase 11 local office report packages

```text
Displayed grounded answer or verified agent/page result + source register
→ validated InspectionPackageRequest (bounded text, no supplied output path)
→ fixed local package UUID directory under data/deliverables/
→ DOCX brief + XLSX workbook with formulas + PPTX management deck (requested formats only)
→ reopen each OOXML file for structural validation
→ fixed-name, UUID-scoped download endpoint
```

`POST /api/v1/deliverables/inspection-package` does not call Ollama, read an arbitrary source file, or derive conclusions. The user starts this only after reviewing a displayed result. It turns that supplied result into actual Office Open XML files. `Inspection_Analysis.docx` contains the title, local generation date, answer/findings, and source register. `Risk_Assessment.xlsx` has separate summary/findings/recommendations/sources sheets and formulas that count the supplied rows when opened in Excel-compatible software. `Management_Report.pptx` has a title slide plus summary/findings and recommendations/source-register slides.

The generator uses a new opaque UUID per package and only writes fixed generated filenames below `data/deliverables/`; users cannot provide a filesystem path or download another file by filename. The same generator is exposed as the schema-validated `generate_inspection_package` local tool, although the current fixed agent does not autonomously invoke it.

## Phase 12 audit and network evidence

```text
Implemented operation / instrumented local HTTP client
→ content-minimising audit event
→ local SQLite append-only ledger (data/audit/audit.sqlite3)
→ GET /audit/events and calculated /audit/summary
→ security panel shows observed scope and limitation
```

Audit events contain only UUID, timestamp, category, component, operation, outcome, optional local model/location, duration, and small numeric/boolean metadata. They do **not** accept prompts, chat replies, document text, OCR text, embeddings, uploaded filenames, sandbox code, or generated Office-file contents. The application has no endpoint to delete or mutate audit records.

`LocalOllamaClient` and `LocalQdrantClient` now append an `outbound_request` event for every HTTP call made through those clients, recording only the verb/path, component, timing, and `destination_scope: loopback`. The `GET /api/v1/security/status` response calculates observed non-loopback calls from those records. This proves only what the instrumented application clients observed after Phase 12; FastAPI itself cannot see another process, a library bypass, or host traffic. The response therefore labels host-wide monitoring as `not_implemented` rather than claiming zero egress.

## Phase 13 frontend polish

The React interface remains a single local workspace rather than pretending to be separate unimplemented modules. It focuses on useful user actions: upload/delete files, index document knowledge, ask grounded questions, select an agent task, inspect safe stages and sources, analyze a selected page or spreadsheet, and preview/export the displayed result. Anchor navigation links to existing controls, not placeholder pages. On desktop, the working controls remain visible while their content scrolls independently; on smaller screens the layout becomes a normal single-column flow. Developer-only security, model-routing, and sandbox details are documented but intentionally kept out of the normal user workspace.

## Phase 14 integration workflow verification

```text
Synthetic selectable-text PDF
→ actual PDF validation, generated local storage, extraction, SQLite metadata
→ actual chunking, RAG orchestration, agent/tool stages
→ chat, sandbox, deliverable, download, audit, and security HTTP contracts
→ assertions for source provenance and content-safe audit output
```

`tests/test_integration_workflow.py` uses FastAPI's in-process ASGI transport to exercise the public endpoints as one workflow. It retains real application code for document ingestion, repository persistence, chunking, RAG service logic, agent state machine, Office package generation, and audit storage. Only the live local daemon seams are deterministic: Ollama model responses, Qdrant point transport, and Docker execution transport. This detects cross-feature contract regressions without turning automated tests into a test of model quality, Docker Desktop availability, or a running Qdrant container.
