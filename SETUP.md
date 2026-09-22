# Setup

For the current unified assistant UI, startup instructions, complete exports, and acceptance examples, use [UPGRADE_GUIDE.md](UPGRADE_GUIDE.md). The phase sections below retain historical setup details.

## Prerequisites

- Python 3.12+ (the Docker image uses Python 3.12)
- Node.js 20+
- Docker Desktop for the local Qdrant vector database and Python sandbox

## Local development

From the repository root:

```bash
cp .env.example .env
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
python -m uvicorn --app-dir backend app.main:app --reload --port 8000
```

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Check the API at `http://localhost:8000/api/v1/health` and live local dependencies at `http://localhost:8000/api/v1/readiness`.

## Phase 3 basic local chat

With the backend and frontend running, open `http://localhost:5173` and send a non-confidential test question. The configured local model is controlled by `OLLAMA_CHAT_MODEL` in `.env`.

You can also call the API directly:

```bash
curl http://localhost:8000/api/v1/chat \
  -H 'Content-Type: application/json' \
  -d '{"messages":[{"role":"user","content":"What does an inspection checklist help verify?"}]}'
```

If you change the Vite frontend port or host, create `frontend/.env` from `frontend/.env.example` and update `VITE_API_BASE_URL`.

## Phase 4 local file ingestion

With FastAPI running locally, use the upload panel in the browser to upload a file up to 50 MB. It accepts PDF, DOCX, XLSX, CSV, PPTX, PNG, JPG, and JPEG, and stores each file locally under a generated identifier in `data/uploads/`; it never uses an external document-processing service. Older binary Office files (`.doc`, `.xls`, `.ppt`) must be saved as DOCX, XLSX, or PPTX first.

DOCX text and tables, XLSX worksheets, and PPTX slide text are extracted locally and can be indexed for RAG. Images are marked **OCR required**; click **Run local OCR** before indexing them. PDF page analysis is available only for PDFs and images.

Use **Delete** beside a document when it is no longer needed. After confirmation, it permanently removes that PDF, its extracted text and metadata, and its entries in the local RAG search index. Keep Qdrant running when deleting so the document cannot remain searchable by mistake.

The API equivalent is:

```bash
curl -X POST http://localhost:8000/api/v1/documents \
  -F 'file=@/absolute/path/to/inspection_report.pdf;type=application/pdf'
```

A selectable-text PDF becomes `ready_for_rag`. A valid textless/scanned PDF becomes `ocr_required` until it is processed with the Phase 9 local OCR workflow below. Password-protected PDFs are rejected in the current MVP.

### Included safe test document

Use `demo_assets/demo_inspection_report.pdf` in the upload panel. It is a synthetic one-page report with no real industrial or personal data and should result in `Ready for RAG`.

To recreate it, if needed:

```bash
.venv/bin/pip install -r requirements-demo.txt
.venv/bin/python scripts/create_demo_inspection_pdf.py
```

## Phase 5 local RAG

RAG (retrieval-augmented generation) means the system retrieves relevant document chunks before asking the local answer model to respond. It is not a model memory feature: the document is chunked, converted into numeric embeddings locally, stored in a local vector database, then retrieved for each question.

### 1. Start the local vector database

From the repository root, with Docker Desktop running:

```bash
docker compose up -d qdrant
docker compose ps qdrant
```

It should show a running Qdrant service. Its REST port is deliberately bound only to `127.0.0.1:6333`.

### 2. Add the local embedding model once

The initial installed models were inspected and none advertises the `embedding` capability. An embedding model is necessary because RAG needs a numerical representation of each chunk to compare it with a question. The selected lightweight local option is `qwen3-embedding:0.6b` (about 639 MB); it is a dedicated text-embedding model, distinct from the 9B chat model.

For a fresh setup, pull it once:

```bash
ollama pull qwen3-embedding:0.6b
ollama show qwen3-embedding:0.6b
```

The `show` command should list `embedding` under capabilities. The ordinary local Ollama desktop/service daemon is sufficient; no `ollama serve --embeddings` flag exists in the installed CLI. Confirm all local models with:

```bash
ollama list
```

