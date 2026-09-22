"""Phase 7 local-tool validation, registry, and HTTP-inventory checks."""

import asyncio

import httpx
import pytest

from app.api.dependencies import get_tool_registry
from app.main import create_app
from app.rag.service import RetrievedChunk
from app.tools.contracts import ToolInputValidationError, ToolNotFoundError
from app.tools.knowledge_search import KnowledgeSearchOutput, KnowledgeSearchTool
from app.tools.registry import ToolRegistry


class FakeRagService:
    source = RetrievedChunk(
        chunk_id="chunk-1",
        document_id="document-1",
        filename="safety_sop.pdf",
        page_number=3,
        chunk_number=1,
        text="Emergency exits must remain clear.",
        score=0.91,
    )

    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []

    def retrieve(self, question: str, top_k: int):
        self.calls.append((question, top_k))
        return [self.source]


def test_registered_knowledge_tool_validates_and_returns_structured_local_output() -> None:
    rag = FakeRagService()
    registry = ToolRegistry([KnowledgeSearchTool(rag)])

    invocation = registry.invoke(
        "search_knowledge_base",
        {"question": "What must remain clear?", "top_k": 3},
    )

    assert invocation.name == "search_knowledge_base"
    assert "What must remain clear" not in invocation.input_summary
    assert isinstance(invocation.output, KnowledgeSearchOutput)
    assert invocation.output.source_count == 1
    assert invocation.output.sources[0].page_number == 3
    assert rag.calls == [("What must remain clear?", 3)]


def test_tool_registry_rejects_unknown_tool_and_invalid_tool_input() -> None:
    registry = ToolRegistry([KnowledgeSearchTool(FakeRagService())])

    with pytest.raises(ToolNotFoundError):
        registry.invoke("run_python", {})
    with pytest.raises(ToolInputValidationError):
        registry.invoke("search_knowledge_base", {"question": "   ", "top_k": 5})


async def get_json(app: object, path: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(path)


def test_tools_endpoint_lists_only_implemented_local_tools() -> None:
    app = create_app()
    app.dependency_overrides[get_tool_registry] = lambda: ToolRegistry([KnowledgeSearchTool(FakeRagService())])

    response = asyncio.run(get_json(app, "/api/v1/tools"))

    assert response.status_code == 200
    body = response.json()
    assert [tool["name"] for tool in body] == ["search_knowledge_base"]
    assert "input_schema" in body[0]
