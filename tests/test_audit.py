"""Phase 12 checks for local audit evidence and its explicit network boundary."""

import asyncio
from typing import Any

import httpx

from app.api.dependencies import get_audit_service
from app.audit.service import LocalAuditService
from app.inference.ollama import LocalOllamaClient
from app.main import create_app
from app.tools.contracts import ToolInvocation, ToolSpec
from app.tools.registry import ToolRegistry


class LocalOnlyTool:
    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="local_test_tool",
            description="A non-networked test tool.",
            input_schema={"type": "object"},
            output_schema={"type": "object"},
        )

    def invoke(self, payload: dict[str, object]) -> ToolInvocation:
        return ToolInvocation(
            name="local_test_tool",
            duration_ms=1.25,
            input_summary="Input accepted.",
            output={"ok": True},
        )


def test_audit_service_persists_safe_local_event_metadata_and_calculates_counts(tmp_path) -> None:
    audit = LocalAuditService(tmp_path)
    audit.record(
        category="outbound_request",
        component="ollama",
        operation="POST /api/chat",
        status="completed",
        inference_location="local_ollama",
        model="qwen3.5:9b",
        duration_ms=24.3,
        details={"destination_scope": "loopback", "message_count": 2},
    )

    event = audit.list_events()[0]
    summary = audit.summary()

    assert event.details == {"destination_scope": "loopback", "message_count": 2}
    assert event.model == "qwen3.5:9b"
    assert summary.total_events == 1
    assert summary.observed_outbound_requests == 1
    assert summary.observed_non_loopback_requests == 0


def test_ollama_client_records_loopback_transport_without_recording_payload(monkeypatch, tmp_path) -> None:
    class FakeResponse:
        def __enter__(self) -> "FakeResponse":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def read(self) -> bytes:
            return b'{"models": []}'

    def fake_urlopen(*args: Any, **kwargs: Any) -> FakeResponse:
        return FakeResponse()

    monkeypatch.setattr("app.inference.ollama.urlopen", fake_urlopen)
    audit = LocalAuditService(tmp_path)
    client = LocalOllamaClient("http://127.0.0.1:11434", audit_service=audit)

    assert client.list_models() == []
    event = audit.list_events()[0]
    assert event.category == "outbound_request"
    assert event.component == "ollama"
    assert event.operation == "GET /api/tags"
    assert event.details == {"destination_scope": "loopback"}


def test_tool_registry_records_execution_without_payload_or_result(tmp_path) -> None:
    audit = LocalAuditService(tmp_path)
    registry = ToolRegistry([LocalOnlyTool()], audit_service=audit)

    registry.invoke("local_test_tool", {"sensitive": "not recorded"})

    event = audit.list_events()[0]
    assert event.category == "tool_execution"
    assert event.operation == "local_test_tool"
    assert event.details == {}


def test_security_status_labels_application_ledger_and_host_monitoring_boundary(tmp_path) -> None:
    app = create_app()
    audit = LocalAuditService(tmp_path)
    app.dependency_overrides[get_audit_service] = lambda: audit

    async def get_status() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get("/api/v1/security/status")

    response = asyncio.run(get_status())

    assert response.status_code == 200
    body = response.json()
    assert body["local_only_mode"] is True
    assert body["network_evidence"]["application_outbound_ledger"] == "implemented"
    assert body["network_evidence"]["host_wide_network_monitoring"] == "not_implemented"
    assert body["audit_summary"]["observed_non_loopback_requests"] == 0