`OLLAMA_EMBEDDING_MODEL=qwen3-embedding:0.6b` and `OLLAMA_EMBEDDING_KEEP_ALIVE=0` are the default settings in `.env`. The `0` setting unloads the embedding model after a request, which is friendlier to the 16 GB development machine. Do not set either model to a `:cloud` tag in local-only mode.

### 3. Restart the FastAPI backend and use the UI

Restart the backend after pulling these changes or changing `.env`:

```bash
source .venv/bin/activate
python -m uvicorn --app-dir backend app.main:app --reload --port 8000
```

Keep the Vite frontend running in a second terminal, open `http://localhost:5173`, upload `demo_assets/demo_inspection_report.pdf`, click **Index for RAG**, then ask a question such as: `Which condition must be verified before approval?`

The answer card lists the actual source filename, page, retrieval score, and excerpt. If no chunk clears the configured `RAG_MIN_SCORE` threshold, it returns an honest no-evidence response rather than generating an answer. Scanned/textless PDFs remain unavailable for indexing until OCR is implemented.

### API equivalents

After uploading a document, substitute its returned `document_id` below:

```bash
curl -X POST http://localhost:8000/api/v1/knowledge-base/index/DOCUMENT_ID

curl -X POST http://localhost:8000/api/v1/knowledge-base/answer \
  -H 'Content-Type: application/json' \
  -d '{"question":"Which condition must be verified before approval?","top_k":5}'
```

Common failures:

- `embedding model is unavailable or does not support embeddings`: pull the approved local `qwen3-embedding:0.6b` model, then restart FastAPI so it rereads `.env`.
- `The local Qdrant service is unavailable`: start Docker Desktop, then run `docker compose up -d qdrant`.
- `cannot be indexed completely`: the PDF has textless/scanned pages and requires the later OCR phase.
- `different embedding dimension`: the configured embedding model changed after indexing. Recreate the local Qdrant collection intentionally only if discarding its existing index is acceptable.

## Phase 6 local document agent

The document agent is a real, bounded multi-step workflow, not a name for a single chat completion. It chooses one approved local tool based on the selected file and task, executes it, then shows what happened and verifies the returned result. It never browses the web, calls cloud services, runs arbitrary code, or exposes hidden model reasoning.

With the backend/frontend already running, open `http://localhost:5173`, select a file under **Agent workspace**, enter a goal, and click **Run local agent**. For an indexed document, try:

```text
State this report's purpose using the local documents.
```

The result shows safe stages such as request validation, plan, tool execution, result preparation, and local verification. These are factual execution summaries; they are not hidden model reasoning. A knowledge-search answer is followed by filename/page source cards, or an explicit no-evidence result when no chunk passes the retrieval threshold.

### No-code spreadsheet analysis

Upload an XLSX or CSV file, then choose **Analyze selected XLSX or CSV data** in the agent workspace. No Python knowledge is needed. Try one of these goals:

```text
Show the average age by city.
Count records by status.
Show rows where age is greater than 25.
Show the total sales by region.
```

The agent selects the controlled `analyze_spreadsheet` tool, works only on the selected local file, and displays a readable result table that can be saved directly as DOCX, XLSX, or PPTX. It selects the most populated visible XLSX worksheet (or the CSV rows), detects a heading row even when a title appears above it, examines at most 10,000 rows, and displays up to 40 result rows. It supports overviews, counts, sums, averages, minimum/maximum values, grouping, simple numeric filters, and ascending/descending sorting. For example: `Sort performance grade in descending order.` It is intentionally not a general coding environment or a substitute for a full data-science notebook.

API equivalent:

```bash
curl -X POST http://localhost:8000/api/v1/agent/runs \
  -H 'Content-Type: application/json' \
  -d '{"goal":"State this report's purpose using the local documents.","top_k":5,"execution_mode":"document_search"}'
```

For a spreadsheet request, provide its local document ID and use `execution_mode: "data_analysis"`. PDF/image page analysis is deliberately available only in the separate **Local multimodal analysis** workspace, so users do not see that same feature twice. The agent cannot browse the web, select arbitrary tools, run arbitrary code, or autonomously repeat steps. Exporting is a separate user action after the displayed result is checked.

## Phase 7 tool calling

