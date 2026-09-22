# Sovereign AI Workbench — Team Onboarding and Roadmap

This handbook teaches the current project to a new team member and gives the team one shared operating plan for SIH. Read it alongside `ARCHITECTURE.md`, `SETUP.md`, `SECURITY.md`, `TESTING.md`, `LIMITATIONS.md`, and `SIH_DEMO_RUNBOOK.md`.

## 1. What we are building

Sovereign AI Workbench is a local-first AI assistant for confidential industrial-document work. It is designed to demonstrate that a team can process approved documents on one Mac without sending them to a cloud LLM or external vector database.

The current prototype supports local chat, PDF/DOCX/XLSX/CSV/PPTX/image ingestion, OCR/page vision for PDFs and images, semantic RAG, a bounded multi-tool agent, no-code spreadsheet analysis, schema-validated tools, Docker-isolated developer Python, Office-file generation, audit evidence, and a React workspace.

The core principle is simple:

```text
User → React UI → FastAPI → local models / local data / controlled tools
```

No feature may silently replace a failed local model with a cloud model.

## 2. What each team member must understand first

| Concept | Simple explanation | Why it matters here |
|---|---|---|
| Local inference | Ollama runs models on this Mac instead of a remote API. | Confidential prompts and document chunks remain on the machine. |
| RAG | The system retrieves relevant document chunks before asking the answer model to respond. | Answers can show source filename, page, excerpt, and score. |
| Agent | A visible, bounded sequence of actions rather than a single chat response. | Judges can see validation, planning, tool use, synthesis, and provenance checks. |
| Tool | A schema-validated local capability registered deliberately by the backend. | Prevents arbitrary function/shell invocation. |
| Sandbox | A short-lived Docker container for explicit Python execution. | User code is not run with the host Python interpreter. |
| Audit ledger | Local SQLite records of safe operation metadata. | Provides evidence without storing confidential prompt/document content. |
| Local-only boundary | Backend configuration accepts loopback Ollama/Qdrant endpoints only. | Avoids accidental remote inference/vector storage. |

## 3. Architecture at a glance

```text
Browser (React at :5173)
        |
        v
FastAPI (localhost:8000)
  |             |               |
  |             |               +-- Local SQLite: document metadata/text/audit
  |             |
  |             +-- Docker sandbox: isolated explicit Python execution
  |
  +-- Ollama (127.0.0.1:11434): chat, RAG answer, embedding, OCR/vision
  |
  +-- Qdrant (127.0.0.1:6333): local document vectors
```

### Important local data locations

| Location | Purpose | Git status |
|---|---|---|
| `data/uploads/` | Stored uploaded files under generated IDs | Ignored |
| `data/workbench.sqlite3` | Document metadata, extracted pages, chunk metadata | Ignored |
| `data/qdrant/` | Local Qdrant vector storage | Ignored |
| `data/deliverables/` | Generated DOCX/XLSX/PPTX packages | Ignored |
| `data/audit/audit.sqlite3` | Local content-safe audit events | Ignored |
| `.env` | Local settings; may contain sensitive values in future | Ignored |

Never add confidential PDFs, generated data, `.env`, or model credentials to Git.

## 4. Local setup and daily startup

### First-time setup

From the project root:

```bash
cd /Users/satyam/Documents/SIH
cp .env.example .env
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
cd frontend
npm install
cd ..
```

Install the required local models once while connected:

```bash
ollama pull qwen3.5:9b
ollama pull qwen3-embedding:0.6b
ollama pull qwen2.5-coder:7b
```

Prepare local services used by the full demo:

```bash
docker compose up -d qdrant
docker build --pull --tag sih-python-sandbox:local --file backend/sandbox.Dockerfile backend
bash scripts/build_macos_vision_ocr.sh
```

### Daily startup: use three terminals

Terminal 1: start Ollama only if Ollama Desktop is not already serving.

```bash
ollama serve
```

