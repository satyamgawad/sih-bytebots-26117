"""The first real Phase 7 tool: validated local knowledge-base search."""

from __future__ import annotations

from time import perf_counter

from pydantic import BaseModel, Field, field_validator

from app.rag.service import LocalRagService, RagError, RetrievedChunk
from app.tools.contracts import (
    ToolExecutionError,
    ToolInputValidationError,
    ToolInvocation,
    ToolSpec,
)


class KnowledgeSearchInput(BaseModel):
    """Bounded input accepted by the local retrieval tool."""

    question: str = Field(min_length=1, max_length=2_000)
    top_k: int = Field(default=5, ge=1, le=10)
    document_id: str | None = Field(default=None, max_length=64)

    @field_validator("question")
    @classmethod
    def question_must_contain_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("The search question must contain text.")
        return value


class KnowledgeSearchOutput(BaseModel):
    """Structured output retained inside the agent, with source provenance."""

    source_count: int
    sources: list[RetrievedChunk]

    model_config = {"arbitrary_types_allowed": True}


class KnowledgeSearchTool:
    """Call the existing RAG retriever through a bounded, local tool contract."""

    _NAME = "search_knowledge_base"

    def __init__(self, rag_service: LocalRagService) -> None:
        self.rag_service = rag_service

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self._NAME,
            description=(
                "Search explicitly indexed local document chunks and return page-level "
                "source metadata. It does not access the web or unindexed files."
            ),
            input_schema=KnowledgeSearchInput.model_json_schema(),
            output_schema={
                "type": "object",
                "properties": {
                    "source_count": {"type": "integer"},
                    "sources": {"type": "array", "description": "Retrieved local source chunks."},
                },
                "required": ["source_count", "sources"],
            },
        )

    def invoke(self, payload: dict[str, object]) -> ToolInvocation:
        try:
            request = KnowledgeSearchInput.model_validate(payload)
        except ValueError as error:
            raise ToolInputValidationError("Invalid input for search_knowledge_base.") from error

        started_at = perf_counter()
        try:
            sources = self.rag_service.retrieve(request.question.strip(), request.top_k, **({"document_id": request.document_id} if request.document_id else {}))
        except RagError as error:
            raise ToolExecutionError(str(error)) from error

        return ToolInvocation(
            name=self._NAME,
            duration_ms=round((perf_counter() - started_at) * 1000, 2),
            input_summary=(
                f"Question accepted ({len(request.question.strip())} characters); "
                f"requested up to {request.top_k} source chunks."
            ),
            output=KnowledgeSearchOutput(source_count=len(sources), sources=sources),
        )
