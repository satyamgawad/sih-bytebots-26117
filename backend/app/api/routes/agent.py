"""Bounded local agent endpoint with visible planning and approved tool selection."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator

from app.agent.service import AgentExecutionMode, AgentRun, AgentStage, LocalDocumentAgent, ToolCallRecord
from app.api.dependencies import get_agent_service, get_audit_service
from app.audit.service import LocalAuditService
from app.rag.service import EmbeddingUnavailableError, KnowledgeBaseNotReadyError, RagError, RetrievedChunk

router = APIRouter(tags=["agent"])


class AgentRunRequest(BaseModel):
    """A bounded goal and optional selected local file for the agent workflow."""

    goal: str = Field(min_length=1, max_length=2_000)
    top_k: int = Field(default=5, ge=1, le=10)
    document_id: str | None = Field(default=None, min_length=1, max_length=64)
    execution_mode: AgentExecutionMode = "auto"

    @field_validator("goal")
    @classmethod
    def goal_must_contain_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("The agent goal must contain text.")
        return value


class AgentStageResponse(BaseModel):
    stage_id: str
    label: str
    status: str
    summary: str
    tool: str | None


class AgentSourceResponse(BaseModel):
    document_id: str
    filename: str
    page_number: int
    section: str
    chunk_number: int
    excerpt: str
    score: float


class ToolCallResponse(BaseModel):
    name: str
    status: str
    duration_ms: float
    input_summary: str


class AgentRunResponse(BaseModel):
    run_id: str
    goal: str
    stages: list[AgentStageResponse]
    tool_calls: list[ToolCallResponse]
    answer: str
    grounded: bool
    model: str | None
    sources: list[AgentSourceResponse]


def stage_response(stage: AgentStage) -> AgentStageResponse:
    return AgentStageResponse(**stage.__dict__)


def source_response(source: RetrievedChunk) -> AgentSourceResponse:
    """Return citations from retrieval payload, never model-generated citations."""
    return AgentSourceResponse(
        document_id=source.document_id,
        filename=source.filename,
        page_number=source.page_number,
        section=f"Page {source.page_number}",
        chunk_number=source.chunk_number,
        excerpt=source.excerpt,
        score=round(source.score, 4),
    )


def tool_call_response(record: ToolCallRecord) -> ToolCallResponse:
    return ToolCallResponse(**record.__dict__)


def run_response(result: AgentRun) -> AgentRunResponse:
    return AgentRunResponse(
        run_id=result.run_id,
        goal=result.goal,
        stages=[stage_response(stage) for stage in result.stages],
        tool_calls=[tool_call_response(record) for record in result.tool_calls],
        answer=result.answer,
        grounded=result.grounded,
        model=result.model,
        sources=[source_response(source) for source in result.sources],
    )


def agent_error(error: RagError) -> HTTPException:
    if isinstance(error, (EmbeddingUnavailableError, KnowledgeBaseNotReadyError)):
        return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error))
    return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error))


@router.post("/agent/runs", response_model=AgentRunResponse, status_code=status.HTTP_200_OK)
def run_agent(
    request: AgentRunRequest,
    agent: LocalDocumentAgent = Depends(get_agent_service),
    audit_service: LocalAuditService = Depends(get_audit_service),
) -> AgentRunResponse:
    """Run the safe Phase 6 local-document workflow with visible stage summaries."""
    try:
        response = run_response(
            agent.run(
                request.goal,
                request.top_k,
                request.document_id,
                request.execution_mode,
            )
        )
    except RagError as error:
        audit_service.record(category="agent_run", component="document_agent", operation="run", status="failed")
        raise agent_error(error) from error
    audit_service.record(
        category="agent_run",
        component="document_agent",
        operation="run",
        status="completed",
        inference_location="local_ollama" if response.model else None,
        model=response.model,
        details={
            "stage_count": len(response.stages),
            "tool_call_count": len(response.tool_calls),
            "source_count": len(response.sources),
        },
    )
    return response
