"""Deterministic Phase 5 RAG tests with local-service fakes."""

from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.core.config import Settings
from app.documents.models import DocumentDetailRecord, StoredDocumentPage
from app.inference.ollama import OllamaError
from app.rag.chunker import TextChunker
from app.rag.service import (
    DocumentNotReadyForRagError,
    EmbeddingUnavailableError,
    LocalRagService,
)


class FakeRepository:
    def __init__(self, document: DocumentDetailRecord, pages: list[StoredDocumentPage]) -> None:
        self.document = document
        self.pages = pages
        self.replaced_chunks = []

    def get(self, _: str) -> DocumentDetailRecord:
        return self.document

    def get_pages(self, _: str) -> list[StoredDocumentPage]:
        return self.pages

    def replace_chunks(self, _: str, chunks: list[object]) -> None:
        self.replaced_chunks = chunks


class FakeOllama:
    def __init__(self) -> None:
        self.embedded_inputs: list[str] = []
        self.chat_messages: list[dict[str, str]] = []
        self.embedding_models: list[str] = []
        self.chat_models: list[str] = []

    def embed(self, *, inputs: list[str], model: str, **_: object) -> list[list[float]]:
        self.embedded_inputs.extend(inputs)
        self.embedding_models.append(model)
        return [[0.2, 0.4, 0.6] for _ in inputs]

    def chat(self, *, messages: list[dict[str, str]], model: str, **_: object) -> dict[str, object]:
        self.chat_messages = messages
        self.chat_models.append(model)
        return {"model": "qwen3.5:9b", "message": {"content": "Grounded local answer."}}


class FakeQdrant:
    def __init__(self) -> None:
        self.collection_size = None
        self.upserted_points = []
        self.deleted_document_id = None
        self.search_points: list[dict[str, object]] = []

    def ensure_collection(self, _: str, vector_size: int) -> None:
        self.collection_size = vector_size

    def delete_document_points(self, _: str, document_id: str) -> None:
        self.deleted_document_id = document_id

    def upsert_points(self, _: str, points: list[dict[str, object]]) -> None:
        self.upserted_points = points

    def search(self, _: str, __: list[float], ___: int) -> list[dict[str, object]]:
        return self.search_points


def build_service(tmp_path: Path, *, ocr_required: bool = False):
    document = DocumentDetailRecord(
        document_id="document-1",
        original_filename="safety_sop.pdf",
        page_count=1,
        text_char_count=70,
        ingestion_status="ocr_required" if ocr_required else "ready_for_rag",
        ocr_required=ocr_required,
        created_at=datetime.now(timezone.utc),
        sha256="abc",
        size_bytes=100,
        ocr_required_pages=[1] if ocr_required else [],
    )
    pages = [
        StoredDocumentPage(
            document_id="document-1",
            original_filename="safety_sop.pdf",
            page_number=1,
            text="Emergency exits must remain clear. Inspect the relief valve before approval.",
        )
    ]
    repository = FakeRepository(document, pages)
    ollama = FakeOllama()
    qdrant = FakeQdrant()
    settings = Settings(data_dir=tmp_path, rag_min_score=0.35)
    service = LocalRagService(settings, repository, ollama, qdrant, TextChunker(max_chars=50, overlap_chars=10))
    return service, repository, ollama, qdrant


def test_chunker_keeps_page_provenance_and_overlap() -> None:
    page = StoredDocumentPage(
        document_id="doc-1",
        original_filename="sop.pdf",
        page_number=3,
        text="one two three four five six seven eight nine ten eleven twelve thirteen fourteen",
    )
    chunks = TextChunker(max_chars=30, overlap_chars=8).chunk_pages([page])

    assert len(chunks) >= 2
    assert {chunk.page_number for chunk in chunks} == {3}
    assert chunks[0].end_offset > chunks[1].start_offset


