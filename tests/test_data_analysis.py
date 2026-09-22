"""Checks for deterministic, no-code local spreadsheet analysis."""

import asyncio
from io import BytesIO
from pathlib import Path

from fastapi import UploadFile
from openpyxl import Workbook

from app.data_analysis.service import LocalSpreadsheetAnalysisService
from app.documents.service import DocumentIngestionService


def upload_xlsx(service: DocumentIngestionService) -> str:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Members"
    sheet.append(["Name", "Age", "City", "Status"])
    sheet.append(["Asha", 31, "Mumbai", "Active"])
    sheet.append(["Dev", 44, "Mumbai", "Pending"])
    sheet.append(["Riya", 24, "Pune", "Active"])
    content = BytesIO()
    workbook.save(content)
    upload = UploadFile(filename="members.xlsx", file=BytesIO(content.getvalue()))
    return asyncio.run(service.ingest_document(upload)).document_id


def test_local_spreadsheet_analysis_groups_and_averages_without_running_python(tmp_path: Path) -> None:
    documents = DocumentIngestionService(tmp_path, max_upload_size_mb=5)
    document_id = upload_xlsx(documents)

    result = LocalSpreadsheetAnalysisService(tmp_path).analyze(
        document_id,
        "Show the average age by city.",
    )

    assert result.operation == "grouped_aggregate"
    assert result.headers == ["City", "Average Age"]
    assert result.rows == [["Mumbai", "37.5"], ["Pune", "24"]]
    assert "| City | Average Age |" in result.answer
    assert "members.xlsx" in result.answer


def test_local_spreadsheet_analysis_filters_numeric_rows(tmp_path: Path) -> None:
    documents = DocumentIngestionService(tmp_path, max_upload_size_mb=5)
    document_id = upload_xlsx(documents)

    result = LocalSpreadsheetAnalysisService(tmp_path).analyze(
        document_id,
        "Show rows where age is greater than 25.",
    )

    assert result.operation == "filter"
    assert result.headers == ["Name", "Age", "City", "Status"]
    assert [row[0] for row in result.rows] == ["Asha", "Dev"]


def test_local_spreadsheet_analysis_sorts_text_values_in_descending_order(tmp_path: Path) -> None:
    documents = DocumentIngestionService(tmp_path, max_upload_size_mb=5)
    document_id = upload_xlsx(documents)

    result = LocalSpreadsheetAnalysisService(tmp_path).analyze(
        document_id,
        "Arrange the members by status in descending order.",
    )

    assert result.operation == "sort"
    assert result.headers == ["Name", "Age", "City", "Status"]
    assert [row[3] for row in result.rows] == ["Pending", "Active", "Active"]
    assert "descending order" in result.answer


def test_local_spreadsheet_analysis_uses_the_data_sheet_and_skips_a_title_row(tmp_path: Path) -> None:
    workbook = Workbook()
    intro = workbook.active
    intro.title = "Read me"
    intro.append(["This workbook contains student results"])
    results = workbook.create_sheet("Student results")
    results.append(["Student performance export"])
    results.append(["Student ID", "Performance Grade", "Score"])
    results.append(["STU-1", "A", 92])
    results.append(["STU-2", "C", 68])
    results.append(["STU-3", "F", 35])
    content = BytesIO()
    workbook.save(content)

    documents = DocumentIngestionService(tmp_path, max_upload_size_mb=5)
    upload = UploadFile(filename="student_results.xlsx", file=BytesIO(content.getvalue()))
    document_id = asyncio.run(documents.ingest_document(upload)).document_id

    result = LocalSpreadsheetAnalysisService(tmp_path).analyze(
        document_id,
        "Arrange students by performance grade in descending order.",
    )

    assert result.sheet_name == "Student results"
    assert result.headers == ["Student ID", "Performance Grade", "Score"]
    assert [row[1] for row in result.rows] == ["F", "C", "A"]
