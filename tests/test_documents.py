"""Phase 4 API tests using locally generated non-confidential PDFs."""

import asyncio
from io import BytesIO
from pathlib import Path
import sqlite3

import httpx
from docx import Document
from openpyxl import Workbook
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from pptx import Presentation

from app.api.dependencies import get_document_service, get_rag_service
from app.documents.service import DocumentIngestionService
from app.main import create_app


def build_pdf_with_text(text: str) -> bytes:
    """Create a minimal PDF with selectable Helvetica text for extraction testing."""
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_reference = writer._add_object(font)
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_reference})}
    )
    text_stream = DecodedStreamObject()
    safe_text = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    text_stream.set_data(f"BT /F1 18 Tf 72 720 Td ({safe_text}) Tj ET".encode("ascii"))
    page[NameObject("/Contents")] = writer._add_object(text_stream)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def build_blank_pdf(*, encrypted: bool = False) -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    if encrypted:
        writer.encrypt("local-test-password")
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def build_docx_with_text(text: str) -> bytes:
    document = Document()
    document.add_heading("Local report", level=1)
    document.add_paragraph(text)
    output = BytesIO()
    document.save(output)
    return output.getvalue()


def build_xlsx_with_text(text: str) -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Findings"
    worksheet.append(["Finding", "Status"])
    worksheet.append([text, "Open"])
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def build_pptx_with_text(text: str) -> bytes:
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "Local report"
    slide.placeholders[1].text = text
    output = BytesIO()
    presentation.save(output)
    return output.getvalue()


def build_png() -> bytes:
    """A valid signature is enough because image text is handled by the later OCR route."""
    return b"\x89PNG\r\n\x1a\n" + b"local-test-image"


async def post_file(app: object, filename: str, content: bytes) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(
            "/api/v1/documents",
            files={"file": (filename, content, "application/pdf")},
        )


