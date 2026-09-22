"""Real local RAG indexing, retrieval, and grounded-answer orchestration."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from uuid import uuid4

from app.core.config import Settings
from app.documents.models import ChunkRecord
from app.documents.repository import DocumentRepository
from app.inference.ollama import LocalOllamaClient, OllamaError
from app.model_router.service import LocalModelRouter, ModelTask
from app.rag.chunker import TextChunk, TextChunker
from app.rag.qdrant import (
    LocalQdrantClient,
    QdrantError,
    QdrantNotFoundError,
    QdrantUnavailableError,
)


class RagError(RuntimeError):
    """Base error for user-correctable local RAG failures."""


class EmbeddingUnavailableError(RagError):
    """Raised when local Ollama was not started with embedding support."""


class DocumentNotReadyForRagError(RagError):
    """Raised when document extraction/OCR state cannot support complete retrieval."""


class KnowledgeBaseNotReadyError(RagError):
    """Raised when Qdrant has no usable indexed collection yet."""


@dataclass(frozen=True)
class IndexResult:
    document_id: str
    original_filename: str
    chunk_count: int
    embedding_dimension: int
    embedding_model: str


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    document_id: str
    filename: str
    page_number: int
    chunk_number: int
    text: str
    score: float

    @property
    def excerpt(self) -> str:
        compact = re.sub(r"\s+", " ", self.text).strip()
        return compact[:400] + ("..." if len(compact) > 400 else "")


@dataclass(frozen=True)
class GroundedAnswer:
    answer: str
    sources: list[RetrievedChunk]
    grounded: bool
    model: str | None


class LocalRagService:
    """Coordinates local-only RAG; no cloud fallback exists in this service."""

    def __init__(
        self,
        settings: Settings,
        repository: DocumentRepository,
        ollama: LocalOllamaClient,
        qdrant: LocalQdrantClient,
        chunker: TextChunker | None = None,
        model_router: LocalModelRouter | None = None,
    ) -> None:
        self.settings = settings
        self.repository = repository
        self.ollama = ollama
        self.qdrant = qdrant
        self.chunker = chunker or TextChunker()
        self.model_router = model_router or LocalModelRouter(settings)

    def index_document(self, document_id: str) -> IndexResult:
        document = self.repository.get(document_id)
        if document is None:
            raise DocumentNotReadyForRagError("The requested document does not exist.")
        if document.ocr_required:
            raise DocumentNotReadyForRagError(
                "This document has pages requiring OCR and cannot be indexed completely yet."
            )
        chunks = self.chunker.chunk_pages(self.repository.get_pages(document_id))
        if not chunks:
            raise DocumentNotReadyForRagError("No extractable text is available to index.")

        vectors = self._embed([chunk.text for chunk in chunks])
        self._assert_vectors(vectors)
        self._qdrant_call(
            self.qdrant.ensure_collection,
            self.settings.qdrant_collection,
            len(vectors[0]),
        )

        records = [self._chunk_record(chunk) for chunk in chunks]
        points = [
            {
                "id": record.chunk_id,
                "vector": vector,
                "payload": {
                    "chunk_id": record.chunk_id,
                    "document_id": record.document_id,
                    "filename": record.original_filename,
                    "page_number": record.page_number,
                    "chunk_number": record.chunk_number,
                    "text": record.text,
                },
            }
            for record, vector in zip(records, vectors, strict=True)
        ]
        self._qdrant_call(
            self.qdrant.delete_document_points,
            self.settings.qdrant_collection,
            document_id,
        )
        self._qdrant_call(self.qdrant.upsert_points, self.settings.qdrant_collection, points)
        self.repository.replace_chunks(document_id, records)
        embedding_route = self.model_router.resolve(ModelTask.EMBEDDING)
        return IndexResult(
            document_id=document_id,
            original_filename=document.original_filename,
            chunk_count=len(records),
            embedding_dimension=len(vectors[0]),
            embedding_model=embedding_route.model,
        )

    def delete_document_index(self, document_id: str) -> None:
        """Remove every vector for one document without embedding or inference work."""
        try:
            self.qdrant.delete_document_points(self.settings.qdrant_collection, document_id)
        except QdrantNotFoundError:
            # No collection means this document was never indexed, so nothing remains searchable.
            return
        except (QdrantUnavailableError, QdrantError) as error:
            raise KnowledgeBaseNotReadyError(
                "The local RAG index is unavailable, so this document was not deleted. "
                "Start Qdrant and try again."
            ) from error

    def retrieve(self, question: str, top_k: int = 5, document_id: str | None = None) -> list[RetrievedChunk]:
        vector = self._embed([question])[0]
        self._assert_vectors([vector])
        try:
            points = self.qdrant.search(self.settings.qdrant_collection, vector, top_k, **({"document_id": document_id} if document_id else {}))
        except QdrantNotFoundError as error:
            raise KnowledgeBaseNotReadyError("No local documents have been indexed yet.") from error
        except QdrantError as error:
            raise KnowledgeBaseNotReadyError(str(error)) from error

        retrieved: list[RetrievedChunk] = []
        seen_content: set[tuple[str, int, str]] = set()
        for point in points:
            source = self._source_from_point(point)
            if source is None or source.score < self.settings.rag_min_score or (document_id and source.document_id != document_id):
                continue
            content_key = (
                source.filename,
                source.page_number,
                re.sub(r"\s+", " ", source.text).strip(),
            )
            if content_key not in seen_content:
                retrieved.append(source)
                seen_content.add(content_key)
        return retrieved

    def answer(self, question: str, top_k: int = 5, document_id: str | None = None) -> GroundedAnswer:
        sources = self.retrieve(question, top_k, **({"document_id": document_id} if document_id else {}))
        return self.answer_from_sources(question, sources)

    def answer_from_sources(
        self,
        question: str,
        sources: list[RetrievedChunk],
    ) -> GroundedAnswer:
        """Synthesize from a caller-provided retrieval result without searching again."""
        if not sources:
            return GroundedAnswer(
                answer=(
                    "No sufficiently relevant information was retrieved from the local knowledge base."
                ),
                sources=[],
                grounded=False,
                model=None,
            )

        context = "\n\n".join(
            f"SOURCE {index}: {source.filename}, page {source.page_number}\n{source.text}"
            for index, source in enumerate(sources, start=1)
        )
        messages = [
            {
                "role": "system",
                "content": (
                    "Answer only from the provided local source text. If the evidence is "
                    "insufficient, say so. Do not claim to have read any other document, "
                    "do not invent facts, and do not invent citations. Use concise GitHub-flavored "
                    "Markdown. Be direct and normally stay below 350 tokens. When the question asks for multiple people, records, items, or a "
                    "comparison, present the supported facts in one Markdown table. Include a "
                    "Source column using only the supplied SOURCE number and page number. Do not "
                    "use a table when the evidence does not support those fields."
                ),
            },
            {
                "role": "user",
                "content": f"Question: {question}\n\nLocal source text:\n{context}",
            },
        ]
        try:
            answer_route = self.model_router.resolve(ModelTask.RAG_ANSWER)
            response = self.ollama.chat(
                model=answer_route.model,
                messages=messages,
                keep_alive=answer_route.keep_alive,
            )
        except OllamaError as error:
            raise RagError("The configured local answer model is unavailable.") from error
        message = response["message"]
        answer = message["content"].strip()
        if not answer:
            raise RagError("The local answer model returned an empty response.")
        return GroundedAnswer(
            answer=answer,
            sources=sources,
            grounded=True,
            model=response.get("model", answer_route.model),
        )

    def _embed(self, inputs: list[str]) -> list[list[float]]:
        try:
            embedding_route = self.model_router.resolve(ModelTask.EMBEDDING)
            return self.ollama.embed(
                model=embedding_route.model,
                inputs=inputs,
                keep_alive=embedding_route.keep_alive,
            )
        except OllamaError as error:
            detail = str(error).lower()
            if (
                "does not support embeddings" in detail
                or "http 501" in detail
                or "not found" in detail
            ):
                raise EmbeddingUnavailableError(
                    "The configured local embedding model is unavailable or does not support "
                    "embeddings. Install an approved local embedding model and set "
                    "OLLAMA_EMBEDDING_MODEL; cloud fallback is disabled."
                ) from error
            raise RagError("The configured local embedding model is unavailable.") from error

    @staticmethod
    def _assert_vectors(vectors: list[list[float]]) -> None:
        if not vectors or not vectors[0] or any(not math.isfinite(value) for vector in vectors for value in vector):
            raise RagError("The local embedding model returned an invalid vector.")

    def _chunk_record(self, chunk: TextChunk) -> ChunkRecord:
        return ChunkRecord(
            chunk_id=str(uuid4()),
            document_id=chunk.document_id,
            original_filename=chunk.original_filename,
            page_number=chunk.page_number,
            chunk_number=chunk.chunk_number,
            text=chunk.text,
            start_offset=chunk.start_offset,
            end_offset=chunk.end_offset,
            embedding_model=self.model_router.resolve(ModelTask.EMBEDDING).model,
        )

    def _source_from_point(self, point: object) -> RetrievedChunk | None:
        if not isinstance(point, dict):
            return None
        payload = point.get("payload")
        score = point.get("score")
        if not isinstance(payload, dict) or not isinstance(score, (int, float)):
            return None
        required = ("chunk_id", "document_id", "filename", "page_number", "chunk_number", "text")
        if any(key not in payload for key in required):
            return None
        if not all(isinstance(payload[key], str) for key in ("chunk_id", "document_id", "filename", "text")):
            return None
        if not all(isinstance(payload[key], int) for key in ("page_number", "chunk_number")):
            return None
        return RetrievedChunk(
            chunk_id=payload["chunk_id"],
            document_id=payload["document_id"],
            filename=payload["filename"],
            page_number=payload["page_number"],
            chunk_number=payload["chunk_number"],
            text=payload["text"],
            score=float(score),
        )

    @staticmethod
    def _qdrant_call(function, *args):  # type: ignore[no-untyped-def]
        try:
            return function(*args)
        except QdrantUnavailableError as error:
            raise KnowledgeBaseNotReadyError(str(error)) from error
        except QdrantError as error:
            raise RagError(str(error)) from error
