"""Deterministic, page-preserving text chunking for local RAG."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.documents.models import StoredDocumentPage


@dataclass(frozen=True)
class TextChunk:
    """A chunk retains document and page provenance for later source citations."""

    document_id: str
    original_filename: str
    page_number: int
    chunk_number: int
    text: str
    start_offset: int
    end_offset: int


class TextChunker:
    """Split extracted page text with overlap, without combining different pages."""

    def __init__(self, max_chars: int = 1_200, overlap_chars: int = 200) -> None:
        if max_chars <= 0 or not 0 <= overlap_chars < max_chars:
            raise ValueError("Chunk size must be positive and overlap smaller than chunk size.")
        self.max_chars = max_chars
        self.overlap_chars = overlap_chars

    def chunk_pages(self, pages: list[StoredDocumentPage]) -> list[TextChunk]:
        chunks: list[TextChunk] = []
        for page in pages:
            normalized = re.sub(r"\s+", " ", page.text).strip()
            if not normalized:
                continue
            start_offset = 0
            chunk_number = 1
            while start_offset < len(normalized):
                proposed_end = min(start_offset + self.max_chars, len(normalized))
                end_offset = proposed_end
                if proposed_end < len(normalized):
                    breakpoint = normalized.rfind(" ", start_offset + self.max_chars // 2, proposed_end)
                    if breakpoint > start_offset:
                        end_offset = breakpoint
                text = normalized[start_offset:end_offset].strip()
                if text:
                    chunks.append(
                        TextChunk(
                            document_id=page.document_id,
                            original_filename=page.original_filename,
                            page_number=page.page_number,
                            chunk_number=chunk_number,
                            text=text,
                            start_offset=start_offset,
                            end_offset=end_offset,
                        )
                    )
                    chunk_number += 1
                if end_offset >= len(normalized):
                    break
                start_offset = max(end_offset - self.overlap_chars, start_offset + 1)
        return chunks
