"""SQLite persistence for local document metadata and extracted page text."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.documents.models import (
    ChunkRecord,
    DocumentDetailRecord,
    DocumentSummaryRecord,
    ExtractedPdf,
    StoredDocumentPage,
)
from app.documents.storage import StoredUpload


class DocumentRepository:
    """Uses a new SQLite connection per operation to keep request handling simple."""

    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self.database_path = data_dir / "workbench.sqlite3"

    def initialize(self) -> None:
        with self._connection() as connection:
            connection.executescript(
                """
                PRAGMA foreign_keys = ON;
                CREATE TABLE IF NOT EXISTS documents (
                    document_id TEXT PRIMARY KEY,
                    original_filename TEXT NOT NULL,
                    stored_filename TEXT NOT NULL UNIQUE,
                    sha256 TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    page_count INTEGER NOT NULL,
                    text_char_count INTEGER NOT NULL,
                    ingestion_status TEXT NOT NULL,
                    ocr_required INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS document_pages (
                    document_id TEXT NOT NULL,
                    page_number INTEGER NOT NULL,
                    extracted_text TEXT NOT NULL,
                    text_char_count INTEGER NOT NULL,
                    ocr_required INTEGER NOT NULL,
                    PRIMARY KEY (document_id, page_number),
                    FOREIGN KEY (document_id) REFERENCES documents(document_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS document_chunks (
                    chunk_id TEXT PRIMARY KEY,
                    document_id TEXT NOT NULL,
                    page_number INTEGER NOT NULL,
                    chunk_number INTEGER NOT NULL,
                    chunk_text TEXT NOT NULL,
                    start_offset INTEGER NOT NULL,
                    end_offset INTEGER NOT NULL,
                    embedding_model TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(document_id, page_number, chunk_number),
                    FOREIGN KEY (document_id) REFERENCES documents(document_id) ON DELETE CASCADE
                );
                """
            )

    def add(self, upload: StoredUpload, extracted: ExtractedPdf) -> DocumentDetailRecord:
        created_at = datetime.now(timezone.utc)
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO documents (
                    document_id, original_filename, stored_filename, sha256, size_bytes,
                    page_count, text_char_count, ingestion_status, ocr_required, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    upload.document_id,
                    upload.original_filename,
                    upload.path.name,
                    upload.sha256,
                    upload.size_bytes,
                    extracted.page_count,
                    extracted.text_char_count,
                    extracted.ingestion_status,
                    int(bool(extracted.ocr_required_pages)),
                    created_at.isoformat(),
                ),
            )
            connection.executemany(
                """
                INSERT INTO document_pages (
                    document_id, page_number, extracted_text, text_char_count, ocr_required
                ) VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (
                        upload.document_id,
                        page.page_number,
                        page.text,
                        len(page.text),
                        int(page.page_number in extracted.ocr_required_pages),
                    )
                    for page in extracted.pages
                ],
            )
        return DocumentDetailRecord(
            document_id=upload.document_id,
            original_filename=upload.original_filename,
            sha256=upload.sha256,
            size_bytes=upload.size_bytes,
            page_count=extracted.page_count,
            text_char_count=extracted.text_char_count,
            ingestion_status=extracted.ingestion_status,
            ocr_required=bool(extracted.ocr_required_pages),
            ocr_required_pages=extracted.ocr_required_pages,
            created_at=created_at,
        )

    def list(self) -> list[DocumentSummaryRecord]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT document_id, original_filename, page_count, text_char_count,
                       ingestion_status, ocr_required, created_at
                FROM documents ORDER BY created_at DESC
                """
            ).fetchall()
        return [self._summary_from_row(row) for row in rows]

    def find_by_hash(self, digest: str) -> DocumentDetailRecord | None:
        with self._connection() as connection:
            row = connection.execute("SELECT document_id FROM documents WHERE sha256 = ? LIMIT 1", (digest,)).fetchone()
        return self.get(row["document_id"]) if row else None

    def get(self, document_id: str) -> DocumentDetailRecord | None:
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT document_id, original_filename, sha256, size_bytes, page_count,
                       text_char_count, ingestion_status, ocr_required, created_at
                FROM documents WHERE document_id = ?
                """,
                (document_id,),
            ).fetchone()
            if row is None:
                return None
            ocr_rows = connection.execute(
                """
                SELECT page_number FROM document_pages
                WHERE document_id = ? AND ocr_required = 1 ORDER BY page_number
                """,
                (document_id,),
            ).fetchall()
        return DocumentDetailRecord(
            **self._summary_from_row(row).__dict__,
            sha256=row["sha256"],
            size_bytes=row["size_bytes"],
            ocr_required_pages=[ocr_row["page_number"] for ocr_row in ocr_rows],
        )

    def get_pages(self, document_id: str) -> list[StoredDocumentPage]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT pages.document_id, documents.original_filename, pages.page_number,
                       pages.extracted_text
                FROM document_pages AS pages
                INNER JOIN documents ON documents.document_id = pages.document_id
                WHERE pages.document_id = ?
                ORDER BY pages.page_number
                """,
                (document_id,),
            ).fetchall()
        return [
            StoredDocumentPage(
                document_id=row["document_id"],
                original_filename=row["original_filename"],
                page_number=row["page_number"],
                text=row["extracted_text"],
            )
            for row in rows
        ]

    def get_stored_filename(self, document_id: str) -> str | None:
        """Return the generated local filename, never a user-provided path."""
        with self._connection() as connection:
            row = connection.execute(
                "SELECT stored_filename FROM documents WHERE document_id = ?",
                (document_id,),
            ).fetchone()
        return str(row["stored_filename"]) if row is not None else None

    def delete(self, document_id: str) -> str | None:
        """Delete one document and its dependent pages/chunks; return its owned filename."""
        with self._connection() as connection:
            row = connection.execute(
                "SELECT stored_filename FROM documents WHERE document_id = ?",
                (document_id,),
            ).fetchone()
            if row is None:
                return None
            connection.execute("DELETE FROM documents WHERE document_id = ?", (document_id,))
        return str(row["stored_filename"])

    def apply_ocr_text(self, document_id: str, page_text: dict[int, str]) -> DocumentDetailRecord | None:
        """Persist successful OCR only for still-pending pages and refresh document state."""
        safe_updates = {
            page_number: text.strip()
            for page_number, text in page_text.items()
            if isinstance(page_number, int) and page_number > 0 and text.strip()
        }
        if not safe_updates:
            return self.get(document_id)

        with self._connection() as connection:
            exists = connection.execute(
                "SELECT 1 FROM documents WHERE document_id = ?", (document_id,)
            ).fetchone()
            if exists is None:
                return None

            for page_number, text in safe_updates.items():
                connection.execute(
                    """
                    UPDATE document_pages
                    SET extracted_text = ?, text_char_count = ?, ocr_required = 0
                    WHERE document_id = ? AND page_number = ? AND ocr_required = 1
                    """,
                    (text, len(text), document_id, page_number),
                )

            totals = connection.execute(
                """
                SELECT COALESCE(SUM(text_char_count), 0) AS text_char_count,
                       SUM(CASE WHEN ocr_required = 1 THEN 1 ELSE 0 END) AS pending_ocr
                FROM document_pages WHERE document_id = ?
                """,
                (document_id,),
            ).fetchone()
            pending_ocr = int(totals["pending_ocr"] or 0)
            connection.execute(
                """
                UPDATE documents
                SET text_char_count = ?, ocr_required = ?, ingestion_status = ?
                WHERE document_id = ?
                """,
                (
                    int(totals["text_char_count"]),
                    int(pending_ocr > 0),
                    "ocr_required" if pending_ocr else "ready_for_rag",
                    document_id,
                ),
            )
        return self.get(document_id)

    def replace_chunks(self, document_id: str, chunks: list[ChunkRecord]) -> None:
        created_at = datetime.now(timezone.utc).isoformat()
        with self._connection() as connection:
            connection.execute("DELETE FROM document_chunks WHERE document_id = ?", (document_id,))
            connection.executemany(
                """
                INSERT INTO document_chunks (
                    chunk_id, document_id, page_number, chunk_number, chunk_text,
                    start_offset, end_offset, embedding_model, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        chunk.chunk_id,
                        chunk.document_id,
                        chunk.page_number,
                        chunk.chunk_number,
                        chunk.text,
                        chunk.start_offset,
                        chunk.end_offset,
                        chunk.embedding_model,
                        created_at,
                    )
                    for chunk in chunks
                ],
            )

    def count_chunks(self, document_id: str | None = None) -> int:
        with self._connection() as connection:
            if document_id is None:
                row = connection.execute("SELECT COUNT(*) AS count FROM document_chunks").fetchone()
            else:
                row = connection.execute(
                    "SELECT COUNT(*) AS count FROM document_chunks WHERE document_id = ?",
                    (document_id,),
                ).fetchone()
        return int(row["count"])

    def _connection(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @staticmethod
    def _summary_from_row(row: sqlite3.Row) -> DocumentSummaryRecord:
        return DocumentSummaryRecord(
            document_id=row["document_id"],
            original_filename=row["original_filename"],
            page_count=row["page_count"],
            text_char_count=row["text_char_count"],
            ingestion_status=row["ingestion_status"],
            ocr_required=bool(row["ocr_required"]),
            created_at=datetime.fromisoformat(row["created_at"]),
        )