Terminal 2: backend.

```bash
cd /Users/satyam/Documents/SIH
source .venv/bin/activate
python -m uvicorn --app-dir backend app.main:app --reload --port 8000
```

Terminal 3: frontend.

```bash
cd /Users/satyam/Documents/SIH/frontend
npm run dev
```

Open `http://localhost:5173`.

For a formal demo, run:

```bash
cd /Users/satyam/Documents/SIH
bash scripts/preflight_demo.sh
```

## 5. Feature guide: how to use every implemented capability

### A. Operational overview and health

**Where:** Top of the React page.

**Use it for:** Quick confirmation of the backend, documents ready for retrieval, configured model roles, audit-event count, and selected Office formats.

**What to explain:** These are current UI/API states, not performance scores or claims that the system is universally secure.

**Useful API:**

```bash
curl http://localhost:8000/api/v1/health
```

### B. Local chat

**Where:** Right-side **Ask the local assistant** workspace.

**How to use:** Type a non-confidential question and click **Send**.

**What happens:** React sends bounded browser-tab history to FastAPI. FastAPI sends it to the configured local chat model through loopback Ollama and returns a reply with model name and duration.

**Important boundary:** Chat does not automatically search documents, use tools, or act as the document agent.

### C. Local file ingestion

**Where:** Left-side upload panel.

**How to use:** Select a PDF, DOCX, XLSX, CSV, PPTX, PNG, JPG, or JPEG up to 50 MB and click **Upload file**.

**What happens:**

1. The backend validates extension, file signature, size, and readability.
2. The file is stored with a generated identifier under `data/uploads/`.
3. Format-specific local extraction reads selectable text, worksheets, slide text, or CSV rows.
4. Metadata and extracted text are stored locally in SQLite.
5. A document becomes `Ready for RAG` or `OCR required`.

**Important boundary:** DOCX, XLSX, CSV, and PPTX are supported directly. Older binary Office formats (`.doc`, `.xls`, `.ppt`) must be converted to modern Office formats first. Images require explicit local OCR before RAG indexing. Spreadsheet analysis uses only a selected local XLSX/CSV file and does not run user code.

### D. Local OCR for scanned PDFs

**Where:** An `OCR required` document card shows **Run local OCR**.

**How to use:** Upload a clear, non-confidential textless/scanned PDF, then click **Run local OCR**.

**What happens:** A macOS PDFKit helper renders pending pages to temporary local PNG files. The configured local vision model transcribes readable text. Temporary page images are removed after the request. Non-empty text is stored locally; you must still index the document manually.

**Important boundary:** This is model transcription, not certified OCR, handwriting recognition, table parsing, or a safety approval.

### E. Index for RAG

**Where:** Each ready document has **Index for RAG**.

**How to use:** Click it after a document shows `Ready for RAG`.

**What happens:** Text is split into overlapping chunks with document/page provenance, embedded by `qwen3-embedding:0.6b`, and stored in local Qdrant.

**Important boundary:** Documents with unresolved OCR pages are refused. Indexing is explicit; no upload silently becomes a searchable knowledge base.

**Removing a document:** Click **Delete** beside it and confirm. The app permanently removes the local PDF, extracted text, SQLite metadata, and its Qdrant search vectors. Keep Qdrant running so removal can clear the search index before the local file is deleted.

### F. Grounded knowledge-base answer

**Where:** **Grounded question** panel and result card.

**How to use:** Ask a specific question about an indexed document, for example:

```text
Which condition must be verified before approval?
```

**What happens:** The backend embeds the question locally, retrieves similar local Qdrant chunks, applies the configured relevance threshold, and asks the local answer model to answer from those chunks. The UI shows the retrieved source cards.

**Important boundary:** A source card is retrieval evidence, not a guarantee that the answer is correct. When no source is relevant, the system should say so instead of inventing an answer.

