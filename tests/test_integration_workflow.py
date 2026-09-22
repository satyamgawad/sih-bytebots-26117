"""Phase 14 API-level integration test for the implemented local workbench path.

External local daemons are replaced only at their transport seams. PDF storage,
SQLite metadata, chunking, RAG orchestration, agent stages, office generation,
audit logging, and FastAPI contracts run as production code.
"""

from __future__ import annotations

import asyncio
import json
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.agent.service import LocalDocumentAgent
from app.api.dependencies import (
    get_agent_service,
    get_audit_service,
    get_deliverable_service,
    get_document_service,
    get_ollama_client,
    get_rag_service,
    get_sandbox_service,
    get_tool_registry,
)
from app.audit.service import LocalAuditService
from app.core.config import Settings
from app.deliverables.service import LocalDeliverableService
from app.documents.repository import DocumentRepository
from app.documents.service import DocumentIngestionService
from app.main import create_app
from app.rag.service import LocalRagService
from app.sandbox.models import PythonSandboxResult
from app.tools.knowledge_search import KnowledgeSearchTool
from app.tools.registry import ToolRegistry


def build_pdf_with_text(text: str) -> bytes:
    """Make a minimal, non-confidential selectable-text PDF for the full flow."""
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_reference = writer._add_object(font)
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_reference})}
    )
    stream = DecodedStreamObject()
    safe_text = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream.set_data(f"BT /F1 18 Tf 72 720 Td ({safe_text}) Tj ET".encode("ascii"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


class DeterministicLocalModel:
    """A local transport seam: records no external call and returns stable model-shaped data."""

    def embed(self, *, inputs: list[str], **_: object) -> list[list[float]]:
        return [[0.1, 0.2, 0.3] for _ in inputs]

    def chat(self, **_: object) -> dict[str, object]:
        return {
            "model": "qwen3.5:9b",
            "message": {"role": "assistant", "content": "Grounded local answer."},
            "total_duration": 2_000_000,
            "eval_count": 5,
        }


class MemoryLocalQdrant:
    """A deterministic Qdrant transport seam retaining the real service's point payloads."""

    def __init__(self) -> None:
        self.points: list[dict[str, Any]] = []
        self.vector_size: int | None = None

    def ensure_collection(self, _: str, vector_size: int) -> None:
        self.vector_size = vector_size

    def delete_document_points(self, _: str, document_id: str) -> None:
        self.points = [point for point in self.points if point["payload"]["document_id"] != document_id]

    def upsert_points(self, _: str, points: list[dict[str, Any]]) -> None:
        self.points.extend(points)

    def search(self, _: str, __: list[float], limit: int) -> list[dict[str, object]]:
        return [
            {"score": 0.92, "payload": point["payload"]}
            for point in self.points[:limit]
        ]


class DeterministicSandbox:
    """A Docker transport seam so the HTTP/audit integration runs without a Docker daemon."""

    def execute(self, _: str) -> PythonSandboxResult:
        return PythonSandboxResult(
            execution_id="integration-sandbox-run",
            status="completed",
            exit_code=0,
            stdout="42\n",
            stderr="",
            stdout_truncated=False,
            stderr_truncated=False,
            duration_ms=1.0,
        )


async def run_full_workflow(tmp_path: Path) -> dict[str, object]:
    """Exercise the implemented local happy path through the public HTTP API."""
    settings = Settings(data_dir=tmp_path)
    audit = LocalAuditService(tmp_path)
    documents = DocumentIngestionService(tmp_path, max_upload_size_mb=25)
    repository = DocumentRepository(tmp_path)
    repository.initialize()
    rag = LocalRagService(
        settings=settings,
        repository=repository,
        ollama=DeterministicLocalModel(),  # type: ignore[arg-type]
        qdrant=MemoryLocalQdrant(),  # type: ignore[arg-type]
    )
    registry = ToolRegistry([KnowledgeSearchTool(rag)], audit_service=audit)
    app = create_app()
    app.dependency_overrides.update(
        {
            get_audit_service: lambda: audit,
            get_document_service: lambda: documents,
            get_rag_service: lambda: rag,
            get_ollama_client: lambda: DeterministicLocalModel(),
            get_agent_service: lambda: LocalDocumentAgent(rag, registry),
            get_tool_registry: lambda: registry,
            get_sandbox_service: lambda: DeterministicSandbox(),
            get_deliverable_service: lambda: LocalDeliverableService(tmp_path),
        }
    )
    confidential_question = "What must be kept clear before approval?"
    document_name = "integration_report.pdf"
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        ingested = await client.post(
            "/api/v1/documents",
            files={
                "file": (
                    document_name,
                    build_pdf_with_text("Emergency exits must remain clear before approval."),
                    "application/pdf",
                )
            },
        )
        assert ingested.status_code == 201
        document_id = ingested.json()["document_id"]

        indexed = await client.post(f"/api/v1/knowledge-base/index/{document_id}")
        assert indexed.status_code == 201

        answered = await client.post(
            "/api/v1/knowledge-base/answer",
            json={"question": confidential_question, "top_k": 3},
        )
        assert answered.status_code == 200

        agent_run = await client.post(
            "/api/v1/agent/runs",
            json={"goal": confidential_question, "top_k": 3},
        )
        assert agent_run.status_code == 200

        chat = await client.post(
            "/api/v1/chat",
            json={"messages": [{"role": "user", "content": "Give a short local test response."}]},
        )
        assert chat.status_code == 200

        sandbox = await client.post("/api/v1/sandbox/python", json={"code": "print(6 * 7)"})
        assert sandbox.status_code == 200

        package = await client.post(
            "/api/v1/deliverables/inspection-package",
            json={
                "title": "Integration verification package",
                "summary": "A synthetic local end-to-end verification package.",
                "findings": ["The integrated local workflow completed."],
                "recommendations": ["Review the generated XLSX."],
                "sources": [{"filename": document_name, "page_number": 1}],
                "formats": ["xlsx"],
            },
        )
        assert package.status_code == 201
        downloaded = await client.get(package.json()["files"][0]["download_url"])
        assert downloaded.status_code == 200

        tool_inventory = await client.get("/api/v1/tools")
        audit_events = await client.get("/api/v1/audit/events?limit=100")
        security = await client.get("/api/v1/security/status")

    return {
        "indexed": indexed.json(),
        "answered": answered.json(),
        "agent_run": agent_run.json(),
        "chat": chat.json(),
        "sandbox": sandbox.json(),
        "package": package.json(),
        "downloaded_content_type": downloaded.headers["content-type"],
        "tool_inventory": tool_inventory.json(),
        "audit_events": audit_events.json(),
        "security": security.json(),
        "confidential_question": confidential_question,
        "document_name": document_name,
    }


def test_full_local_workflow_preserves_provenance_and_content_safe_audit_metadata(tmp_path: Path) -> None:
    result = asyncio.run(run_full_workflow(tmp_path))

    assert result["indexed"]["chunk_count"] >= 1  # type: ignore[index]
    assert result["indexed"]["embedding_model"] == "qwen3-embedding:0.6b"  # type: ignore[index]
    assert result["answered"]["grounded"] is True  # type: ignore[index]
    assert result["answered"]["sources"][0]["page_number"] == 1  # type: ignore[index]
    assert result["agent_run"]["grounded"] is True  # type: ignore[index]
    assert result["agent_run"]["tool_calls"][0]["name"] == "search_knowledge_base"  # type: ignore[index]
    assert result["chat"]["inference_location"] == "local_ollama"  # type: ignore[index]
    assert result["sandbox"]["stdout"] == "42\n"  # type: ignore[index]
    assert result["package"]["files"][0]["filename"] == "Risk_Assessment.xlsx"  # type: ignore[index]
    assert "spreadsheetml.sheet" in result["downloaded_content_type"]  # type: ignore[operator]
    assert [tool["name"] for tool in result["tool_inventory"]] == ["search_knowledge_base"]  # type: ignore[index]

    audit_events = result["audit_events"]  # type: ignore[assignment]
    categories = {event["category"] for event in audit_events}  # type: ignore[union-attr]
    assert {"document_processing", "knowledge_base", "model_inference", "tool_execution", "agent_run", "sandbox_execution", "deliverable_generation"} <= categories
    serialized_events = json.dumps(audit_events)
    assert result["confidential_question"] not in serialized_events  # type: ignore[operator]
    assert result["document_name"] not in serialized_events  # type: ignore[operator]

    security = result["security"]  # type: ignore[assignment]
    assert security["local_only_mode"] is True  # type: ignore[index]
    assert security["network_evidence"]["host_wide_network_monitoring"] == "not_implemented"  # type: ignore[index]