Tool calling means the agent asks a registered software capability to do work and receives a structured result. It is not a prompt that merely *claims* to have used a tool. At this phase the registry began with one real local tool:

| Tool | What it can do | What it cannot do |
|---|---|---|
| `search_knowledge_base` | Search explicitly indexed local document chunks and return page-level sources | Read arbitrary files, browse the web, run Python, perform OCR, or generate documents |
| `analyze_spreadsheet` | Perform a bounded no-code analysis of the selected local XLSX/CSV file | Run user Python, access arbitrary paths, use the web, or analyze more than its configured row/table limits |

The agent invokes this tool with a bounded `question` and `top_k` input. The tool validates those values, performs local RAG retrieval, and returns the source chunks to the agent. The UI shows a tool-call record with duration and query length; it deliberately does not log the question text in that summary.

Inspect the active tool inventory:

```bash
curl http://localhost:8000/api/v1/tools
```

Run the existing agent task again. Its response now includes `tool_calls` with `search_knowledge_base`, `completed`, a duration, and a safe input summary:

```bash
curl -X POST http://localhost:8000/api/v1/agent/runs \
  -H 'Content-Type: application/json' \
  -d '{"goal":"State the purpose of this report using the local documents."}'
```

The current backend inventory additionally includes developer-only `run_python`, direct local `analyze_document_page`, and local `analyze_spreadsheet`. The agent may select only search or spreadsheet analysis; page analysis is kept in its own multimodal workspace. Python execution is intentionally hidden from the normal frontend because it requires Python knowledge. If an unknown tool is requested inside the backend, the registry rejects it.

## Phase 8 Docker Python sandbox

The Python sandbox runs code in a short-lived Docker container, not with the Mac’s Python interpreter. It is suitable for small calculations and controlled demonstrations; it is not a replacement for a production security boundary.

### Build the local image once

With Docker Desktop running, build the image from the repository root:

```bash
docker build --pull --tag sih-python-sandbox:local --file backend/sandbox.Dockerfile backend
```

This initial build downloads the official Python base image. After it finishes, runtime sandbox calls use the local image with `--pull=never`, so they do not pull an image or attach a container network. For an offline demo, build the image beforehand while connected, then disconnect the machine before demonstrating runtime execution.

### Run a safe test

Python execution is intentionally not shown in the normal frontend. Developers can use the local API for a controlled verification. Expected result:

```text
completed · exit 0
42
```

API equivalent:

```bash
curl -X POST http://localhost:8000/api/v1/sandbox/python \
  -H 'Content-Type: application/json' \
  -d '{"code":"print(6 * 7)"}'
```

The current limits are configured in `.env`: 10 seconds, 256 MB memory, 0.5 CPU, 64 PIDs, 20,000 code characters, and 16,000 bytes for each output stream. A program error returns `failed` with its bounded container traceback; an infinite loop returns `timed_out`; excessive output returns `output_limited`.

The sandbox has no network, a read-only root filesystem and project mount, no added Linux capabilities, and a non-root process. It does not mount your source tree, home directory, Docker socket, or credentials into the execution container.

Common failures:

- `local Docker sandbox image is unavailable`: run the `docker build` command above.
- Docker is unavailable: start Docker Desktop and wait until it is running.
- `timed_out`: simplify the program or use a bounded algorithm; the hard 10-second limit is intentional.
- `failed` with `Read-only file system`: sandboxed code cannot write to `/workspace` by design.

## Phase 9 local OCR and PDF-page analysis

Phase 9 uses a small locally compiled macOS PDFKit helper to rasterise one stored PDF page, then sends that image only to the configured local Ollama vision model. The helper is necessary because the Python PDF extractor intentionally does not rasterise pages and no cloud OCR service is used.

Build the helper once after pulling this phase, from the repository root:

```bash
bash scripts/build_macos_vision_ocr.sh
```

The compiled binary is placed in ignored `data/ocr/macos_document_helper`. Restart FastAPI after building it if the server was already running. The supplied `.env` values select `qwen3.5:9b` as `OLLAMA_VISION_MODEL`, keep it unloaded after calls, enforce a 60-second page-processing limit, cap extracted text at 100,000 characters per page, and cap temporary PNGs at 15 MB. The application rejects a `:cloud` vision tag while local-only mode is enabled.

