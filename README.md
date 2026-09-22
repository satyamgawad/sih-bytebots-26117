# Sovereign On-Premise Agentic AI Workbench

An incremental Smart India Hackathon 2026 prototype for confidential industrial knowledge work. The sovereign demo path will use only local services; it must never silently fall back to a cloud model.

## Current status

**Unified assistant implemented:** one question box selects document search, no-code spreadsheet analysis, local page/image analysis, or conversation. Spreadsheet requests can combine filters, sorting, calculations, and export. Full result snapshots power Excel/Word/PowerPoint exports; conversations persist in this browser. The planner is bounded and deterministic. Read [UPGRADE_GUIDE.md](UPGRADE_GUIDE.md) for current usage, limits, and the demo checklist.

**Phase 15 implemented:** an SIH demo runbook and read-only local preflight script are ready. They give the team a five-minute evidence-led flow, recovery steps, offline-preparation guidance, team roles, and judge answers that distinguish what the prototype measures from what remains future work.

**Beginner polish:** the landing page now provides a four-step guide (check services → upload → index → ask with evidence) and live local readiness badges for FastAPI, Ollama, and Qdrant.

The end-to-end RAG path uses the installed local `qwen3-embedding:0.6b` model. The three initial models were verified as completion/vision/coding models, not embedding models, so the project uses this small dedicated local model rather than silently falling back to a cloud service.

## Repository layout

```text
backend/      FastAPI service and future agent/RAG modules
frontend/     React user interface
tests/        Automated backend, frontend, and integration tests
data/         Local runtime data (ignored except for .gitkeep files)
docs are kept at repository root for easy SIH review
```

Read [SETUP.md](SETUP.md) to run the scaffold. See [ARCHITECTURE.md](ARCHITECTURE.md) for the agreed design.
The measured Phase 2 results and their limitations are in [MODEL_EVALUATION.md](MODEL_EVALUATION.md).
For the current chat API and its scope, see [SETUP.md](SETUP.md) and [LIMITATIONS.md](LIMITATIONS.md).
The complete local retrieval workflow and troubleshooting steps are in [SETUP.md](SETUP.md#phase-5-local-rag).
The Phase 11 report-package workflow and API example are in [SETUP.md](SETUP.md#phase-11-local-office-report-packages).
Audit and security-evidence checks are in [SETUP.md](SETUP.md#phase-12-local-audit-and-network-evidence).
The Phase 13 UI walkthrough is in [SETUP.md](SETUP.md#phase-13-frontend-polish).
The Phase 14 verification matrix is in [TESTING.md](TESTING.md#phase-14-integration-workflow).
Use [SIH_DEMO_RUNBOOK.md](SIH_DEMO_RUNBOOK.md) before a judge presentation and run `bash scripts/preflight_demo.sh` only after local services have been started.
For team onboarding, feature-by-feature usage, and the completed/future roadmap, read [TEAM_ONBOARDING_AND_ROADMAP.md](TEAM_ONBOARDING_AND_ROADMAP.md).

For a step-by-step session that starts the project and tests every feature, use [TOMORROW_FUNCTIONAL_TEST_CHECKLIST.md](TOMORROW_FUNCTIONAL_TEST_CHECKLIST.md).

For a non-confidential upload test, use [demo_inspection_report.pdf](/Users/satyam/Documents/SIH/demo_assets/demo_inspection_report.pdf). It is synthetic and clearly marked as demo-only.
