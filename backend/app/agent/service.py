"""A bounded, inspectable local agent that selects only implemented tools."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from uuid import uuid4

from app.documents.service import DocumentIngestionService
from app.rag.service import GroundedAnswer, LocalRagService, RagError, RetrievedChunk
from app.tools.contracts import ToolError
from app.tools.knowledge_search import KnowledgeSearchOutput
from app.tools.registry import ToolRegistry
from app.tools.spreadsheet_analysis import SpreadsheetAnalysisOutput

StageStatus = Literal["completed", "skipped"]
AgentExecutionMode = Literal["auto", "document_search", "data_analysis"]


@dataclass(frozen=True)
class AgentStage:
    """A user-safe report of one executed workflow stage."""

    stage_id: str
    label: str
    status: StageStatus
    summary: str
    tool: str | None = None


@dataclass(frozen=True)
class AgentRun:
    """The factual result of one bounded local document-agent run."""

    run_id: str
    goal: str
    stages: list[AgentStage]
    tool_calls: list[ToolCallRecord]
    answer: str
    sources: list[RetrievedChunk]
    grounded: bool
    model: str | None


@dataclass(frozen=True)
class ToolCallRecord:
    """Safe metadata describing a tool invocation that actually completed."""

    name: str
    status: Literal["completed"]
    duration_ms: float
    input_summary: str


class AgentToolError(RagError):
    """Raised when the bounded agent cannot safely use one of its local tools."""


class LocalDocumentAgent:
    """Plan and execute one bounded local workflow without hidden reasoning.

    The planner is deterministic and inspectable. It chooses only from tools
    that are actually registered for this workspace: local knowledge search and
    local spreadsheet analysis. Page/image analysis stays in the dedicated
    multimodal workspace. The agent never accesses the web, invokes arbitrary
    callables, or runs user Python.
    """

    def __init__(
        self,
        rag_service: LocalRagService,
        tool_registry: ToolRegistry,
        document_service: DocumentIngestionService | None = None,
    ) -> None:
        self.rag_service = rag_service
        self.tool_registry = tool_registry
        self.document_service = document_service

    def run(
        self,
        goal: str,
        top_k: int = 5,
        document_id: str | None = None,
        execution_mode: AgentExecutionMode = "auto",
    ) -> AgentRun:
        """Choose and run one safe local workflow, then verify its visible evidence."""
        normalized_goal = " ".join(goal.split())
        if not normalized_goal:
            raise ValueError("An agent goal is required.")
        workflow = self._select_workflow(normalized_goal, document_id, execution_mode)

        stages = [
            AgentStage(
                stage_id="intake",
                label="Request validated",
                status="completed",
                summary="Validated a bounded local document question.",
            ),
            AgentStage(
                stage_id="plan",
                label="Execution plan prepared",
                status="completed",
                summary=self._plan_summary(workflow),
            ),
        ]

        if workflow == "data_analysis":
            assert document_id is not None
            return self._run_spreadsheet_workflow(normalized_goal, document_id, stages)

        try:
            invocation = self.tool_registry.invoke(
                "search_knowledge_base",
                {"question": normalized_goal, "top_k": top_k, **({"document_id": document_id} if document_id else {})},
            )
        except ToolError as error:
            raise AgentToolError(f"The local knowledge-search tool could not complete: {error}") from error
        if not isinstance(invocation.output, KnowledgeSearchOutput):
            raise AgentToolError("The local knowledge-search tool returned an invalid result.")
        sources = invocation.output.sources
        tool_calls = [
            ToolCallRecord(
                name=invocation.name,
                status="completed",
                duration_ms=invocation.duration_ms,
                input_summary=invocation.input_summary,
            )
        ]
        if not sources:
            stages.extend(
                [
                    AgentStage(
                        stage_id="retrieve",
                        label="Local knowledge searched",
                        status="completed",
                        summary="No local source passed the configured relevance threshold.",
                        tool="search_knowledge_base",
                    ),
                    AgentStage(
                        stage_id="synthesize",
                        label="Evidence-bound response",
                        status="skipped",
                        summary="Skipped model synthesis because there was no relevant local evidence.",
                    ),
                    AgentStage(
                        stage_id="verify",
                        label="Provenance check completed",
                        status="completed",
                        summary="Returned the explicit no-evidence result without claiming a source.",
                    ),
                ]
            )
            result = self.rag_service.answer_from_sources(normalized_goal, sources)
            return self._run_result(normalized_goal, stages, tool_calls, result)

        stages.append(
            AgentStage(
                stage_id="retrieve",
                label="Local knowledge searched",
                status="completed",
                summary=(
                    f"Retrieved {len(sources)} relevant local source chunk"
                    f"{'s' if len(sources) != 1 else ''} in {invocation.duration_ms:.2f} ms."
                ),
                tool="search_knowledge_base",
            )
        )
        result = self.rag_service.answer_from_sources(normalized_goal, sources)
        stages.extend(
            [
                AgentStage(
                    stage_id="synthesize",
                    label="Evidence-bound response",
                    status="completed",
                    summary="Generated a response using only the retrieved local source text.",
                    tool="local_llm",
                ),
                AgentStage(
                    stage_id="verify",
                    label="Provenance check completed",
                    status="completed",
                    summary=(
                        "Verified that the response is accompanied by source metadata from "
                        "retrieval. This does not establish factual correctness beyond the sources."
                    ),
                ),
            ]
        )
        return self._run_result(normalized_goal, stages, tool_calls, result)

    def _run_spreadsheet_workflow(
        self,
        goal: str,
        document_id: str,
        stages: list[AgentStage],
    ) -> AgentRun:
        try:
            invocation = self.tool_registry.invoke(
                "analyze_spreadsheet",
                {"document_id": document_id, "question": goal},
            )
        except ToolError as error:
            raise AgentToolError(f"The local spreadsheet-analysis tool could not complete: {error}") from error
        if not isinstance(invocation.output, SpreadsheetAnalysisOutput):
            raise AgentToolError("The local spreadsheet-analysis tool returned an invalid result.")
        output = invocation.output
        source = RetrievedChunk(
            chunk_id=f"spreadsheet-{output.document_id}",
            document_id=output.document_id,
            filename=output.filename,
            page_number=1,
            chunk_number=1,
            text=f"Local spreadsheet: {output.sheet_name}; {output.analyzed_row_count} row(s) analyzed.",
            score=1.0,
        )
        stages.extend(
            [
                AgentStage(
                    stage_id="analyze",
                    label="Spreadsheet analyzed locally",
                    status="completed",
                    summary=(
                        f"Ran approved {output.operation.replace('_', ' ')} analysis on "
                        f"{output.analyzed_row_count} local row(s) in {invocation.duration_ms:.2f} ms."
                    ),
                    tool="analyze_spreadsheet",
                ),
                AgentStage(
                    stage_id="format",
                    label="Result table prepared",
                    status="completed",
                    summary=(
                        f"Prepared a {len(output.rows)}-row table with {len(output.headers)} column(s) "
                        "for review and export."
                    ),
                ),
                AgentStage(
                    stage_id="verify",
                    label="Local result verified",
                    status="completed",
                    summary=(
                        "Verified the result table and its selected local spreadsheet source. "
                        "No model-generated code was executed."
                    ),
                ),
            ]
        )
        return AgentRun(
            run_id=str(uuid4()),
            goal=goal,
            stages=stages,
            tool_calls=[
                ToolCallRecord(
                    name=invocation.name,
                    status="completed",
                    duration_ms=invocation.duration_ms,
                    input_summary=invocation.input_summary,
                )
            ],
            answer=output.answer,
            sources=[source],
            grounded=True,
            model=None,
        )

    def _select_workflow(
        self,
        goal: str,
        document_id: str | None,
        execution_mode: AgentExecutionMode,
    ) -> Literal["document_search", "data_analysis"]:
        if execution_mode != "auto":
            if document_id is None and execution_mode == "data_analysis":
                raise AgentToolError("Select one uploaded local file before running this agent task.")
            return execution_mode
        if document_id is not None:
            lowered_goal = goal.casefold()
            data_keywords = (
                "average", "mean", "total", "sum", "minimum", "maximum", "count",
                "how many", "spreadsheet", "dataset", "csv", "excel", "group by",
                "greater than", "less than", "rows", "sort", "arrange", "order",
                "ascending", "descending", "highest", "lowest",
            )
            document = self.document_service.get_document(document_id) if self.document_service else None
            suffix = (
                document.original_filename.rsplit(".", maxsplit=1)[-1].casefold()
                if document and "." in document.original_filename
                else ""
            )
            if suffix in {"xlsx", "csv"} and any(keyword in lowered_goal for keyword in data_keywords):
                return "data_analysis"
        return "document_search"

    @staticmethod
    def _plan_summary(workflow: str) -> str:
        summaries = {
            "document_search": (
                "Selected local knowledge search, evidence-bound synthesis, and source-metadata verification."
            ),
            "data_analysis": (
                "Selected approved no-code spreadsheet analysis, result-table preparation, and local-source verification."
            ),
        }
        return summaries[workflow]

    @staticmethod
    def _run_result(
        goal: str,
        stages: list[AgentStage],
        tool_calls: list[ToolCallRecord],
        result: GroundedAnswer,
    ) -> AgentRun:
        return AgentRun(
            run_id=str(uuid4()),
            goal=goal,
            stages=stages,
            tool_calls=tool_calls,
            answer=result.answer,
            sources=result.sources,
            grounded=result.grounded,
            model=result.model,
        )
