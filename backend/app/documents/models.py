"""Internal data structures for local document ingestion."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class ExtractedPage:
    """Text extracted from a single PDF page; empty text may require OCR later."""

    page_number: int
    text: str


@dataclass(frozen=True)
class ExtractedPdf:
    """The local, text-only result of parsing a supported document."""

    page_count: int
    pages: list[ExtractedPage]
    ocr_required_page_numbers: list[int] | None = None

    @property
    def text_char_count(self) -> int:
        return sum(len(page.text) for page in self.pages)

    @property
    def ocr_required_pages(self) -> list[int]:
        if self.ocr_required_page_numbers is not None:
            return self.ocr_required_page_numbers
        return [page.page_number for page in self.pages if not page.text.strip()]

    @property
    def ingestion_status(self) -> str:
        return "ocr_required" if self.ocr_required_pages else "ready_for_rag"


@dataclass(frozen=True)
class DocumentSummaryRecord:
    """Non-content metadata that is safe to show in the document inventory."""

    document_id: str
    original_filename: str
    page_count: int
    text_char_count: int
    ingestion_status: str
    ocr_required: bool
    created_at: datetime


@dataclass(frozen=True)
class DocumentDetailRecord(DocumentSummaryRecord):
    """Detailed metadata with page-level extraction state, but no page text."""

    sha256: str
    size_bytes: int
    ocr_required_pages: list[int]


@dataclass(frozen=True)
class StoredDocumentPage:
    """A locally stored page available to the chunking pipeline, never logged verbatim."""

    document_id: str
    original_filename: str
    page_number: int
    text: str


@dataclass(frozen=True)
class ChunkRecord:
    """One traceable text unit stored in SQLite and represented in the vector database."""

    chunk_id: str
    document_id: str
    original_filename: str
    page_number: int
    chunk_number: int
    text: str
    start_offset: int
    end_offset: int
    embedding_model: str