**Saving a result:** Below an evidence-backed answer, select DOCX, XLSX, and/or PPTX and click **Save this answer**. The generated files contain that displayed result, its detected table when present, and the retrieved file/page references. The app previews the generated file before enabling download. This export does not run the model a second time.

### G. Bounded local agent

**Where:** **Agent workspace** panel.

**How to use:** Choose an optional file and task type, then enter a goal. For an indexed document, enter:

```text
State this report's purpose using the local documents.
```

**What happens:** The agent visibly performs:

```text
Request validation → approved-tool plan → local tool execution → result preparation → local verification
```

**What to show:** Stages, executed-tool card, final answer, and source cards.

**Spreadsheet demonstration:** Upload an XLSX/CSV file, select it, choose **Analyze selected XLSX or CSV data**, and enter:

```text
Show the average age by city.
```

The agent selects the no-code local spreadsheet tool, returns a table, and shows the selected file as its source. Use **Save this agent result** to preview/export the displayed table as DOCX, XLSX, or PPTX. No Python needs to be written or understood by the user.

**Important boundary:** It is a bounded, inspectable state machine. It selects exactly one approved workflow: local knowledge search or selected XLSX/CSV analysis. PDF/image page analysis is available in the separate local multimodal-analysis workspace, avoiding duplicate features. It does not browse the web, run arbitrary Python, choose arbitrary tools, or automatically generate/download a report without the user choosing export.

### H. Tool inventory

**Where:** Developer-only local API inventory.

**How to use:** Read the cards or call:

```bash
curl http://localhost:8000/api/v1/tools
```

**Implemented tools:**

| Tool | Purpose |
|---|---|
| `search_knowledge_base` | Retrieves explicitly indexed local document chunks. |
| `analyze_spreadsheet` | Performs counts, averages, totals, groupings, simple numeric filters, or ascending/descending sorting on one selected local XLSX/CSV file without user Python. |
| `run_python` | Runs explicit Python through the Docker sandbox. |
| `analyze_document_page` | Runs local vision analysis on one stored PDF page. |
| `generate_inspection_package` | Generates selected Office files from structured supplied facts. |

**Important boundary:** The agent has a limited automatic capability: it may select search or spreadsheet analysis depending on the selected file/task. Page analysis is a separate direct multimodal feature. Unknown tool names are rejected. The sandbox and report generator are not automatically selected.

### I. Developer-only Python sandbox

**Where:** It is intentionally hidden from the normal user interface.

**How to use:** Keep the starter code or enter a small calculation:

```python
print(6 * 7)
```

Use the local API only when a developer needs this technical check.

**Expected result:** `completed`, exit code `0`, and `42`.

**Security controls:** local pre-built image, `--network=none`, read-only root and workspace, non-root UID, dropped capabilities, no-new-privileges, memory/CPU/PID/output limits, and timeout enforcement.

**Important boundary:** Docker significantly reduces risk but is not perfect host isolation. Never replace a failing sandbox with host-Python execution.

### J. PDF page vision

**Where:** **Ask about a PDF page**.

**How to use:** Select a stored PDF, enter a page number and question, then click **Analyze page locally**.

**What happens:** The requested page is rendered temporarily by the local macOS helper and sent only to the local vision model. The temporary page image is deleted after completion.

**Important boundary:** The answer is page-specific model output, not a RAG citation, visual certification, or approval decision.

### K. Deterministic model router

**Where:** Local API endpoint `GET /api/v1/models/routes`.

**How to use:** Read the roles in the UI or call:

```bash
curl http://localhost:8000/api/v1/models/routes
```

| Task | Current local model | Use |
|---|---|---|
| `chat`, `rag_answer` | `qwen3.5:9b` | Direct chat and evidence-bound answers |
| `embedding` | `qwen3-embedding:0.6b` | Document indexing/retrieval vectors |
| `ocr`, `vision_analysis` | `qwen3.5:9b` | Local rendered-PDF transcription/page analysis |
| `code_generation` | `qwen2.5-coder:7b` | Reserved role; no autonomous coding agent exists |