In the browser, upload a non-confidential scanned/textless PDF. It shows **OCR required**. Click **Run local OCR** and wait for the local model. A successful page is stored in local SQLite and the document becomes **Ready for RAG** only when no pages remain unresolved. Click **Index for RAG** yourself after that; OCR does not auto-index documents.

You can also ask a page-specific visual question about any stored PDF in **Ask about a PDF page**. The temporary page image is removed after the local model responds. This page answer is not a grounded RAG answer or a safety approval.

API equivalents:

```bash
curl -X POST http://localhost:8000/api/v1/documents/DOCUMENT_ID/ocr

curl -X POST http://localhost:8000/api/v1/documents/DOCUMENT_ID/vision \
  -H 'Content-Type: application/json' \
  -d '{"page_number":1,"question":"What is this report's purpose?"}'
```

Common failures:

- `local macOS PDF helper is unavailable`: run `bash scripts/build_macos_vision_ocr.sh`, then restart FastAPI. This helper is currently macOS-only.
- `configured local vision model is unavailable`: start Ollama and run `ollama list`; ensure the model named by `OLLAMA_VISION_MODEL` is installed locally.
- `Local OCR did not recognise usable text`: check scan quality, page orientation, language, and legibility. The original document remains marked `OCR required`; no empty text is accepted as a successful OCR result.
- `requested page is outside this document`: use a page number between 1 and the displayed document page count.

## Phase 10 local model router

The model router is a deterministic configuration layer, not a new cloud service and not an LLM that decides which model to use. It keeps roles explicit and prevents a feature from silently substituting a different model.

The default assignments on this Mac are:

| Task | Model | Current use |
|---|---|---|
| `chat`, `rag_answer` | `qwen3.5:9b` | Conversation and evidence-bound RAG answers |
| `embedding` | `qwen3-embedding:0.6b` | RAG indexing and retrieval |
| `ocr`, `vision_analysis` | `qwen3.5:9b` | Scanned-PDF transcription and one-page analysis |
| `code_generation` | `qwen2.5-coder:7b` | Reserved for a later phase; it does not execute code |

Set the model names only in `.env`. `OLLAMA_CODING_MODEL` and `OLLAMA_CODING_KEEP_ALIVE` are now included alongside the existing chat, embedding, and vision settings. Restart FastAPI after changing `.env`.

Inspect the active mapping without triggering inference:

```bash
curl http://localhost:8000/api/v1/models/routes
curl http://localhost:8000/api/v1/models/routes/vision_analysis
```

The model assignments are intentionally kept out of the normal-user interface. Inspect them through the local API above. If a listed local model is not installed, only the feature needing that role fails clearly; the router does not fall back to another model or a cloud tag.

## Local Office exports and report packages

Create Office files directly from a completed result:

- **Save this answer** appears below any evidence-backed grounded answer or agent result. **Save this page result** appears below a PDF/image page-analysis result. Choose DOCX, XLSX, and/or PPTX, then click it. The app copies the displayed answer, any answer table, and the local file/page sources into the files. This includes spreadsheet tables returned by the no-code agent. It does not call the model or agent a second time. The real generated file is previewed in **Saved results** before download.

This workflow is local-only. It does not automatically open a new document, call a cloud service, or invent recommendations.

Each generated package has fixed local filenames:

- `Inspection_Analysis.docx` — readable result, answer table, and source-page register.
- `Risk_Assessment.xlsx` — result table, answer, and source sheets; counts are Excel formulas.
- `Management_Report.pptx` — management brief with the result table and sources.

The equivalent API request is:

```bash
curl -X POST http://localhost:8000/api/v1/deliverables/inspection-package \
  -H 'Content-Type: application/json' \
  -d '{
    "title":"Pump station inspection analysis",
    "summary":"Local operator review package.",
    "findings":["Valve V-14 has no readable identification label."],
    "recommendations":["Replace the label before the next inspection."],
    "sources":[{"filename":"pump_station_report.pdf","page_number":2}],
    "formats":["docx","xlsx","pptx"]
  }'
```

