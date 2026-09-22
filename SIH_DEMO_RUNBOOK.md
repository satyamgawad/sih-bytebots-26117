# SIH Demo Runbook

This is the final-stage operating guide for the current prototype. Use only synthetic or explicitly approved non-confidential documents during the presentation.

## What the prototype can demonstrate honestly

| Demonstrate | Exact evidence to show | Do not claim |
|---|---|---|
| Local chat | Model name, `local_ollama`, duration | General autonomous reasoning or document search |
| Local RAG | Explicit indexing, answer source card with filename/page/score | That every answer is correct or that the model generated citations |
| Bounded agent | Visible validation, plan, retrieval, synthesis, provenance stages and one tool call | A general autonomous multi-tool agent |
| OCR/page vision | OCR state change or one visible-page answer | Certified OCR, safety approval, handwriting/table accuracy |
| Docker sandbox | `42`, result status, and hardened settings | Perfect isolation or host-wide security |
| Office packages | Downloaded DOCX/XLSX/PPTX populated from supplied facts | Automatic report analysis or recommendations invented by the system |
| Audit/security | Content-safe event metadata, loopback destinations, stated scope | Machine-wide zero external calls |

## Before judges arrive

Complete this while connected to the internet, then do not install or pull anything during the demo:

```bash
cd /Users/satyam/Documents/SIH
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
npm --prefix frontend install
ollama pull qwen3.5:9b
ollama pull qwen3-embedding:0.6b
ollama pull qwen2.5-coder:7b
docker compose up -d qdrant
docker build --pull --tag sih-python-sandbox:local --file backend/sandbox.Dockerfile backend
bash scripts/build_macos_vision_ocr.sh
PYTHONPATH=backend python -m pytest -q
npm --prefix frontend run build
```

Open three terminals and keep them visible only if a judge asks for implementation evidence.

Terminal 1 (Ollama, only if the Desktop application is not already serving):

```bash
ollama serve
```

Terminal 2 (FastAPI):

```bash
cd /Users/satyam/Documents/SIH
source .venv/bin/activate
python -m uvicorn --app-dir backend app.main:app --reload --port 8000
```

Terminal 3 (frontend):

```bash
cd /Users/satyam/Documents/SIH/frontend
npm run dev
```

Then run the read-only readiness check:

```bash
cd /Users/satyam/Documents/SIH
bash scripts/preflight_demo.sh
```

Expected final line:

```text
All local demo prerequisites passed. This verifies readiness, not host-wide zero egress.
```

If you want to demonstrate offline operation, disconnect networking only **after** all required models, images, packages, and Qdrant data are prepared. This shows the normal local workflow does not need an internet connection; it is still not proof that the whole Mac has never made an external connection.

## Five-minute primary demonstration

Keep the browser at `http://localhost:5173` and use `demo_assets/demo_inspection_report.pdf`. It is synthetic and explicitly demo-only.

| Time | Action | Say this |
|---:|---|---|
| 0:00 | Open **Operational overview** and **Local audit status**. | “This workbench keeps document processing on this machine. The interface shows implemented controls and their limits.” |
| 0:25 | Upload `demo_inspection_report.pdf`. | “The file is validated, stored under a generated local identifier, and text extraction happens locally. We show metadata, not extracted content, in the inventory.” |
| 0:50 | Click **Index for RAG**. | “Indexing is an explicit action: page text is chunked, embedded by the configured local model, and stored in local Qdrant.” |
| 1:20 | Ask the grounded question: `Which condition must be verified before approval?` | “This answer is restricted to retrieved chunks. Its filename/page/score card is generated from retrieval metadata.” |
| 1:55 | Run agent goal: `State this report's purpose using the local documents.` | “This is a bounded, visible workflow: validation, plan, local tool call, evidence-bound synthesis, and provenance check. We do not expose hidden reasoning.” |
| 2:35 | In **Safe Python sandbox**, run `print(6 * 7)`. | “This code runs only in a short-lived Docker container with no network, read-only filesystem, non-root user, and strict limits.” |
| 3:00 | In **Create DOCX, XLSX, PPTX**, enter the prepared facts below, select all formats, and generate. | “These are real Office files generated locally from explicitly supplied facts. The generator does not pretend it autonomously analysed the report.” |
| 3:45 | Open **Local audit status**, click refresh, then show `GET /api/v1/security/status`. | “The event count is persisted locally and omits content. The service reports only app-level evidence, not a fabricated machine-wide zero-egress claim.” |
| 4:25 | Open **Task assignments**. | “Roles are deterministic configuration: chat/RAG, embeddings, vision/OCR, and reserved coding. There is no cloud fallback.” |
| 4:50 | Close with one limitation and next step. | “Our next step is a more capable but policy-controlled multi-tool planner and independent host egress evidence.” |