**Important boundary:** This is configuration-driven routing, not automatic model selection, benchmarking, or cloud fallback.

### L. Save local results as DOCX, XLSX, or PPTX

**Where:** The **Save this answer** or **Save this page result** control below a completed result.

**How to use:** Select one or more formats and click Save. Review the actual generated-file preview in **Saved results**, then download it.

**Output:**

| File | Contents |
|---|---|
| `Inspection_Analysis.docx` | Displayed result, result table, and source-page register |
| `Risk_Assessment.xlsx` | Answer/result table/source sheets and count formulas |
| `Management_Report.pptx` | Management brief with the displayed result and sources |

**Important boundary:** It creates real Office files from the result already displayed in the app. It does not rerun the model, read another PDF, or invent information.

### M. Security and audit evidence

**Where:** Developer-only local API endpoints.

**How to use:** Run a feature, then inspect details with:

```bash
curl http://localhost:8000/api/v1/security/status
curl 'http://localhost:8000/api/v1/audit/events?limit=20'
curl http://localhost:8000/api/v1/audit/summary
```

**What is recorded:** Event ID, time, category, component, operation, status, local model/location when relevant, duration, and safe counts/flags.

**What is deliberately not recorded:** Prompts, replies, document/OCR text, embeddings, uploaded filenames, sandbox code, and generated Office contents.

**Critical honest statement:** `observed_non_loopback_requests: 0` covers only HTTP calls made by this app’s instrumented Ollama/Qdrant clients. It does not prove the entire Mac made zero external calls; host-wide monitoring is not implemented.

## 6. Recommended workflow for a normal document task

```text
1. Use an approved, non-confidential PDF.
2. Upload it and check the ingestion status.
3. If OCR is required, run local OCR and review the output state.
4. Click Index for RAG.
5. Ask one grounded knowledge-base question.
6. Run the bounded agent for an evidence-bound task.
7. Generate an Office package only from reviewed facts.
8. Generate an Office package only from reviewed facts.
9. Review the generated files and source references before sharing them.
```

Do not skip human review. The app provides assistance and traceability, not an operational approval authority.

## 7. Testing and quality gates

Run these before merging changes or presenting:

```bash
cd /Users/satyam/Documents/SIH
source .venv/bin/activate
PYTHONPATH=backend python -m pytest -q
cd frontend
npm run build
cd ..
docker compose config --quiet
```

Current expected result:

```text
67 passed
```

The integration workflow test covers the API path from a synthetic PDF through local storage, RAG orchestration, agent/tool stages, chat/sandbox contracts, XLSX download, and audit/security checks. It uses deterministic seams for live Ollama, Qdrant, and Docker transports, so it proves application wiring rather than model quality, live availability, or host egress.

## 8. Project roadmap

### Completed implementation phases

| Phase | Status | Result |
|---:|---|---|
| 0 | Complete | Requirements, architecture, security boundaries, and documentation baseline. |
| 1 | Complete | FastAPI + React project scaffold and local-only configuration checks. |
| 2 | Complete | Local Ollama capability checks and model evaluation notes. |
| 3 | Complete | Direct local chat endpoint and UI. |
| 4 | Complete | Local PDF upload, validation, extraction, SQLite metadata. |
| 5 | Complete | Local embeddings, Qdrant indexing, grounded source cards. |
| 6 | Complete | Bounded multi-tool local agent: RAG search and selected spreadsheet analysis with visible stages. Local page analysis remains a separate multimodal feature. |
| 7 | Complete | Typed tool registry with validation. |
| 8 | Complete | Docker-isolated explicit Python sandbox. |
| 9 | Complete | macOS PDF rendering, local OCR, and page vision. |
| 10 | Complete | Deterministic task-to-model router. |
| 11 | Complete | Real DOCX/XLSX/PPTX package generation and downloads. |
| 12 | Complete | Content-safe audit ledger and app-level transport evidence. |
| 13 | Complete | Responsive, clearer React workbench. |
| 14 | Complete | Deterministic end-to-end API integration workflow tests. |
| 15 | Complete | SIH runbook, preflight checker, recovery plan, and judge answers. |

