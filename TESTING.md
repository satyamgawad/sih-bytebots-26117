# Testing

Current upgrade checks and known-answer examples are in [UPGRADE_GUIDE.md](UPGRADE_GUIDE.md). Run `PYTHONPATH=backend .venv/bin/python scripts/benchmark_assistant.py` to measure the deterministic 10,000-row workflow. Historical phase sections below describe earlier interfaces.

## Phase 1 verification

```bash
python3 -m compileall -q backend/app
PYTHONPATH=backend pytest -q tests
curl http://localhost:8000/api/v1/health
```

After dependencies are installed, the expected health response includes `status: "ok"`, `local_only_mode: true`, and `cloud_model_fallback_enabled: false`. `GET /api/v1/readiness` additionally checks the live loopback Ollama and Qdrant dependencies without sending document or prompt content.

Phase 1–10 includes tests for the health contract, cloud-fallback configuration guard, local-only Ollama transport, deterministic model-role routing, valid chat responses, malformed chat history, unavailable local-model errors, document extraction and local persistence, scanned/textless detection, malformed PDFs, encrypted PDFs, upload-size rejection, deterministic page-aware chunking, RAG source provenance, relevance-threshold behaviour, explicit embedding-readiness errors, the visible multi-stage agent workflow, deterministic XLSX/CSV analysis, tool input validation, unknown-tool rejection, the truthful tool inventory endpoint, the Docker sandbox command/profile, timeout, capped-output, code-error, unavailable-image, and API behaviours, plus OCR persistence/state transitions and transient one-page vision analysis.

Run the deterministic suite:

```bash
PYTHONPATH=backend .venv/bin/python -m pytest -q
PYTHONPATH=backend .venv/bin/python -m compileall -q backend
```

With Docker Desktop running, validate the real local Qdrant HTTP path. The script creates and deletes only a synthetic collection named `phase5_synthetic_smoke_test`:

```bash
PYTHONPATH=backend .venv/bin/python scripts/verify_local_qdrant.py
```

The end-to-end document indexing/answer check is intentionally opt-in hardware testing: it needs the approved local `qwen3-embedding:0.6b` model installed in a live Ollama service. This project does not fake a passing live embedding test when that model capability is absent.

With an indexed local PDF, exercise the live agent path:

```bash
curl -X POST http://localhost:8000/api/v1/agent/runs \
  -H 'Content-Type: application/json' \
  -d '{"goal":"State this report's purpose using the local documents."}'
```

Check that it returns exactly the safe stage summaries and source metadata. The verification stage confirms output provenance plumbing only; it is not an automatic fact-checker.

Verify the tool inventory separately:

```bash
curl http://localhost:8000/api/v1/tools
```

The expected inventory includes `analyze_document_page`, `analyze_spreadsheet`, `run_python`, and `search_knowledge_base`. `analyze_document_page` renders exactly one stored PDF page temporarily and calls the configured local vision model. `analyze_spreadsheet` reads only a selected local XLSX/CSV file through the application service and never executes user code. Tests still verify that a genuinely unknown name is rejected.

Build the image once, then make a live safe calculation request:

```bash
docker build --pull --tag sih-python-sandbox:local --file backend/sandbox.Dockerfile backend
curl -X POST http://localhost:8000/api/v1/sandbox/python \
  -H 'Content-Type: application/json' \
  -d '{"code":"print(6 * 7)"}'
```

Expected output is `status: "completed"` and `stdout: "42\\n"`. The live timeout acceptance check uses `while True: pass` and must return `status: "timed_out"` after the configured limit; do not run it on the host.

For a Phase 9 live check on macOS, build the local renderer, then ask about the included synthetic PDF page:

```bash
bash scripts/build_macos_vision_ocr.sh
curl -X POST http://localhost:8000/api/v1/documents/DOCUMENT_ID/vision \
  -H 'Content-Type: application/json' \
  -d '{"page_number":1,"question":"What is the report purpose?"}'
```

The response must report `inference_location: "local_ollama"`, the configured local model, and a non-empty answer. A separate scanned-PDF acceptance check should use a non-confidential scan: upload it, call `/ocr`, confirm it moves from `ocr_required` to `ready_for_rag`, then index it deliberately. OCR text remains model output and should be reviewed before any operational use.

For Phase 10, inspect the router without inference:

```bash
curl http://localhost:8000/api/v1/models/routes
```

The expected task names are `chat`, `rag_answer`, `embedding`, `ocr`, `vision_analysis`, and `code_generation`, all with `inference_location: "local_ollama"`. The deterministic test suite also verifies that chat, RAG embedding, RAG synthesis, OCR, and page vision consume their configured route instead of hard-coded feature-local model names.

For Phase 11, run the full suite from the repository root:

```bash
PYTHONPATH=backend .venv/bin/python -m pytest -q
```

`tests/test_deliverables.py` creates a non-confidential test package in Pytest's temporary directory, reopens the DOCX/XLSX/PPTX with their native Python libraries, verifies the DOCX title/source text, XLSX sheets and `COUNTA` formula, PPTX slide count/title, and downloads every generated file through FastAPI. It also verifies a malformed opaque ID receives `404`. On this development Mac, LibreOffice/`soffice` is absent, so automated rendered-page/slides visual QA is deliberately not claimed.

For Phase 12, `tests/test_audit.py` verifies that safe audit metadata persists in a temporary local SQLite ledger, loopback transport events do not include request payloads, the tool registry records tool execution without payload/result content, and `/security/status` labels the host-monitoring boundary correctly. Run everything with:

```bash
PYTHONPATH=backend .venv/bin/python -m pytest -q
```

For Phase 13, verify the client compiles a production bundle:

```bash
cd frontend
npm run build
```

Then run the usual local backend/frontend commands and inspect `http://localhost:5173` at a desktop width and at a narrow mobile width. Confirm that anchor chips reach existing panels, selected agent file/task controls are clear, result tables are readable, and the layout collapses to one column on smaller screens. A controllable browser was not available in the implementation environment, so screenshot-based visual QA is not claimed here.

## Phase 14 integration workflow

Run the complete deterministic verification set from the repository root:

```bash
PYTHONPATH=backend .venv/bin/python -m pytest -q
cd frontend
npm run build
cd ..
docker compose config --quiet
```

Expected result: all Pytest tests pass (currently `67 passed`), the Vite production bundle completes, and Docker Compose prints no error. The Phase 14 workflow test specifically covers this sequence through FastAPI:

1. Upload a synthetic selectable-text PDF and persist its metadata locally.
2. Index its extracted text with real chunking/RAG orchestration and deterministic local-model/vector transports.
3. Ask a grounded knowledge-base question and run the bounded agent.
4. Validate the chat and sandbox HTTP contracts.
5. Generate and download a real XLSX package.
6. Verify tool inventory, audit categories, source provenance, and that question/filename content does not appear in audit events.

This is deterministic integration coverage, not a benchmark of model quality or proof that live Ollama, Qdrant, Docker Desktop, OCR, and a browser are all running. Before a live SIH demonstration, run the manual checks in `DEMO.md` with those local services started.

## Phase 15 demo readiness

After starting Ollama, Qdrant, FastAPI, and the frontend according to `SIH_DEMO_RUNBOOK.md`, run:

```bash
bash scripts/preflight_demo.sh
```

The script is read-only: it checks local command availability, configured local models, Docker/Qdrant/sandbox-image readiness, the macOS helper, and loopback frontend/backend health. It does not pull models, build images, start services, upload documents, or make a non-loopback request. A passing result confirms demonstration readiness only; it does not prove host-wide zero egress.
