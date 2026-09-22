"""Deterministic Phase 6 document-agent workflow and HTTP contract tests."""

import asyncio
from types import SimpleNamespace

import httpx

from app.agent.service import AgentRun, AgentStage, LocalDocumentAgent, ToolCallRecord
from app.api.dependencies import get_agent_service
from app.main import create_app
from app.rag.service import GroundedAnswer, RetrievedChunk
from app.tools.contracts import ToolInvocation
from app.tools.knowledge_search import KnowledgeSearchOutput
from app.tools.spreadsheet_analysis import SpreadsheetAnalysisOutput


class FakeRagService:
    source = RetrievedChunk(
        chunk_id="chunk-1",
        document_id="document-1",
        filename="safety_sop.pdf",
        page_number=2,
        chunk_number=1,
        text="Emergency exits must remain clear.",
        score=0.91,
    )

    def __init__(self, sources: list[RetrievedChunk] | None = None) -> None:
        self.sources = [self.source] if sources is None else sources
        self.retrieval_calls = 0
        self.answer_inputs: list[list[RetrievedChunk]] = []

    def retrieve(self, _: str, __: int) -> list[RetrievedChunk]:
        self.retrieval_calls += 1
        return self.sources

    def answer_from_sources(self, _: str, sources: list[RetrievedChunk]) -> GroundedAnswer:
        self.answer_inputs.append(sources)
        if not sources:
            return GroundedAnswer(
                "No sufficiently relevant information was retrieved from the local knowledge base.",
                [],
                False,
                None,
            )
        return GroundedAnswer("Keep the emergency exit clear.", sources, True, "qwen3.5:9b")


class FakeToolRegistry:
    def __init__(self, rag: FakeRagService) -> None:
        self.rag = rag
        self.calls: list[tuple[str, dict[str, object]]] = []

    def invoke(self, name: str, payload: dict[str, object]) -> ToolInvocation:
        self.calls.append((name, payload))
        sources = self.rag.retrieve(str(payload["question"]), int(payload["top_k"]))
        return ToolInvocation(
            name=name,
            duration_ms=1.25,
            input_summary="Question accepted (27 characters); requested up to 5 source chunks.",
            output=KnowledgeSearchOutput(source_count=len(sources), sources=sources),
        )


def test_agent_executes_visible_multistep_local_workflow() -> None:
    rag = FakeRagService()

    registry = FakeToolRegistry(rag)
    result = LocalDocumentAgent(rag, registry).run(" What must remain clear? ")

    assert result.goal == "What must remain clear?"
    assert [stage.stage_id for stage in result.stages] == [
        "intake",
        "plan",
        "retrieve",
        "synthesize",
        "verify",
    ]
    assert result.stages[2].tool == "search_knowledge_base"
    assert result.stages[3].tool == "local_llm"
    assert result.tool_calls[0].name == "search_knowledge_base"
    assert result.tool_calls[0].duration_ms == 1.25
    assert result.sources[0].page_number == 2
    assert rag.retrieval_calls == 1
    assert registry.calls[0][0] == "search_knowledge_base"
    assert rag.answer_inputs == [[rag.source]]


def test_agent_returns_no_evidence_without_claiming_a_source() -> None:
    rag = FakeRagService(sources=[])

    result = LocalDocumentAgent(rag, FakeToolRegistry(rag)).run("What is the cafeteria menu?")

    assert result.grounded is False
    assert result.sources == []
    assert result.stages[3].status == "skipped"
    assert "no relevant local evidence" in result.stages[3].summary.lower()


def test_agent_selects_the_approved_spreadsheet_tool_and_verifies_a_result_table() -> None:
    class SpreadsheetToolRegistry:
        def __init__(self) -> None:
            self.calls: list[tuple[str, dict[str, object]]] = []

        def invoke(self, name: str, payload: dict[str, object]) -> ToolInvocation:
            self.calls.append((name, payload))
            return ToolInvocation(
                name=name,
                duration_ms=2.75,
                input_summary="Selected local spreadsheet accepted; analysis request contains 30 character(s).",
                output=SpreadsheetAnalysisOutput(
                    document_id="sheet-1",
                    filename="members.xlsx",
                    sheet_name="Members",
                    operation="grouped_aggregate",
                    answer="**Local data analysis result**\n\n| City | Average Age |\n| --- | --- |\n| Mumbai | 37.5 |",
                    headers=["City", "Average Age"],
                    rows=[["Mumbai", "37.5"]],
                    analyzed_row_count=3,
                    source_row_count=3,
                    source_was_truncated=False,
                    result_was_truncated=False,
                ),
            )

    class SpreadsheetDocuments:
        def get_document(self, _: str) -> object:
            return SimpleNamespace(original_filename="members.xlsx")

    registry = SpreadsheetToolRegistry()
    result = LocalDocumentAgent(FakeRagService(), registry, SpreadsheetDocuments()).run(
        "Arrange average age by city in descending order.",
        document_id="sheet-1",
    )

    assert registry.calls == [
        (
            "analyze_spreadsheet",
            {
                "document_id": "sheet-1",
                "question": "Arrange average age by city in descending order.",
            },
        )
    ]
    assert [stage.stage_id for stage in result.stages] == ["intake", "plan", "analyze", "format", "verify"]
    assert result.tool_calls[0].name == "analyze_spreadsheet"
    assert result.sources[0].filename == "members.xlsx"
    assert result.model is None


class FakeAgentService:
    def run(
        self,
        goal: str,
        _: int,
        _document_id: str | None = None,
        _execution_mode: str = "auto",
    ) -> AgentRun:
        source = FakeRagService.source
        return AgentRun(
            run_id="run-1",
            goal=goal,
            stages=[
                AgentStage(
                    "retrieve",
                    "Local knowledge searched",
                    "completed",
                    "Retrieved 1 relevant local source chunk.",
                    "search_knowledge_base",
                )
            ],
            tool_calls=[
                ToolCallRecord(
                    "search_knowledge_base",
                    "completed",
                    2.5,
                    "Question accepted (27 characters); requested up to 3 source chunks.",
                )
            ],
            answer="Keep the emergency exit clear.",
            sources=[source],
            grounded=True,
            model="qwen3.5:9b",
        )


async def post_json(app: object, path: str, payload: dict[str, object]) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(path, json=payload)


def test_agent_endpoint_exposes_safe_stages_and_retrieval_citations() -> None:
    app = create_app()
    app.dependency_overrides[get_agent_service] = lambda: FakeAgentService()

    response = asyncio.run(
        post_json(app, "/api/v1/agent/runs", {"goal": "What must remain clear?", "top_k": 3})
    )

    assert response.status_code == 200
    body = response.json()
    assert body["run_id"] == "run-1"
    assert body["stages"][0]["tool"] == "search_knowledge_base"
    assert body["tool_calls"][0]["duration_ms"] == 2.5
    assert body["sources"][0]["filename"] == "safety_sop.pdf"
    assert body["sources"][0]["page_number"] == 2


def test_agent_endpoint_rejects_whitespace_only_goal() -> None:
    app = create_app()
    app.dependency_overrides[get_agent_service] = lambda: FakeAgentService()

    response = asyncio.run(post_json(app, "/api/v1/agent/runs", {"goal": "   "}))

    assert response.status_code == 422
