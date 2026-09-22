# Tomorrow’s Functional Test Checklist

Use this document to start the project and test every implemented feature in a predictable order. Tick each item only after the expected result appears.

## 1. Before starting

- [ ] Docker Desktop is installed and can show **Engine running**.
- [ ] Ollama and the approved local models are installed.
- [ ] The project folder is `/Users/satyam/Documents/SIH`.
- [ ] Docker Compose intentionally starts Qdrant only. The backend runs locally so it can reach host-installed Ollama.

Check local models once:

```bash
ollama list
```

Expected models:

```text
qwen3.5:9b
qwen3-embedding:0.6b
qwen2.5-coder:7b
```

## 2. Start the project

Open three terminals in VS Code. Keep them open while testing.

### Terminal 1 — Qdrant vector database

Open Docker Desktop and wait for **Engine running**. Then run:

```bash
cd /Users/satyam/Documents/SIH
docker compose up -d qdrant
docker compose ps qdrant
```

Expected: `qdrant` shows as `running`.

### Terminal 2 — Ollama local models

Run this only when Ollama is not already running:

```bash
ollama serve
```

If it reports that the address is already in use, Ollama is already running. Leave it as it is.

### Terminal 3 — Local FastAPI backend

```bash
cd /Users/satyam/Documents/SIH
source .venv/bin/activate
python -m uvicorn --app-dir backend app.main:app --reload --port 8000
```

Expected:

```text
Uvicorn running on http://127.0.0.1:8000
```

### Terminal 4 — React frontend

```bash
cd /Users/satyam/Documents/SIH/frontend
npm run dev
```

Open http://localhost:5173.

## 3. First health checks

Open these URLs in the browser:

- [ ] Frontend: http://localhost:5173
- [ ] Backend health: http://127.0.0.1:8000/api/v1/health
- [ ] Local dependency readiness: http://127.0.0.1:8000/api/v1/readiness

Expected: the backend returns JSON responses and the frontend shows the configured local model, **Local-only configured**, and ready states for Ollama and Qdrant.

For a first-time team member, start with the four-step guide at the top of the frontend: **Check services → Upload a PDF → Index for RAG → Ask with evidence**.

## 4. Test every feature

### A. Local chat

- [ ] In **Ask the local assistant**, send: `Explain what a local-only AI workbench is in two points.`
- [ ] Confirm that a response appears and shows a local model in the conversation header.
- [ ] Confirm no cloud model is named.

### B. PDF ingestion

- [ ] In **PDF ingestion**, upload one normal text-based PDF under 25 MB.
- [ ] Confirm its filename, page count, and `Ready for RAG` status appear.
- [ ] Confirm the upload message says the PDF is stored locally.

### C. OCR for a scanned PDF

Use a scanned/image-only PDF if available.

- [ ] Upload the scanned PDF.
- [ ] Confirm it shows `OCR required`.
- [ ] Click **Run local OCR**.
- [ ] Confirm it becomes `Ready for RAG` when OCR succeeds.

Note: the current OCR helper is macOS-specific and relies on local PDFKit/Vision capabilities.

### D. RAG indexing

- [ ] For a `Ready for RAG` document, click **Index for RAG**.
- [ ] Wait for a success message showing the number of local chunks indexed.
- [ ] Do not continue until indexing completes.

### E. Knowledge-base answer

- [ ] In **Ask about indexed local documents**, ask a fact that exists in the uploaded PDF.
- [ ] Confirm that an answer appears.
- [ ] Confirm the answer includes **Retrieved evidence** cards.
- [ ] Expand **View retrieved excerpt** and check that the evidence came from the uploaded PDF.

### F. Local document agent

- [ ] In **Run a document task**, ask: `List people belonging to Mumbai in a table.`
- [ ] Confirm the workflow stages show retrieval, synthesis, and verification.
- [ ] Confirm **search knowledge base** appears under Executed tools.
- [ ] Confirm the final result displays a table for record-style results.
- [ ] Confirm table source references match the retrieved evidence cards.

Important: the agent searches only indexed local documents. It does not access the internet or general unindexed files.

### G. Tool inventory

- [ ] Read the **Implemented local tools** list.
- [ ] Confirm it includes local knowledge search, safe Python, page analysis, and report generation as configured in the current project.
- [ ] Explain to the team that the document agent is deliberately allowed to use only the bounded knowledge-search tool.

### H. Safe Python sandbox

- [ ] In **Safe Python sandbox**, run:

```python
print(6 * 7)
```

- [ ] Confirm the output is `42`.
- [ ] Explain that it runs in a short-lived Docker container with no network, resource limits, and no writable project mount.

### I. PDF page vision

- [ ] Select an uploaded PDF and a valid page number.
- [ ] Ask: `Summarize the visible page and identify important details.`
- [ ] Click **Analyze page locally**.
- [ ] Confirm an answer and local model metadata appear.

### J. Model routing

- [ ] Review the **Task assignments** panel.
- [ ] Confirm chat/RAG/OCR/vision/embedding/coding roles show local model names.
- [ ] Confirm no cloud fallback is enabled.

### K. Office report package

Fill the **Create DOCX, XLSX, PPTX** form with a title, summary, at least one finding, and optional recommendations.

- [ ] Select DOCX, XLSX, and PPTX.
- [ ] Click **Generate report package**.
- [ ] Download each generated file.
- [ ] Open the DOCX in Word/Pages, XLSX in Excel/Numbers, and PPTX in PowerPoint/Keynote.
- [ ] Confirm the files contain the details entered into the form.

### L. Security and audit evidence

- [ ] Open the **Local audit status** panel.
- [ ] Click **Refresh audit status** after performing the tests above.
- [ ] Confirm audit event and outbound-call counts increase.
- [ ] Confirm observed non-loopback calls remain `0` for the local workflow.
- [ ] Explain the boundary: this is application-level evidence for its Ollama and Qdrant clients, not a host-wide network monitor.

## 5. Final quality checks

From the repository root, run:

```bash
source .venv/bin/activate
PYTHONPATH=backend python -m pytest -q
```

Expected: all tests pass.

Build the frontend:

```bash
cd /Users/satyam/Documents/SIH/frontend
npm run build
```

Expected: `built` appears with no TypeScript errors.

## 6. Common fixes

| Problem | Fix |
|---|---|
| `docker.sock` or Docker API error | Start/restart Docker Desktop and wait for **Engine running**. |
| Qdrant is unavailable | Run `docker compose up -d qdrant`. |
| Port 8000 is already in use | Do not start a second backend. Use the existing local Uvicorn backend, or stop it before restarting. |
| No models or Ollama error | Start Ollama, then check `ollama list`. |
| Agent says knowledge search could not complete | Ensure Qdrant is running, a PDF is indexed, and the backend is the local Uvicorn process. |
| No relevant local evidence | Ask about the actual content of an indexed PDF; the system does not use internet knowledge. |
| Result is not a table | Ask a record/comparison query explicitly, for example `List people belonging to Mumbai in a table.` |
| Frontend does not reflect code changes | Refresh the browser; confirm `npm run dev` is still running. |

## 7. Shutdown after testing

Press `Ctrl+C` in the frontend and backend terminals. Qdrant can remain available, or stop it with:

```bash
cd /Users/satyam/Documents/SIH
docker compose stop qdrant
```

Do not delete Docker volumes or project data unless the team intentionally wants to remove local documents and the vector index.
