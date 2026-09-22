"""Local document ingestion endpoints."""

from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from pydantic import BaseModel

from app.api.dependencies import (
    get_audit_service,
    get_document_service,
    get_document_vision_service,
    get_ocr_service,
    get_rag_service,
)
from app.audit.service import LocalAuditService
from app.documents.pdf_extractor import PdfExtractionError
from app.documents.service import DocumentIngestionService
from app.rag.service import KnowledgeBaseNotReadyError, LocalRagService
from app.documents.storage import (
    DocumentUploadError,
    UnsupportedDocumentError,
    UploadTooLargeError,
)
from app.vision.models import OcrDocumentResponse, VisionPageRequest, VisionPageResponse
from app.vision.service import (
    DocumentNotFoundError,
    DocumentPageValidationError,
    DocumentVisionError,
    LocalDocumentVisionService,
    LocalOcrService,
    OcrNoTextDetectedError,
    OcrNotRequiredError,
)

router = APIRouter(tags=["documents"])


class DocumentSummaryResponse(BaseModel):
    """Metadata that can be listed without exposing confidential extracted text."""

    document_id: str
    original_filename: str
    file_type: str
    page_count: int
    text_char_count: int
    ingestion_status: str
    ocr_required: bool
    supports_ocr: bool
    supports_visual_analysis: bool
    created_at: datetime
    indexed: bool = False


class DocumentDetailResponse(DocumentSummaryResponse):
    """Page-level OCR status and file integrity metadata for one document."""

    sha256: str
    size_bytes: int
    ocr_required_pages: list[int]


def document_capabilities(original_filename: str) -> dict[str, object]:
    suffix = original_filename.rsplit(".", maxsplit=1)[-1].lower() if "." in original_filename else ""
    file_type = suffix.upper() if suffix != "JPG" else "JPEG"
    supports_visual_analysis = suffix in {"pdf", "png", "jpg", "jpeg"}
    return {
        "file_type": file_type,
        "supports_ocr": supports_visual_analysis,
        "supports_visual_analysis": supports_visual_analysis,
    }


def summary_response(record: object) -> DocumentSummaryResponse:
    return DocumentSummaryResponse(  # type: ignore[attr-defined]
        **record.__dict__,
        **document_capabilities(record.original_filename),
    )


def detail_response(record: object) -> DocumentDetailResponse:
    return DocumentDetailResponse(  # type: ignore[attr-defined]
        **record.__dict__,
        **document_capabilities(record.original_filename),
    )


@router.post(
    "/documents",
    response_model=DocumentDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
async def ingest_document(
    file: UploadFile = File(description="A local PDF, Office file, CSV dataset, or image to ingest"),
    service: DocumentIngestionService = Depends(get_document_service),
    audit_service: LocalAuditService = Depends(get_audit_service),
) -> DocumentDetailResponse:
    """Validate, store, extract, and persist a supported local file without external API calls."""
    try:
        record = await service.ingest_document(file)
    except UploadTooLargeError as error:
        audit_service.record(
            category="document_processing",
            component="pdf_ingestion",
            operation="ingest_document",
            status="blocked",
        )
        raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=str(error)) from error
    except (UnsupportedDocumentError, DocumentUploadError, PdfExtractionError) as error:
        audit_service.record(
            category="document_processing",
            component="pdf_ingestion",
            operation="ingest_document",
            status="failed",
        )
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)) from error
    audit_service.record(
        category="document_processing",
        component="pdf_ingestion",
        operation="ingest_document",
        status="completed",
        details={"page_count": record.page_count, "ocr_required": record.ocr_required},
    )
    return detail_response(record)


@router.get("/documents", response_model=list[DocumentSummaryResponse])
def list_documents(
    service: DocumentIngestionService = Depends(get_document_service),
) -> list[DocumentSummaryResponse]:
    """List local ingestion metadata in reverse chronological order."""
    return [summary_response(record).model_copy(update={"indexed": service.repository.count_chunks(record.document_id) > 0}) for record in service.list_documents()]


@router.get("/documents/{document_id}", response_model=DocumentDetailResponse)
def get_document(
    document_id: str,
    service: DocumentIngestionService = Depends(get_document_service),
) -> DocumentDetailResponse:
    """Return local metadata and OCR state for a previously ingested document."""
    record = service.get_document(document_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    return detail_response(record)


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    document_id: str,
    service: DocumentIngestionService = Depends(get_document_service),
    rag_service: LocalRagService = Depends(get_rag_service),
    audit_service: LocalAuditService = Depends(get_audit_service),
) -> Response:
    """Permanently remove one local file, its metadata, and its RAG vectors."""
    record = service.get_document(document_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    try:
        rag_service.delete_document_index(document_id)
    except KnowledgeBaseNotReadyError as error:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error

    service.delete_document(document_id)
    audit_service.record(
        category="document_processing",
        component="pdf_ingestion",
        operation="delete_document",
        status="completed",
        details={"page_count": record.page_count},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/documents/{document_id}/ocr", response_model=OcrDocumentResponse)
def run_document_ocr(
    document_id: str,
    service: LocalOcrService = Depends(get_ocr_service),
    audit_service: LocalAuditService = Depends(get_audit_service),
) -> OcrDocumentResponse:
    """OCR only the textless pages of a stored local PDF through macOS Vision."""
    try:
        response = service.ocr_document(document_id)
    except DocumentNotFoundError as error:
        audit_service.record(category="document_processing", component="local_ocr", operation="ocr_pdf", status="failed")
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except OcrNotRequiredError as error:
        audit_service.record(category="document_processing", component="local_ocr", operation="ocr_pdf", status="blocked")
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except OcrNoTextDetectedError as error:
        audit_service.record(category="document_processing", component="local_ocr", operation="ocr_pdf", status="failed")
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)) from error
    except DocumentVisionError as error:
        audit_service.record(category="document_processing", component="local_ocr", operation="ocr_pdf", status="failed")
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error
    audit_service.record(
        category="document_processing",
        component="local_ocr",
        operation="ocr_pdf",
        status="completed",
        inference_location="local_ollama",
        model=service.model_route.model,
        details={"processed_page_count": len(response.processed_pages)},
    )
    return response


@router.post("/documents/{document_id}/vision", response_model=VisionPageResponse)
def analyze_document_page(
    document_id: str,
    request: VisionPageRequest,
    service: LocalDocumentVisionService = Depends(get_document_vision_service),
    audit_service: LocalAuditService = Depends(get_audit_service),
) -> VisionPageResponse:
    """Render one local PDF page transiently and analyze it with a local vision model."""
    try:
        response = service.analyze_page(document_id, request.page_number, request.question)
    except DocumentNotFoundError as error:
        audit_service.record(category="document_processing", component="document_vision", operation="analyze_pdf_page", status="failed")
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except DocumentPageValidationError as error:
        audit_service.record(category="document_processing", component="document_vision", operation="analyze_pdf_page", status="blocked")
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)) from error
    except DocumentVisionError as error:
        audit_service.record(category="document_processing", component="document_vision", operation="analyze_pdf_page", status="failed")
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error
    audit_service.record(
        category="model_inference",
        component="document_vision",
        operation="analyze_pdf_page",
        status="completed",
        inference_location=response.inference_location,
        model=response.model,
        duration_ms=response.total_duration_ms,
        details={"page_number": response.page_number},
    )
    return response
