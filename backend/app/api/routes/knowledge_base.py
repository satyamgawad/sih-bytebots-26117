"""Phase 5 local RAG APIs for indexing, retrieval, and grounded answers."""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.api.dependencies import get_audit_service, get_rag_service
from app.audit.service import LocalAuditService
from app.rag.service import (
    DocumentNotReadyForRagError,
    EmbeddingUnavailableError,
    GroundedAnswer,
    IndexResult,
    KnowledgeBaseNotReadyError,
    LocalRagService,
    RagError,
    RetrievedChunk,
)

router = APIRouter(tags=["knowledge-base"])


class IndexResponse(BaseModel):
    document_id: str
    original_filename: str
    chunk_count: int
    embedding_dimension: int
    embedding_model: str


class KnowledgeQuery(BaseModel):
    question: str = Field(min_length=1, max_length=2_000)
    top_k: int = Field(default=5, ge=1, le=10)
    document_id: str | None = Field(default=None, max_length=64)


class SourceResponse(BaseModel):
    document_id: str
    filename: str
    page_number: int
    section: str
    chunk_number: int
    excerpt: str
    score: float


class SearchResponse(BaseModel):
    sources: list[SourceResponse]


class AnswerResponse(SearchResponse):
    answer: str
    grounded: bool
    model: str | None


def source_response(source: RetrievedChunk) -> SourceResponse:
    """Expose citations from retrieved metadata, not inferred model output."""
    return SourceResponse(
        document_id=source.document_id,
        filename=source.filename,
        page_number=source.page_number,
        section=f"Page {source.page_number}",
        chunk_number=source.chunk_number,
        excerpt=source.excerpt,
        score=round(source.score, 4),
    )


def index_response(result: IndexResult) -> IndexResponse:
    return IndexResponse(**result.__dict__)


def answer_response(result: GroundedAnswer) -> AnswerResponse:
    return AnswerResponse(
        answer=result.answer,
        grounded=result.grounded,
        model=result.model,
        sources=[source_response(source) for source in result.sources],
    )


def handle_rag_error(error: RagError) -> HTTPException:
    if isinstance(error, DocumentNotReadyForRagError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error))
    if isinstance(error, (EmbeddingUnavailableError, KnowledgeBaseNotReadyError)):
        return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error))
    return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error))


@router.post(
    "/knowledge-base/index/{document_id}",
    response_model=IndexResponse,
    status_code=status.HTTP_201_CREATED,
)
def index_document(
    document_id: str,
    service: LocalRagService = Depends(get_rag_service),
    audit_service: LocalAuditService = Depends(get_audit_service),
) -> IndexResponse:
    """Chunk and index one fully extracted local PDF."""
    try:
        response = index_response(service.index_document(document_id))
    except RagError as error:
        audit_service.record(category="knowledge_base", component="rag", operation="index_document", status="failed")
        raise handle_rag_error(error) from error
    audit_service.record(
        category="knowledge_base",
        component="rag",
        operation="index_document",
        status="completed",
        inference_location="local_ollama",
        model=response.embedding_model,
        details={"chunk_count": response.chunk_count, "embedding_dimension": response.embedding_dimension},
    )
    return response


@router.post("/knowledge-base/search", response_model=SearchResponse)
def search_knowledge_base(
    query: KnowledgeQuery,
    service: LocalRagService = Depends(get_rag_service),
    audit_service: LocalAuditService = Depends(get_audit_service),
) -> SearchResponse:
    """Retrieve local source chunks without asking a language model to answer."""
    try:
        sources = service.retrieve(query.question.strip(), query.top_k, **({"document_id": query.document_id} if query.document_id else {}))
    except RagError as error:
        audit_service.record(category="knowledge_base", component="rag", operation="search", status="failed")
        raise handle_rag_error(error) from error
    audit_service.record(
        category="knowledge_base",
        component="rag",
        operation="search",
        status="completed",
        details={"requested_top_k": query.top_k, "source_count": len(sources)},
    )
    return SearchResponse(sources=[source_response(source) for source in sources])


@router.post("/knowledge-base/answer", response_model=AnswerResponse)
def answer_from_knowledge_base(
    query: KnowledgeQuery,
    service: LocalRagService = Depends(get_rag_service),
    audit_service: LocalAuditService = Depends(get_audit_service),
) -> AnswerResponse:
    """Answer using retrieved local chunks and return only canonical citations."""
    try:
        response = answer_response(service.answer(query.question.strip(), query.top_k, **({"document_id": query.document_id} if query.document_id else {})))
    except RagError as error:
        audit_service.record(category="knowledge_base", component="rag", operation="answer", status="failed")
        raise handle_rag_error(error) from error
    audit_service.record(
        category="model_inference",
        component="rag",
        operation="grounded_answer",
        status="completed" if response.grounded else "blocked",
        inference_location="local_ollama" if response.model else None,
        model=response.model,
        details={"requested_top_k": query.top_k, "source_count": len(response.sources)},
    )
    return response
