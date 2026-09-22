"""Safe, local filesystem storage for uploaded source documents."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile


class DocumentUploadError(ValueError):
    """Base class for user-correctable document upload errors."""


class UnsupportedDocumentError(DocumentUploadError):
    """Raised when the upload format is not supported locally."""


class UploadTooLargeError(DocumentUploadError):
    """Raised when a file exceeds the configured local upload limit."""


@dataclass(frozen=True)
class StoredUpload:
    """The controlled local path and non-sensitive integrity metadata for one upload."""

    document_id: str
    original_filename: str
    path: Path
    size_bytes: int
    sha256: str


class LocalDocumentStorage:
    """Stores uploads under generated identifiers, never under user-controlled paths."""

    _CHUNK_SIZE = 1024 * 1024
    SUPPORTED_SUFFIXES = frozenset({".pdf", ".docx", ".xlsx", ".csv", ".pptx", ".png", ".jpg", ".jpeg"})
    VISUAL_SUFFIXES = frozenset({".pdf", ".png", ".jpg", ".jpeg"})
    OCR_SUFFIXES = VISUAL_SUFFIXES

    def __init__(self, data_dir: Path) -> None:
        self.upload_dir = data_dir / "uploads"
        self.upload_dir.mkdir(parents=True, exist_ok=True)

    async def save_document(self, upload: UploadFile, max_size_bytes: int) -> StoredUpload:
        original_filename = Path(upload.filename or "").name
        suffix = Path(original_filename).suffix.lower()
        if not original_filename or suffix not in self.SUPPORTED_SUFFIXES:
            raise UnsupportedDocumentError(
                "Supported files are PDF, DOCX, XLSX, CSV, PPTX, PNG, JPG, and JPEG. "
                "Convert older DOC, XLS, and PPT files to their modern Office formats first."
            )

        document_id = str(uuid4())
        temporary_path = self.upload_dir / f"{document_id}.part"
        final_path = self.upload_dir / f"{document_id}{suffix}"
        digest = hashlib.sha256()
        size_bytes = 0

        try:
            with temporary_path.open("xb") as destination:
                while chunk := await upload.read(self._CHUNK_SIZE):
                    size_bytes += len(chunk)
                    if size_bytes > max_size_bytes:
                        raise UploadTooLargeError(
                            f"The file exceeds the {max_size_bytes // (1024 * 1024)} MB upload limit."
                        )
                    digest.update(chunk)
                    destination.write(chunk)

            if size_bytes == 0:
                raise DocumentUploadError("The uploaded file is empty.")
            with temporary_path.open("rb") as source:
                signature = source.read(16)
            if suffix == ".pdf" and not signature.startswith(b"%PDF-"):
                raise UnsupportedDocumentError("The uploaded file does not have a PDF signature.")
            if suffix == ".png" and not signature.startswith(b"\x89PNG\r\n\x1a\n"):
                raise UnsupportedDocumentError("The uploaded file does not have a PNG signature.")
            if suffix in {".jpg", ".jpeg"} and not signature.startswith(b"\xff\xd8\xff"):
                raise UnsupportedDocumentError("The uploaded file does not have a JPEG signature.")

            temporary_path.replace(final_path)
            return StoredUpload(
                document_id=document_id,
                original_filename=original_filename,
                path=final_path,
                size_bytes=size_bytes,
                sha256=digest.hexdigest(),
            )
        except Exception:
            temporary_path.unlink(missing_ok=True)
            final_path.unlink(missing_ok=True)
            raise
        finally:
            await upload.close()

    def remove(self, stored_upload: StoredUpload) -> None:
        """Remove a failed upload that was never committed to metadata storage."""
        stored_upload.path.unlink(missing_ok=True)

    def remove_stored_document(self, stored_filename: str) -> None:
        """Remove one repository-owned file; never accept a caller-provided path."""
        path = self.stored_document_path(stored_filename)
        if path is not None:
            path.unlink(missing_ok=True)

    def stored_document_path(self, stored_filename: str) -> Path | None:
        """Resolve one repository-owned upload filename without accepting a path."""
        filename = Path(stored_filename)
        if filename.name != stored_filename or filename.suffix.lower() not in self.SUPPORTED_SUFFIXES:
            return None
        path = self.upload_dir / filename.name
        return path if path.is_file() else None
