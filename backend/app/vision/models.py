"""Explicit API and tool contracts for local document-page processing."""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator


class VisionPageRequest(BaseModel):
    """A bounded prompt for one already-stored PDF page."""

    page_number: int = Field(ge=1, le=10_000)
    question: str = Field(min_length=1, max_length=2_000)

    @field_validator("question")
    @classmethod
    def question_is_not_blank(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("A vision question is required.")
        return normalized


class VisionPageResponse(BaseModel):
    """The explicit, local-model result for one document page."""

    document_id: str
    original_filename: str
    page_number: int
    answer: str
    model: str
    inference_location: str = "local_ollama"
    total_duration_ms: float


class DocumentVisionToolRequest(VisionPageRequest):
    """Tool input includes a local document identifier as well as the page request."""

    document_id: str = Field(min_length=1, max_length=100)

    @field_validator("document_id")
    @classmethod
    def document_id_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A document identifier is required.")
        return value


class OcrDocumentResponse(BaseModel):
    """OCR state without returning potentially confidential extracted text."""

    document_id: str
    original_filename: str
    engine: str = "local_ollama_vision"
    processed_pages: list[int]
    remaining_ocr_pages: list[int]
    ingestion_status: str
    text_char_count: int
