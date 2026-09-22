# Phase 2 — Local model evaluation

## Scope and method

This is a small capability check performed on 2026-08-27, not a general benchmark. Each request used Ollama 0.33.0 on the development MacBook Air described in the project requirements. Requests used a non-confidential synthetic prompt, `temperature: 0`, and `keep_alive: "0"` so one large model was unloaded after each check.

`glm-5.2:cloud` was not invoked because it is incompatible with the sovereign demo workflow. `qwen3.5:latest` and `qwen3.5:9b` resolve to the same local model ID, so only the explicit `qwen3.5:9b` tag was tested.

## Installed model metadata observed

| Model | Local size | Advertised capabilities |
|---|---:|---|
| `qwen3.5:9b` | 6.6 GB | completion, vision, tools, thinking |
| `gemma4:e2b` | 7.2 GB | completion, vision, audio, tools, thinking |
| `qwen2.5-coder:7b` | 4.7 GB | completion, tools, insert |

## Measured checks

| Model / task | Result | Total duration | Load duration | Observation |
|---|---|---:|---:|---|
| `qwen3.5:9b` / risk calculation | Correct score `12`; valid bare JSON | 6071.26 ms | 3681.08 ms | Followed the requested response format in this one check. |
| `gemma4:e2b` / risk calculation | Correct score `12`; JSON wrapped in Markdown fences | 4812.29 ms | 3970.80 ms | Requires output cleanup/validation before JSON parsing. |
| `qwen2.5-coder:7b` / pressure-force function | Formula and negative-input guard were correct on visual review; code wrapped in Markdown fences | 5699.34 ms | 2382.66 ms | Generated code was **not executed** in Phase 2; Phase 8 will use the Docker sandbox. |
| `gemma4:e2b` / synthetic safety image | Identified valve, red colour, and warning symbol | 4114.49 ms | 3349.17 ms | Confirms image input worked for this simple fixture. |
| `qwen3.5:9b` / synthetic safety image | Identified valve, red colour, and warning symbol; valid bare JSON | 4800.73 ms | 2595.84 ms | Confirms image input worked for this simple fixture. |

The reported duration includes first-load overhead and one short response. It must not be presented as general throughput, a production latency SLA, or a model-quality ranking.

## Provisional integration decision

- **General/document reasoning candidate:** `qwen3.5:9b`, because it returned valid bare JSON for the controlled structured-output check.
- **Vision candidate:** `qwen3.5:9b`, because it passed the simple image check and followed the requested JSON format. `gemma4:e2b` remains a validated local vision alternative but used Markdown fences in both structured checks.
- **Coding candidate:** `qwen2.5-coder:7b`, because it produced a correct-looking implementation for the controlled coding task. Its output must be treated as untrusted until Phase 8 sandbox execution.

These are configuration candidates, not a quality ranking. Phase 10 turns them into an explicit deterministic local routing policy: general text/RAG uses `qwen3.5:9b`, embeddings use `qwen3-embedding:0.6b`, vision/OCR uses `qwen3.5:9b`, and the reserved code-generation role uses `qwen2.5-coder:7b`. This policy remains provisional because it is based on small capability checks rather than a representative benchmark.

## Phase 5 embedding compatibility check

On 2026-08-27, `ollama show` was also checked for each initially installed local model. None advertised the `embedding` capability: their displayed embedding lengths are model metadata, not proof that the model can service `/api/embed`. A direct embedding request to `qwen3.5:9b` returned HTTP 501 stating that the model server does not support embeddings.

The project therefore does **not** repurpose a chat model as a fake embedding model. After the initial inspection, the dedicated approximately 639 MB local `qwen3-embedding:0.6b` model was pulled. `ollama show` reported the `embedding` capability and a 1024-dimensional vector. A live acceptance check indexed the synthetic `demo_inspection_report.pdf`, retrieved its page-1 chunk through local Qdrant, and returned a local answer with the API-generated source metadata. This is a functional check, not a general embedding-quality benchmark.

## Phase 9 page-analysis acceptance check

On 2026-08-27, the local macOS PDFKit helper rendered the one-page synthetic demo report to a local PNG at a 2200-pixel longest side. A live `POST /api/v1/documents/{document_id}/vision` request using `qwen3.5:9b` answered the report-purpose question correctly as “validate local document extraction” in 26,654.50 ms. The rendered page was visually inspected before the request and temporary job data was deleted by the service afterward.

For an OCR state-transition smoke test, that same synthetic PNG was wrapped in a one-page image-only PDF. `pypdf` extracted zero characters from it; after upload, the API correctly marked it `ocr_required`. The live local OCR call produced 895 stored text characters, changed the document to `ready_for_rag`, and its stored text began with the visible “DEMO ONLY - NOT REAL INDUSTRIAL DATA” heading.

This confirms the local PDF-page-to-local-vision path for this clear, machine-generated document. It is not an OCR-quality benchmark: handwriting, rotated scans, poor resolution, tables, languages other than English, and adversarial page content still require a representative evaluation set and human review.

## Limitations and next evaluation steps

- One prompt per task cannot establish broad quality or reliability.
- The image fixture validates basic visual input only; it does not validate handwriting, real photographs, scanned PDFs, diagrams with dense labels, or safety-critical judgement.
- Structured output must be parsed and validated; prompts alone do not guarantee bare JSON.
- The local client protects its own Ollama endpoint choice but does not measure host-wide network traffic.
- A future evaluation set should use redacted industrial scenarios with expected answers, citation accuracy, response time, peak memory, and failure rates.