Prepared report-package input (copy only into the package form, not as an alleged model conclusion):

```text
Title: Synthetic inspection follow-up
Summary: This package records the synthetic report workflow demonstrated locally.
Finding: Verify the stated condition before approval.
Recommendation: Have a qualified reviewer verify the cited condition before approval.
```

Select `demo_inspection_report.pdf` as the source reference and choose DOCX, XLSX, and PPTX. Download at least the XLSX and show the `Summary` sheet's count formulas; open the other formats if time permits.

## Optional multimodal segment

Use this only when the primary flow is already stable. It is slower because a local vision model must load and process a page.

1. Choose `demo_inspection_report.pdf` in **Ask about a PDF page**.
2. Ask: `What is the report purpose?`
3. Show the local model name and duration.
4. Say: “This is page-specific local model output, not a RAG citation or an approval decision.”

For a scanned-PDF OCR state-transition demonstration, create and test a synthetic scan before judges arrive. Do not improvise with an unreviewed confidential scan.

## Recovery paths

| Symptom | Correct response |
|---|---|
| Backend unavailable in browser | Check Terminal 2, activate `.venv`, then run the FastAPI command above. |
| RAG says Qdrant unavailable | Start Docker Desktop and run `docker compose up -d qdrant`; do not claim retrieval worked until re-indexing succeeds. |
| Model unavailable | Run `ollama list`; start Ollama and install only the configured local model before the demo. Do not switch to a cloud model. |
| Sandbox image unavailable | Build `sih-python-sandbox:local` with the command above. Do not run user code on the host as a substitute. |
| OCR helper unavailable | Run `bash scripts/build_macos_vision_ocr.sh`; skip the optional multimodal segment if it cannot be fixed. |
| Office download or rendering issue | Show the generated download link and automated structural test result. Do not claim visual render QA because LibreOffice is not installed. |
| Time is short | Skip OCR/page vision first. Keep the primary RAG → agent → sandbox → audit sequence. |

## Judge questions and concise honest answers

**Why not send the PDF to a cloud AI?**

The prototype's inference and vector-store clients reject remote endpoints and cloud-tagged models in local-only mode. That reduces this application's data-exposure path; it is not a claim of complete host security.

**Why is this agentic rather than a chatbot?**

The document agent executes an observable state machine with a validated goal, plan, typed local knowledge-search tool, conditional synthesis, provenance check, and visible stage summaries. It is bounded, not a general autonomous agent.

**Why RAG?**

The model does not rely on hidden document memory. It receives retrieved local chunks and the API constructs source metadata from the retrieval payload, allowing a reviewer to inspect the evidence.

**How is model routing decided?**

It is a fixed, inspectable task-to-model mapping based on small local capability checks. It is not automatic optimisation, a quality ranking, or a fallback chain.

**How do you prevent unsafe generated code?**

The model is not given host execution. Explicit code goes to a short-lived Docker container with no network, read-only filesystem, non-root user, dropped capabilities, and time/resource/output limits. Docker is still not a perfect security boundary.

**Do you prove that no external API calls occurred?**

We record traffic through the application's instrumented Ollama and Qdrant clients and reject non-loopback configuration. The UI explicitly says host-wide monitoring is not implemented, so we do not claim machine-wide zero external calls.

**Does the system automatically write an approval note from the PDF?**

Not yet. The report generator creates actual DOCX/XLSX/PPTX files from explicitly provided facts; automatic RAG-to-report composition is a future controlled workflow.

**How reliable is OCR/vision?**

It works for the tested synthetic fixture, but it is model output. It is not certified OCR, table parsing, handwriting support, or a safety decision and requires human review.

**What did the automated tests prove?**

They exercise the API workflow end to end with deterministic seams for local model, vector, and Docker transports. They prove integration contracts and privacy-oriented audit plumbing, not model quality, live performance, or host egress.

## Team roles during the presentation

| Role | Responsibility |
|---|---|
| Presenter | Problem, user value, demo narrative, and limitations. |
| Operator | Browser actions, terminal readiness, and recovery checklist. |
| Architecture lead | Local-first architecture, RAG, router, and audit explanation. |
| Security/testing lead | Sandbox controls, verification results, security scope, and judge questions. |
