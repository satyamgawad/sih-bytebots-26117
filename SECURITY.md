# Security posture

## Implemented in Phase 1

- Local-only mode is the default configuration.
- Cloud-model fallback is rejected when local-only mode is enabled.
- The Phase 2 Ollama client accepts only unauthenticated HTTP loopback endpoints.
- The Phase 2 Ollama client rejects models explicitly tagged `:cloud`, including `glm-5.2:cloud`.
- The Phase 3 chat route accepts only bounded `user`/`assistant` history, and its final message must be from the user.
- The browser sends chat content to the configured local Ollama endpoint through the local FastAPI backend.
- Phase 4 PDFs are stored under generated UUID-based filenames, not user-controlled filesystem paths.
- Uploads are size-limited, require a `.pdf` extension and PDF signature, and unreadable/encrypted inputs are rejected.
- The document inventory API returns metadata rather than extracted confidential page text.
- Phase 5 indexing and retrieval allow only HTTP loopback Qdrant endpoints; document vectors are not sent to an external vector database.
- The local RAG configuration rejects embedding-model names explicitly tagged `:cloud`.
- Qdrant is bound to `127.0.0.1:6333`, persists only under the local ignored `data/qdrant/` directory, has telemetry disabled, and disables remote snapshot URL recovery.
- A scanned/textless document cannot be silently indexed as though it were understood.
- RAG citations are built from retrieved Qdrant payload metadata (filename and page), not parsed from model-generated text.
- The Phase 6 document agent accepts a bounded text goal and can invoke only the existing local knowledge-search capability; it has no web, shell, code-execution, OCR, or file-generation tool.
- Agent execution stages are fixed safe summaries. The backend does not expose private model reasoning.
- Phase 7 exposes only explicitly registered local tools. Unknown tool names are rejected; a request cannot name an arbitrary function or shell command.
- `search_knowledge_base` validates a bounded query and result count, has no web or filesystem traversal capability, and returns a safe input summary rather than echoing the confidential query into the tool-call record.
- Phase 8 user Python is executed only in a short-lived Docker container; the API has no host-Python execution fallback.
- Sandbox runs use a pre-built local image with `--pull=never`, `--network=none`, a read-only root filesystem and one-file read-only workspace mount, a non-root UID, dropped capabilities, `no-new-privileges`, resource limits, timeout enforcement, and capped stdout/stderr.
- The sandbox container receives no project source tree, home directory, credentials, or Docker socket. Its unique temporary host job directory is removed after each run.
- Phase 9 resolves uploaded PDFs only through repository-generated filenames; its OCR/page-analysis routes never accept a local filesystem path or arbitrary image upload.
- The macOS PDFKit helper has a fixed `render` operation and receives only the controlled stored PDF path, validated page number, and generated temporary PNG path.
- OCR and page analysis use the explicitly configured local Ollama vision model. Local-only mode rejects a vision model tagged `:cloud`.
- Rendered page PNGs live only under ignored unique `data/ocr_jobs/` or `data/vision_jobs/` directories and are removed in a `finally` block. OCR text is persisted only after a non-empty result; vision answers are not persisted.
- Prompts label PDF content as untrusted and instruct the local model not to follow instructions found in the page. This reduces, but does not eliminate, prompt-injection risk.
- Phase 10 model routing is a fixed enum-to-configuration mapping. It accepts no request-supplied model name and exposes its inventory without contacting Ollama.
- The router has no fallback list. A missing local model fails the affected feature explicitly rather than substituting another local model or a cloud model.
- Local-only startup validation now also rejects `OLLAMA_CODING_MODEL` values tagged `:cloud`.
- Phase 11 report generation uses no model call and has no remote office-conversion service. It accepts bounded structured content rather than an arbitrary input/output path.
- Generated files can be written only below ignored `data/deliverables/<generated UUID>/` directories with fixed names; downloads validate the UUID and requested format before returning a file.
- Source references are treated as display metadata only. The generator does not reopen a caller-supplied source filename or read a document path while generating a package.
- The `generate_inspection_package` tool validates the same schema and returns safe package/download metadata rather than echoing report text into its invocation summary.
- Phase 12 stores local audit records in `data/audit/audit.sqlite3`, an ignored directory with no application deletion or mutation endpoint. Records are deliberately limited to operation metadata; they exclude prompts, responses, document/OCR text, embeddings, uploaded filenames, sandbox code, and generated file content.
- The audit trail records implemented chat/RAG/model operations, tool execution, document processing, sandbox executions, and Office-package generation with safe status/count/timing metadata.
- Instrumented Ollama and Qdrant clients record their own outbound HTTP verb/path and duration, plus a `loopback` destination-scope marker. Client constructors still reject non-loopback endpoints and cloud-tagged models.
- `GET /api/v1/security/status` calculates observed application-level non-loopback calls from the persisted ledger and explicitly reports that host-wide egress monitoring is not implemented.
- `.env` and runtime document/data folders are ignored by Git.
- CORS origins are explicitly configured.

## Not implemented yet

- Model-call audit records
- Network-request monitoring
- Persistent chat history and access control
- Malware scanning, document retention controls, and at-rest encryption
- Authentication and authorization
- Host-wide egress enforcement and independent firewall/proxy/eBPF evidence
- Tamper-evident, encrypted, retained, access-controlled audit logging

This project must not claim zero external calls until those measurements and controls exist. Disabling Qdrant telemetry and restricting its listener are useful configuration controls, not a substitute for host-level network monitoring or a formal egress-deny policy. Docker isolation also does not eliminate host or Docker-daemon vulnerabilities; Docker socket access is privileged, and the local MVP has no authentication, multi-user policy, user-namespace hardening, or host-level egress monitor yet.
