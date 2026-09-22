"""Phase 11 tests for real local DOCX, XLSX, and PPTX package generation."""

import asyncio
from pathlib import Path

import httpx
from docx import Document
from openpyxl import load_workbook
from pptx import Presentation

from app.api.dependencies import get_deliverable_service
from app.deliverables.models import DeliverableFormat, InspectionPackageRequest
from app.deliverables.service import LocalDeliverableService
from app.main import create_app
from app.tools.inspection_package import GenerateInspectionPackageTool


def sample_request(*, formats: list[DeliverableFormat] | None = None) -> InspectionPackageRequest:
    return InspectionPackageRequest(
        title="Pump station inspection analysis",
        summary="A local package for an operator review of the pump station inspection.",
        findings=[
            "Valve V-14 has no readable identification label.",
            "The emergency exit route is partially obstructed by stored materials.",
        ],
        recommendations=[
            "Replace the V-14 identification label before the next inspection.",
            "Remove stored materials from the emergency exit route immediately.",
        ],
        sources=[{"filename": "pump_station_report.pdf", "page_number": 2}],
        formats=formats or [DeliverableFormat.DOCX, DeliverableFormat.XLSX, DeliverableFormat.PPTX],
    )


def test_generates_openable_docx_xlsx_and_pptx_with_requested_content(tmp_path: Path) -> None:
    service = LocalDeliverableService(tmp_path)

    response = service.generate(sample_request())

    assert len(response.files) == 3
    package_dir = tmp_path / "deliverables" / response.deliverable_id
    docx_path = package_dir / "Inspection_Analysis.docx"
    xlsx_path = package_dir / "Risk_Assessment.xlsx"
    pptx_path = package_dir / "Management_Report.pptx"
    assert all(path.is_file() and path.stat().st_size > 0 for path in (docx_path, xlsx_path, pptx_path))

    document_text = "\n".join(paragraph.text for paragraph in Document(docx_path).paragraphs)
    assert "Pump station inspection analysis" in document_text
    assert "Valve V-14 has no readable identification label." in document_text
    assert "pump_station_report.pdf - page 2" in document_text

    workbook = load_workbook(xlsx_path, data_only=False)
    assert workbook.sheetnames == ["Summary", "Findings", "Recommendations", "Sources"]
    assert workbook["Summary"]["B5"].value == "=COUNTA(Findings!A2:A21)"
    assert workbook["Findings"]["B2"].value.startswith("Valve V-14")

    presentation = Presentation(pptx_path)
    assert len(presentation.slides) == 3
    first_slide_text = "\n".join(
        shape.text for shape in presentation.slides[0].shapes if hasattr(shape, "text")
    )
    assert "Pump station inspection analysis" in first_slide_text


def test_preview_is_parsed_from_the_actual_generated_office_files(tmp_path: Path) -> None:
    service = LocalDeliverableService(tmp_path)
    generated = service.generate(sample_request())

    preview = service.preview(generated.deliverable_id)

    assert {file.format for file in preview.files} == {
        DeliverableFormat.DOCX,
        DeliverableFormat.XLSX,
        DeliverableFormat.PPTX,
    }
    workbook_preview = next(file for file in preview.files if file.format is DeliverableFormat.XLSX)
    findings = next(section for section in workbook_preview.sections if section.title == "Findings")
    assert findings.rows[0] == ["Finding #", "Finding", "Review status"]
    assert "Valve V-14" in findings.rows[1][1]


