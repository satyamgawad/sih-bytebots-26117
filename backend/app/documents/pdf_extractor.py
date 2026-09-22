"""Local text extraction for PDFs, modern Office files, CSV data, and images."""

import csv
from pathlib import Path

from docx import Document as DocxDocument
from openpyxl import load_workbook
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from pptx import Presentation

from app.documents.models import ExtractedPage, ExtractedPdf


class PdfExtractionError(ValueError):
    """Raised when a PDF cannot be safely read for ingestion."""


class EncryptedPdfError(PdfExtractionError):
    """Raised when a password-protected PDF needs a future unlock workflow."""


class PdfTextExtractor:
    """Extract local text while preserving page, sheet, or slide provenance."""

    def extract(self, path: Path) -> ExtractedPdf:
        suffix = path.suffix.lower()
        if suffix == ".pdf":
            return self._extract_pdf(path)
        if suffix == ".docx":
            return self._extract_docx(path)
        if suffix == ".xlsx":
            return self._extract_xlsx(path)
        if suffix == ".csv":
            return self._extract_csv(path)
        if suffix == ".pptx":
            return self._extract_pptx(path)
        if suffix in {".png", ".jpg", ".jpeg"}:
            # The image itself stays local. Its one page is transcribed only when the user clicks Run local OCR.
            return ExtractedPdf(
                page_count=1,
                pages=[ExtractedPage(page_number=1, text="")],
                ocr_required_page_numbers=[1],
            )
        raise PdfExtractionError("This file type is not supported for local text extraction.")

    def _extract_pdf(self, path: Path) -> ExtractedPdf:
        try:
            reader = PdfReader(str(path), strict=False)
            if reader.is_encrypted:
                raise EncryptedPdfError(
                    "Password-protected PDFs are not supported by the current ingestion phase."
                )
            if not reader.pages:
                raise PdfExtractionError("The PDF contains no pages.")

            pages: list[ExtractedPage] = []
            for page_number, page in enumerate(reader.pages, start=1):
                try:
                    text = page.extract_text() or ""
                except Exception as error:  # pypdf parser errors vary by document producer.
                    raise PdfExtractionError(
                        f"Text extraction failed on page {page_number}."
                    ) from error
                pages.append(ExtractedPage(page_number=page_number, text=text.strip()))
            return ExtractedPdf(page_count=len(pages), pages=pages)
        except EncryptedPdfError:
            raise
        except PdfReadError as error:
            raise PdfExtractionError("The uploaded file is not a readable PDF.") from error
        except OSError as error:
            raise PdfExtractionError("The uploaded PDF could not be opened locally.") from error

    def _extract_docx(self, path: Path) -> ExtractedPdf:
        try:
            document = DocxDocument(str(path))
            lines = [paragraph.text.strip() for paragraph in document.paragraphs if paragraph.text.strip()]
            for table in document.tables:
                for row in table.rows:
                    values = [cell.text.strip().replace("\n", " ") for cell in row.cells]
                    if any(values):
                        lines.append(" | ".join(values))
            return ExtractedPdf(
                page_count=1,
                pages=[ExtractedPage(page_number=1, text="\n".join(lines))],
                ocr_required_page_numbers=[],
            )
        except Exception as error:
            raise PdfExtractionError("The uploaded DOCX file could not be opened locally.") from error

    def _extract_xlsx(self, path: Path) -> ExtractedPdf:
        try:
            workbook = load_workbook(path, read_only=True, data_only=False)
            pages: list[ExtractedPage] = []
            for page_number, worksheet in enumerate(workbook.worksheets, start=1):
                lines = [f"Sheet: {worksheet.title}"]
                for row in worksheet.iter_rows(values_only=True):
                    values = [str(value).strip() for value in row if value is not None and str(value).strip()]
                    if values:
                        lines.append(" | ".join(values))
                pages.append(ExtractedPage(page_number=page_number, text="\n".join(lines)))
            workbook.close()
            if not pages:
                raise PdfExtractionError("The XLSX file contains no worksheets.")
            return ExtractedPdf(page_count=len(pages), pages=pages, ocr_required_page_numbers=[])
        except PdfExtractionError:
            raise
        except Exception as error:
            raise PdfExtractionError("The uploaded XLSX file could not be opened locally.") from error

    def _extract_csv(self, path: Path) -> ExtractedPdf:
        try:
            with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as source:
                reader = csv.reader(source)
                lines = [" | ".join(value.strip() for value in row) for row in reader if any(value.strip() for value in row)]
            if not lines:
                raise PdfExtractionError("The CSV file contains no rows.")
            return ExtractedPdf(
                page_count=1,
                pages=[ExtractedPage(page_number=1, text="\n".join(lines))],
                ocr_required_page_numbers=[],
            )
        except PdfExtractionError:
            raise
        except (OSError, csv.Error) as error:
            raise PdfExtractionError("The uploaded CSV file could not be opened locally.") from error

    def _extract_pptx(self, path: Path) -> ExtractedPdf:
        try:
            presentation = Presentation(str(path))
            pages: list[ExtractedPage] = []
            for page_number, slide in enumerate(presentation.slides, start=1):
                lines: list[str] = []
                for shape in slide.shapes:
                    if getattr(shape, "has_text_frame", False) and shape.text.strip():
                        lines.append(shape.text.strip())
                    if getattr(shape, "has_table", False):
                        for row in shape.table.rows:
                            values = [cell.text.strip().replace("\n", " ") for cell in row.cells]
                            if any(values):
                                lines.append(" | ".join(values))
                pages.append(ExtractedPage(page_number=page_number, text="\n".join(lines)))
            if not pages:
                raise PdfExtractionError("The PPTX file contains no slides.")
            return ExtractedPdf(page_count=len(pages), pages=pages, ocr_required_page_numbers=[])
        except PdfExtractionError:
            raise
        except Exception as error:
            raise PdfExtractionError("The uploaded PPTX file could not be opened locally.") from error