async def get_json(app: object, path: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(path)


async def delete_document_request(app: object, document_id: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.delete(f"/api/v1/documents/{document_id}")


class FakeRagService:
    def __init__(self) -> None:
        self.deleted_document_ids: list[str] = []

    def delete_document_index(self, document_id: str) -> None:
        self.deleted_document_ids.append(document_id)


def app_with_document_service(tmp_path: Path, max_upload_size_mb: int = 25):
    app = create_app()
    service = DocumentIngestionService(tmp_path, max_upload_size_mb=max_upload_size_mb)
    rag_service = FakeRagService()
    app.dependency_overrides[get_document_service] = lambda: service
    app.dependency_overrides[get_rag_service] = lambda: rag_service
    app.state.fake_rag_service = rag_service
    return app


def test_ingests_text_pdf_and_lists_metadata_without_content(tmp_path: Path) -> None:
    app = app_with_document_service(tmp_path)
    response = asyncio.run(post_file(app, "inspection_report.pdf", build_pdf_with_text("Valve inspection passed")))

    assert response.status_code == 201
    body = response.json()
    assert body["original_filename"] == "inspection_report.pdf"
    assert body["page_count"] == 1
    assert body["text_char_count"] >= len("Valve inspection passed")
    assert body["ingestion_status"] == "ready_for_rag"
    assert body["ocr_required"] is False
    assert "extracted_text" not in body
    assert (tmp_path / "uploads" / f"{body['document_id']}.pdf").is_file()

    with sqlite3.connect(tmp_path / "workbench.sqlite3") as connection:
        stored_text = connection.execute(
            "SELECT extracted_text FROM document_pages WHERE document_id = ?",
            (body["document_id"],),
        ).fetchone()[0]
    assert "Valve inspection passed" in stored_text

    listing = asyncio.run(get_json(app, "/api/v1/documents"))
    assert listing.status_code == 200
    assert len(listing.json()) == 1

    detail = asyncio.run(get_json(app, f"/api/v1/documents/{body['document_id']}"))
    assert detail.status_code == 200
    assert detail.json()["ocr_required_pages"] == []


def test_textless_pdf_is_stored_and_marked_for_future_ocr(tmp_path: Path) -> None:
    app = app_with_document_service(tmp_path)
    response = asyncio.run(post_file(app, "scan.pdf", build_blank_pdf()))

    assert response.status_code == 201
    assert response.json()["ingestion_status"] == "ocr_required"
    assert response.json()["ocr_required_pages"] == [1]


def test_ingests_modern_office_files_for_local_rag(tmp_path: Path) -> None:
    app = app_with_document_service(tmp_path)
    uploads = [
        ("report.docx", build_docx_with_text("Valve inspection is complete."), "DOCX"),
        ("register.xlsx", build_xlsx_with_text("Valve V-14 needs a label."), "XLSX"),
        ("briefing.pptx", build_pptx_with_text("Replace the safety label."), "PPTX"),
    ]

    for filename, content, file_type in uploads:
        response = asyncio.run(post_file(app, filename, content))
        body = response.json()
        assert response.status_code == 201
        assert body["file_type"] == file_type
        assert body["ocr_required"] is False
        assert body["text_char_count"] > 0
        assert body["supports_visual_analysis"] is False


def test_ingests_csv_data_for_local_rag_and_data_analysis(tmp_path: Path) -> None:
    app = app_with_document_service(tmp_path)

    response = asyncio.run(post_file(app, "members.csv", b"Name,Age\nAsha,31\nDev,44\n"))

    assert response.status_code == 201
    body = response.json()
    assert body["file_type"] == "CSV"
    assert body["ocr_required"] is False
    assert body["text_char_count"] > 0


def test_ingests_image_and_marks_it_for_local_ocr(tmp_path: Path) -> None:
    app = app_with_document_service(tmp_path)

    response = asyncio.run(post_file(app, "notice.png", build_png()))

    assert response.status_code == 201
    body = response.json()
    assert body["file_type"] == "PNG"
    assert body["ocr_required"] is True
    assert body["supports_ocr"] is True
    assert body["supports_visual_analysis"] is True


def test_deleting_document_removes_pdf_metadata_and_rag_vectors(tmp_path: Path) -> None:
    app = app_with_document_service(tmp_path)
    created = asyncio.run(post_file(app, "delete_me.pdf", build_pdf_with_text("Delete this local document.")))
    document_id = created.json()["document_id"]

    response = asyncio.run(delete_document_request(app, document_id))

    assert response.status_code == 204
    assert app.state.fake_rag_service.deleted_document_ids == [document_id]
    assert not (tmp_path / "uploads" / f"{document_id}.pdf").exists()
    assert asyncio.run(get_json(app, "/api/v1/documents")).json() == []
    assert asyncio.run(get_json(app, f"/api/v1/documents/{document_id}")).status_code == 404
    with sqlite3.connect(tmp_path / "workbench.sqlite3") as connection:
        assert connection.execute("SELECT COUNT(*) FROM document_pages").fetchone()[0] == 0


def test_rejects_malformed_pdf_before_persisting_it(tmp_path: Path) -> None:
    app = app_with_document_service(tmp_path)
    response = asyncio.run(post_file(app, "broken.pdf", b"%PDF-not-a-real-document"))

    assert response.status_code == 422
    assert list((tmp_path / "uploads").glob("*.pdf")) == []


def test_rejects_encrypted_pdf_before_persisting_it(tmp_path: Path) -> None:
    app = app_with_document_service(tmp_path)
    response = asyncio.run(post_file(app, "locked.pdf", build_blank_pdf(encrypted=True)))

    assert response.status_code == 422
    assert "Password-protected" in response.json()["detail"]
    assert list((tmp_path / "uploads").glob("*.pdf")) == []


def test_rejects_file_larger_than_configured_limit(tmp_path: Path) -> None:
    app = app_with_document_service(tmp_path, max_upload_size_mb=0)
    response = asyncio.run(post_file(app, "too_large.pdf", build_blank_pdf()))

    assert response.status_code == 413
    assert list((tmp_path / "uploads").glob("*.pdf")) == []
