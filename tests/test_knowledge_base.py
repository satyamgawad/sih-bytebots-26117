"""HTTP contract checks for the Phase 5 local RAG endpoints."""

import asyncio

import httpx

from app.api.dependencies import get_rag_service
from app.main import create_app
from app.rag.service import (
    EmbeddingUnavailableError,
    GroundedAnswer,
    IndexResult,
    RetrievedChunk,
)


class FakeRagService:
    source = RetrievedChunk(
        chunk_id="chunk-1",
        document_id="document-1",
        filename="safety_sop.pdf",
        page_number=4,
        chunk_number=2,
        text="Emergency exits must remain clear.",
        score=0.91,
    )

    def index_document(self, document_id: str) -> IndexResult:
        return IndexResult(document_id, "safety_sop.pdf", 3, 3, "qwen3.5:9b")

    def retrieve(self, _: str, __: int) -> list[RetrievedChunk]:
        return [self.source]

    def answer(self, _: str, __: int) -> GroundedAnswer:
        return GroundedAnswer("Keep the emergency exit clear.", [self.source], True, "qwen3.5:9b")


async def request_json(app: object, method: str, path: str, payload: dict[str, object] | None = None):
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.request(method, path, json=payload)


def app_with_rag_service(service: object):
    app = create_app()
    app.dependency_overrides[get_rag_service] = lambda: service
    return app


def test_index_endpoint_returns_factual_index_metadata() -> None:
    response = asyncio.run(
        request_json(app_with_rag_service(FakeRagService()), "POST", "/api/v1/knowledge-base/index/document-1")
    )

    assert response.status_code == 201
    assert response.json()["chunk_count"] == 3
    assert response.json()["embedding_dimension"] == 3


def test_answer_endpoint_returns_citations_from_retrieval() -> None:
    response = asyncio.run(
        request_json(
            app_with_rag_service(FakeRagService()),
            "POST",
            "/api/v1/knowledge-base/answer",
            {"question": "What must remain clear?"},
        )
    )

    assert response.status_code == 200
    body = response.json()
    assert body["grounded"] is True
    assert body["sources"][0]["filename"] == "safety_sop.pdf"
    assert body["sources"][0]["page_number"] == 4
    assert "Emergency exits" in body["sources"][0]["excerpt"]


def test_embedding_readiness_error_is_returned_without_cloud_fallback() -> None:
    class EmbeddingsDisabledRagService:
        def index_document(self, _: str):
            raise EmbeddingUnavailableError(
                "The configured local embedding model is unavailable or does not support "
                "embeddings. Install an approved local embedding model and set "
                "OLLAMA_EMBEDDING_MODEL; cloud fallback is disabled."
            )

    response = asyncio.run(
        request_json(
            app_with_rag_service(EmbeddingsDisabledRagService()),
            "POST",
            "/api/v1/knowledge-base/index/document-1",
        )
    )

    assert response.status_code == 503
    assert "cloud fallback is disabled" in response.json()["detail"]