### Future roadmap: do not describe these as implemented

| Priority | Future work | Why it matters | First safe step |
|---:|---|---|---|
| 1 | Side-effecting agent policy | Consider report generation or other write actions only with explicit user confirmation. | Keep the current read-only tool planner and add a typed confirmation step before every future write action. |
| 2 | Richer non-PDF understanding | Improve structure-aware analysis for DOCX/PPTX/images and multi-sheet workbooks. | Add format-specific validation, extraction, and tests before expanding the agent planner. |
| 3 | Better retrieval quality | Improve performance on a representative redacted corpus. | Create an evaluation set; compare chunking, hybrid search, reranking, and thresholds. |
| 4 | Access control and retention | Make the system usable by multiple authorized users. | Add authentication, roles, encryption/retention policy, and audit access rules. |
| 5 | Host egress controls | Make stronger sovereignty claims. | Add an enforced egress-deny policy and independent firewall/proxy/eBPF flow evidence. |
| 6 | Tamper-evident audit log | Improve audit trust. | Add event signing/hashing, retention, protected export, and access control. |
| 7 | Office visual QA | Improve presentation quality guarantees. | Install LibreOffice or a verified renderer and add visual regression checks. |
| 8 | Deployment hardening | Prepare a safe local production deployment. | Remove debug reload, use a least-privilege service account, HTTPS/reverse proxy, backups, and monitoring. |

## 9. Suggested four-person team split

| Team member | Owns | Weekly responsibility |
|---|---|---|
| Member 1 — Product/demo | Problem statement, workflow, demo script, judge communication | Keep `SIH_DEMO_RUNBOOK.md` accurate and rehearse the flow. |
| Member 2 — Backend/RAG | FastAPI, document ingestion, retrieval, agent contracts | Add feature tests and protect local-only boundaries. |
| Member 3 — AI/multimodal | Model evaluation, OCR/vision prompts, model routing | Maintain evaluation data and document model limitations. |
| Member 4 — Security/frontend | React UI, sandbox, audit, integration and release checks | Run quality gates, preflight, and explain security scope. |

Every team member should be able to explain the local-first architecture, RAG citations, sandbox limits, audit scope, and the prototype limitations.

## 10. Teaching plan for a new team member

### Session 1 — 30 minutes: project tour

1. Read sections 1–3 of this handbook.
2. Start the three local terminals.
3. Open the React app and identify the Assistant, Documents, Knowledge, Agent, and Reports panels.
4. Read `ARCHITECTURE.md` and `LIMITATIONS.md`.

### Session 2 — 45 minutes: one full safe workflow

1. Upload `demo_assets/demo_inspection_report.pdf`.
2. Index it for RAG.
3. Ask the grounded approval-condition question.
4. Run the document agent.
5. Export a grounded result as XLSX and review it before download.
6. Review the returned sources and generated files.

### Session 3 — 30 minutes: engineering discipline

1. Run `PYTHONPATH=backend python -m pytest -q`.
2. Run `npm run build` from `frontend/`.
3. Read `TESTING.md` and `SECURITY.md`.
4. Practice answering the judge questions in `SIH_DEMO_RUNBOOK.md` without exaggerating capability.

## 11. Final team rules

1. Use only approved non-confidential data during development and demos.
2. Never silently add a cloud API or cloud model fallback.
3. Never call model output a verified fact, safety decision, or approval without human review.
4. Never run user/generated code on the host as a substitute for the Docker sandbox.
5. Never claim host-wide zero external calls from the current audit panel.
6. Run tests and the frontend build before every presentation.
7. Update documentation whenever a feature boundary changes.