def test_indexing_embeds_chunks_and_preserves_metadata(tmp_path: Path) -> None:
    service, repository, _, qdrant = build_service(tmp_path)

    result = service.index_document("document-1")

    assert result.chunk_count == len(repository.replaced_chunks)
    assert result.embedding_dimension == 3
    assert qdrant.collection_size == 3
    assert qdrant.deleted_document_id == "document-1"
    assert qdrant.upserted_points[0]["payload"]["filename"] == "safety_sop.pdf"
    assert qdrant.upserted_points[0]["payload"]["page_number"] == 1
    assert repository.replaced_chunks[0].embedding_model == "qwen3-embedding:0.6b"
    assert service.ollama.embedding_models == ["qwen3-embedding:0.6b"]


def test_deleting_document_index_removes_only_that_documents_vectors(tmp_path: Path) -> None:
    service, _, _, qdrant = build_service(tmp_path)

    service.delete_document_index("document-1")

    assert qdrant.deleted_document_id == "document-1"


def test_retrieval_filters_low_scores_and_answer_returns_canonical_sources(tmp_path: Path) -> None:
    service, _, ollama, qdrant = build_service(tmp_path)
    qdrant.search_points = [
        {
            "score": 0.88,
            "payload": {
                "chunk_id": "chunk-1",
                "document_id": "document-1",
                "filename": "safety_sop.pdf",
                "page_number": 1,
                "chunk_number": 1,
                "text": "Emergency exits must remain clear.",
            },
        },
        {
            "score": 0.2,
            "payload": {
                "chunk_id": "chunk-2",
                "document_id": "document-1",
                "filename": "safety_sop.pdf",
                "page_number": 1,
                "chunk_number": 2,
                "text": "Low score text.",
            },
        },
    ]

    answer = service.answer("What must remain clear?")

    assert answer.grounded is True
    assert answer.answer == "Grounded local answer."
    assert len(answer.sources) == 1
    assert answer.sources[0].filename == "safety_sop.pdf"
    assert "Markdown table" in ollama.chat_messages[0]["content"]
    assert "SOURCE 1" in ollama.chat_messages[-1]["content"]
    assert ollama.embedding_models == ["qwen3-embedding:0.6b"]
    assert ollama.chat_models == ["qwen3.5:9b"]


def test_retrieval_hides_duplicate_page_text_from_repeated_uploads(tmp_path: Path) -> None:
    service, _, _, qdrant = build_service(tmp_path)
    qdrant.search_points = [
        {
            "score": 0.91,
            "payload": {
                "chunk_id": "chunk-original",
                "document_id": "document-1",
                "filename": "safety_sop.pdf",
                "page_number": 1,
                "chunk_number": 1,
                "text": "Emergency exits must remain clear.",
            },
        },
        {
            "score": 0.9,
            "payload": {
                "chunk_id": "chunk-reupload",
                "document_id": "document-2",
                "filename": "safety_sop.pdf",
                "page_number": 1,
                "chunk_number": 1,
                "text": "Emergency exits   must remain clear.",
            },
        },
    ]

    sources = service.retrieve("What must remain clear?", top_k=5)

    assert len(sources) == 1
    assert sources[0].document_id == "document-1"


def test_ocr_required_document_is_not_indexed_as_complete(tmp_path: Path) -> None:
    service, _, _, _ = build_service(tmp_path, ocr_required=True)

    with pytest.raises(DocumentNotReadyForRagError, match="requiring OCR"):
        service.index_document("document-1")


def test_embedding_disabled_error_is_explicit(tmp_path: Path) -> None:
    service, _, _, _ = build_service(tmp_path)

    class EmbeddingDisabledOllama:
        def embed(self, **_: object) -> list[list[float]]:
            raise OllamaError("Ollama returned HTTP 501 for /api/embed. This server does not support embeddings.")

    service.ollama = EmbeddingDisabledOllama()  # type: ignore[assignment]

    with pytest.raises(EmbeddingUnavailableError, match="does not support embeddings"):
        service.index_document("document-1")