The `files` array returns download URLs. Keep the backend running, then open each URL returned, for example `http://localhost:8000/api/v1/deliverables/DELIVERABLE_ID/docx`. Files are stored only under ignored `data/deliverables/<UUID>/` directories. If the API reports generation failure, first rerun the dependency install command in the active virtual environment:

```bash
python -m pip install -r backend/requirements.txt
```

## Phase 12 local audit and network evidence

Audit evidence is intentionally kept out of the normal-user interface. Use these developer-only local API endpoints when a technical verification is needed:

Inspect the same data without running a model:

```bash
curl http://localhost:8000/api/v1/security/status
curl 'http://localhost:8000/api/v1/audit/events?limit=20'
curl http://localhost:8000/api/v1/audit/summary
```

The audit file is local and ignored by Git at `data/audit/audit.sqlite3`. It is append-only from the application’s API perspective: there is no purge/mutation endpoint. Events intentionally omit confidential payloads. After you run chat, RAG, a document action, a sandbox run, or report generation, call the summary endpoint again to see updated counts.

Interpret the network fields correctly:

- `observed_non_loopback_requests: 0` means no non-loopback destination was recorded by the app’s instrumented Ollama/Qdrant clients.
- It does **not** mean the Mac made no external connection. Host-wide traffic monitoring is not implemented in this prototype.
- A production verification path would add an enforced egress-deny firewall/proxy policy and collect independent firewall, proxy, or eBPF flow logs, then reconcile them with this application ledger.

## Faster local responses

The project now keeps the configured chat/RAG model loaded for 15 minutes (`OLLAMA_CHAT_KEEP_ALIVE=15m`), limits normal answers to 512 generated tokens (`OLLAMA_CHAT_MAX_TOKENS=512`), and sends at most eight recent chat messages as conversational context. This improves repeat requests by avoiding model reloads and unnecessary output.

The first request after starting Ollama can still be slower because the local 9B model must load into memory. If the Mac is under memory pressure, close other large apps. You can trade memory for faster repeat answers by keeping Ollama running; no internet connection is used.

For local multimodal analysis, the project requests an 8,192-token vision context (`OLLAMA_VISION_CONTEXT_TOKENS=8192`). This is necessary for normal high-resolution screenshots that exceed Ollama's 4,096-token default. It uses somewhat more local memory only while the vision model is loaded; if memory is limited, analyze a smaller image.

Restart FastAPI after changing either setting in `.env`.

## Phase 13 frontend polish

With the backend and frontend running, refresh `http://localhost:5173`. The header shows the backend, Ollama, and Qdrant readiness states; use **Refresh services** after starting or restarting a local dependency. The overview shows the current document-ready count and selected report-format count. Use the anchor chips to jump to the existing Assistant, Documents, Page analysis, Knowledge base, Agent workflow, and Reports sections.

On a desktop browser, the left **working tools panel** remains visible while its controls scroll independently. It begins with PDF upload/indexing, then grounded questions and the agent workflow. On a phone-sized window, it becomes a normal top section and the overview metric cards stack for readability. This phase changes visual hierarchy and navigation only; it does not add a model, a cloud connection, or a fake dashboard capability.

## Docker usage

Docker Compose intentionally starts only the local Qdrant vector database:

```bash
docker compose up -d qdrant
```

Run FastAPI on the host with the local Python command shown above. This keeps its loopback-only Ollama client connected to the Ollama daemon running on the same Mac. Do not set `ALLOW_CLOUD_MODELS=true` while `LOCAL_ONLY_MODE=true`; the API rejects this unsafe configuration at startup.

## Phase 2 local-model check

Start the Ollama desktop application or service, then confirm the installed models:

```bash
ollama list
```

Run an explicitly local capability check. This does not call cloud-backed models:

```bash
PYTHONPATH=backend .venv/bin/python scripts/evaluate_local_models.py \
  --model qwen3.5:9b --test general
```

For the reproducible vision fixture:

```bash
node scripts/create_phase2_vision_fixture.mjs
PYTHONPATH=backend .venv/bin/python scripts/evaluate_local_models.py \
  --model gemma4:e2b --test vision --image tests/fixtures/phase2_safety_diagram.png
```
