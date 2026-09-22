"""Coordinates local file validation, extraction, filesystem storage, and SQLite."""

from __future__ import annotations

from pathlib import Path

from fastapi import UploadFile

from app.documents.models import DocumentDetailRecord, DocumentSummaryRecord
from app.documents.pdf_extractor import PdfTextExtractor
from app.documents.repository import DocumentRepository
from app.documents.storage import LocalDocumentStorage


class DocumentIngestionService:
    """Coordinates local document ingestion and controlled access to stored files."""

    def __init__(self, data_dir: Path, max_upload_size_mb: int) -> None:
        self.storage = LocalDocumentStorage(data_dir)
        self.repository = DocumentRepository(data_dir)
        self.extractor = PdfTextExtractor()
        self.max_upload_size_bytes = max_upload_size_mb * 1024 * 1024
        self.repository.initialize()

    async def ingest_document(self, upload: UploadFile) -> DocumentDetailRecord:
        stored_upload = await self.storage.save_document(upload, self.max_upload_size_bytes)
        try:
            existing = self.repository.find_by_hash(stored_upload.sha256)
            if existing:
                self.storage.remove(stored_upload)
                return existing
            extracted = self.extractor.extract(stored_upload.path)
            return self.repository.add(stored_upload, extracted)
        except Exception:
            self.storage.remove(stored_upload)
            raise

    def list_documents(self) -> list[DocumentSummaryRecord]:
        return self.repository.list()

    def get_document(self, document_id: str) -> DocumentDetailRecord | None:
        return self.repository.get(document_id)

    def get_stored_document_path(self, document_id: str) -> Path | None:
        """Resolve an uploaded file from repository metadata, not request path input."""
        stored_filename = self.repository.get_stored_filename(document_id)
        return self.storage.stored_document_path(stored_filename) if stored_filename else None

    def delete_document(self, document_id: str) -> bool:
        """Remove one locally stored PDF and all SQLite metadata derived from it."""
        stored_filename = self.repository.delete(document_id)
        if stored_filename is None:
            return False
        self.storage.remove_stored_document(stored_filename)
        return True