def test_grounded_search_result_exports_answer_table_and_sources_without_another_model_call(tmp_path: Path) -> None:
    request = InspectionPackageRequest(
        **sample_request().model_dump(exclude_none=True),
        result_answer="Two matching members were found in the indexed local documents.",
        result_table={
            "headers": ["Name", "Age", "Source"],
            "rows": [
                ["Asha Patel", "31", "Source 1, page 2"],
                ["Dev Jain", "44", "Source 2, page 5"],
            ],
        },
    )
    service = LocalDeliverableService(tmp_path)

    generated = service.generate(request)
    package_dir = tmp_path / "deliverables" / generated.deliverable_id

    document = Document(package_dir / "Inspection_Analysis.docx")
    assert "Two matching members" in "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert document.tables[0].cell(1, 0).text == "Asha Patel"

    workbook = load_workbook(package_dir / "Risk_Assessment.xlsx", data_only=False)
    assert workbook["Search result"]["A1"].value == "Grounded answer"
    assert workbook["Search result"]["A4"].value == "Name"
    assert workbook["Search result"]["A5"].value == "Asha Patel"

    presentation = Presentation(package_dir / "Management_Report.pptx")
    assert len(presentation.slides) == 4
    result_slide_text = "\n".join(
        shape.text for shape in presentation.slides[2].shapes if hasattr(shape, "text")
    )
    assert "Grounded search result" in result_slide_text
    result_table = next(shape.table for shape in presentation.slides[2].shapes if getattr(shape, "has_table", False))
    assert result_table.cell(1, 0).text == "Asha Patel"

    preview = service.preview(generated.deliverable_id)
    document_preview = next(file for file in preview.files if file.format is DeliverableFormat.DOCX)
    table_preview = next(section for section in document_preview.sections if section.title == "Table 1")
    assert table_preview.rows[0] == ["Name", "Age", "Source"]


def test_page_result_export_accepts_a_nine_column_table(tmp_path: Path) -> None:
    request = InspectionPackageRequest(
        **sample_request(formats=[DeliverableFormat.XLSX, DeliverableFormat.PPTX]).model_dump(exclude_none=True),
        result_table={
            "headers": [
                "Member ID", "Name", "Age", "Gender", "City", "Email", "Membership", "Join date", "Status",
            ],
            "rows": [[
                "MEM0001", "Kabir Kaur", "29", "Male", "Indore", "kabir@example.test", "Family", "02 Feb 2020", "Pending",
            ]],
        },
    )

    response = LocalDeliverableService(tmp_path).generate(request)
    workbook = load_workbook(tmp_path / "deliverables" / response.deliverable_id / "Risk_Assessment.xlsx")

    assert workbook["Search result"]["I1"].value == "Status"


async def post_json(app: object, path: str, payload: dict[str, object]) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(path, json=payload)


async def get_file(app: object, path: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(path)


def test_api_generates_and_serves_only_fixed_opaque_local_files(tmp_path: Path) -> None:
    app = create_app()
    service = LocalDeliverableService(tmp_path)
    app.dependency_overrides[get_deliverable_service] = lambda: service
    request = sample_request()

    created = asyncio.run(
        post_json(app, "/api/v1/deliverables/inspection-package", request.model_dump(mode="json"))
    )

    assert created.status_code == 201
    body = created.json()
    assert len(body["files"]) == 3
    for generated_file in body["files"]:
        downloaded = asyncio.run(get_file(app, generated_file["download_url"]))
        assert downloaded.status_code == 200
        assert downloaded.headers["content-disposition"].startswith("attachment;")
        assert len(downloaded.content) == generated_file["byte_size"]

    preview = asyncio.run(get_file(app, f"/api/v1/deliverables/{body['deliverable_id']}/preview"))
    assert preview.status_code == 200
    assert preview.json()["files"][0]["sections"]

    missing = asyncio.run(get_file(app, "/api/v1/deliverables/not-a-uuid/docx"))
    assert missing.status_code == 404


def test_registered_package_tool_returns_download_metadata_without_echoing_report_text(tmp_path: Path) -> None:
    tool = GenerateInspectionPackageTool(LocalDeliverableService(tmp_path))

    invocation = tool.invoke(sample_request(formats=[DeliverableFormat.XLSX]).model_dump(mode="json"))

    assert invocation.name == "generate_inspection_package"
    assert invocation.output.files[0].format is DeliverableFormat.XLSX
    assert "Pump station" not in invocation.input_summary
