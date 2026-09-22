"""Acceptance checks for exact data operations, complete exports and local routing."""

import asyncio
import json
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import UploadFile
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from docx import Document
from pptx import Presentation

from app.agent.results import ResultStore
from app.api.dependencies import get_document_service, get_tool_registry, get_ollama_client
from app.core.config import Settings, get_settings
from app.data_analysis.service import LocalSpreadsheetAnalysisService, SpreadsheetAnalysisError
from app.documents.service import DocumentIngestionService
from app.main import create_app
from app.tools.registry import ToolRegistry
from app.tools.spreadsheet_analysis import SpreadsheetAnalysisTool


def upload(tmp_path, rows=None):
    rows = rows or [["Dev", 44, "Male", "Mumbai", "A"], ["Asha", 31, "Female", "Mumbai", "B"], ["Raj", 26, "Male", "Pune", "F"], ["Neel", 50, "Male", "Delhi", "C"], ["Sam", 25, "Male", "Pune", "D"]]
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Members"
    sheet.append(["Name", "Age", "Gender", "City", "Grade"])
    for row in rows:
        sheet.append(row)
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
    data = BytesIO()
    workbook.save(data)
    documents = DocumentIngestionService(tmp_path, 50)
    record = asyncio.run(documents.ingest_document(UploadFile(filename="members.xlsx", file=BytesIO(data.getvalue()))))
    return documents, record.document_id, data.getvalue()


@pytest.mark.parametrize("question", [
    "Find male members aged 26–49, sort by age descending, show the count and average age, then prepare an Excel file.",
    "Show rows where age is greater than 25 and age is less than 50 and gender is male, sort by age descending, show count and average age.",
    "Only men with age greater than 25 and less than 50, sort by age descending, show count and average age.",
])
def test_combined_filter_sort_and_statistics(tmp_path, question):
    _, document_id, _ = upload(tmp_path)
    result = LocalSpreadsheetAnalysisService(tmp_path).analyze(document_id, question)
    assert [row[0] for row in result.all_rows] == ["Dev", "Raj"]
    assert result.statistics["Count"] == "2"
    assert result.statistics["Average Age"] == "35"
    assert len(result.steps) >= 5


def test_full_snapshot_exports_and_blank_formula_cells(tmp_path):
    rows = [[f"Member {i}", 30 + i, "Male", "", "A"] for i in range(65)]
    rows[1][0] = "=1+2"
    _, document_id, _ = upload(tmp_path, rows)
    result = LocalSpreadsheetAnalysisService(tmp_path).analyze(document_id, "Show rows sorted by age descending")
    assert len(result.rows) == 40
    assert len(result.all_rows) == 65
    store = ResultStore(tmp_path)
    snapshot = store.save({"question": "Descending age", "answer": result.answer, "statistics": result.statistics,
                           "table": {"headers": result.headers, "rows": result.all_rows}, "sources": [], "steps": []})
    assert snapshot["table"]["total_rows"] == 65
    for format in ["xlsx", "docx", "pptx"]:
        response = store.export(snapshot["result_id"], format)
        assert response["total_rows"] == 65
        assert response["sections"]
    workbook = load_workbook(store.file_path(snapshot["result_id"], "xlsx"), data_only=False)
    sheet = workbook["Results"]
    assert sheet.max_row == 66
    values = list(sheet.values)
    assert values[1][0] == "Member 64"
    assert values[-1][0] == "Member 0"
    assert sheet["A65"].data_type == "s"
    assert sheet["A65"].value == "=1+2"
    workbook.close()
    document = Document(store.file_path(snapshot["result_id"], "docx"))
    assert len(document.tables[0].rows) == 66
    deck = Presentation(store.file_path(snapshot["result_id"], "pptx"))
    table_values = [cell.text for slide in deck.slides for shape in slide.shapes if shape.has_table for row in shape.table.rows for cell in row.cells]
    assert "Member 0" in table_values and "Member 64" in table_values


def test_grades_have_explicit_alphabetic_and_academic_orders(tmp_path):
    _, document_id, _ = upload(tmp_path)
    service = LocalSpreadsheetAnalysisService(tmp_path)
    assert [r[4] for r in service.analyze(document_id, "Sort grade descending").all_rows] == ["F", "D", "C", "B", "A"]
    assert [r[4] for r in service.analyze(document_id, "Sort grade best first").all_rows] == ["A", "B", "C", "D", "F"]


def test_zero_matches_and_unsupported_filters_are_explicit(tmp_path):
    _, document_id, _ = upload(tmp_path)
    service = LocalSpreadsheetAnalysisService(tmp_path)
    result = service.analyze(document_id, "Show rows where age greater than 90")
    assert result.all_rows == []
    assert result.statistics["Matching rows"] == "0"
    with pytest.raises(SpreadsheetAnalysisError):
        service.analyze(document_id, "Show age greater than 25 or age less than 10")
    with pytest.raises(SpreadsheetAnalysisError):
        service.analyze(document_id, "Only married members")
    with pytest.raises(SpreadsheetAnalysisError):
        service.analyze(document_id, "Find members who are not male")
    assert [r[0] for r in service.analyze(document_id, "Show rows where age is 44").all_rows] == ["Dev"]


def test_duplicate_upload_reuses_the_file(tmp_path):
    documents, document_id, content = upload(tmp_path)
    duplicate = asyncio.run(documents.ingest_document(UploadFile(filename="renamed.xlsx", file=BytesIO(content))))
    assert duplicate.document_id == document_id
    assert len(documents.list_documents()) == 1


def test_selected_sheet_and_heading_row(tmp_path):
    workbook = Workbook()
    first = workbook.active
    first.title = "First"
    first.append(["Name", "Age"])
    first.append(["Wrong sheet", 99])
    second = workbook.create_sheet("Second")
    second.append(["Title"])
    second.append(["Name", "Age"])
    second.append(["Selected sheet", 27])
    data = BytesIO(); workbook.save(data)
    documents = DocumentIngestionService(tmp_path, 50)
    record = asyncio.run(documents.ingest_document(UploadFile(filename="sheets.xlsx", file=BytesIO(data.getvalue()))))
    service = LocalSpreadsheetAnalysisService(tmp_path)
    assert service.analyze(record.document_id, "Show rows", "Second", 2).all_rows == [["Selected sheet", "27"]]
    with pytest.raises(SpreadsheetAnalysisError):
        service.analyze(record.document_id, "Show rows", "Missing")


def test_uncalculated_formulas_are_not_treated_as_empty_values(tmp_path):
    workbook = Workbook()
    workbook.active.append(["Name", "Total"])
    workbook.active.append(["Test", "=1+2"])
    content = BytesIO(); workbook.save(content)
    documents = DocumentIngestionService(tmp_path, 50)
    record = asyncio.run(documents.ingest_document(UploadFile(filename="formula.xlsx", file=BytesIO(content.getvalue()))))
    with pytest.raises(SpreadsheetAnalysisError, match="no saved calculated value"):
        LocalSpreadsheetAnalysisService(tmp_path).analyze(record.document_id, "Show rows")


def test_exports_keep_numbers_numeric_and_ids_literal(tmp_path):
    store = ResultStore(tmp_path)
    saved = store.save({"question": "Numbers", "answer": "Three values", "table": {"headers": ["Member ID", "Age", "Code"], "rows": [["0001", "25", "007"]]}})
    store.export(saved["result_id"], "xlsx")
    book = load_workbook(store.file_path(saved["result_id"], "xlsx"))
    assert book["Results"]["A2"].value == "0001"
    assert book["Results"]["B2"].value == 25
    assert book["Results"]["C2"].value == "007"
    book.close()


def test_selected_document_filter_is_sent_to_qdrant_and_checked_again(tmp_path):
    from test_rag import build_service
    from app.rag.qdrant import LocalQdrantClient

    captured = {}
    qdrant = LocalQdrantClient("http://127.0.0.1:6333")
    def fake_request(method, path, payload):
        captured.update(payload)
        return {"result": {"points": []}}
    qdrant._request = fake_request
    qdrant.search("documents", [0.1, 0.2], 5, document_id="chosen")
    assert captured["filter"]["must"][0] == {"key": "document_id", "match": {"value": "chosen"}}
    service, _, _, fake = build_service(tmp_path)
    def search(collection, vector, limit, document_id=None):
        assert document_id == "chosen"
        return [{"id": "chunk-other", "score": 0.99, "payload": {"chunk_id": "chunk-other", "document_id": "other", "filename": "other.pdf", "page_number": 1, "chunk_number": 1, "text": "unrelated"}},
                {"id": "chunk-chosen", "score": 0.9, "payload": {"chunk_id": "chunk-chosen", "document_id": "chosen", "filename": "chosen.pdf", "page_number": 1, "chunk_number": 1, "text": "selected source"}}]
    fake.search = search
    assert [source.document_id for source in service.retrieve("question", document_id="chosen")] == ["chosen"]


def test_plan_preview_does_not_export_or_run_a_model(tmp_path):
    _, document_id, _ = upload(tmp_path)
    plan = LocalSpreadsheetAnalysisService(tmp_path).preview_plan(document_id, "Only male members aged 26-49, sort age descending")
    assert plan["steps"] == ["Filter Age >= 26", "Filter Age <= 49", "Filter Gender = male", "Sort Age: descending"]
    assert not (tmp_path / "saved_results").exists()


def test_assistant_streams_a_multistep_data_run_and_exports(tmp_path):
    documents, document_id, _ = upload(tmp_path)
    application = create_app()
    application.dependency_overrides[get_settings] = lambda: Settings(data_dir=tmp_path)
    application.dependency_overrides[get_document_service] = lambda: documents
    application.dependency_overrides[get_tool_registry] = lambda: ToolRegistry([SpreadsheetAnalysisTool(LocalSpreadsheetAnalysisService(tmp_path))])
    with TestClient(application) as client:
        response = client.post("/api/v1/assistant/runs", json={"request_id": str(uuid4()), "document_id": document_id,
            "question": "Find male members aged 26-49, sort age descending, show count and average age, then prepare an Excel file."})
        assert response.status_code == 200
        events = [json.loads(line) for line in response.text.splitlines()]
        assert not [e for e in events if e["type"] == "error"], events
        result = next(e["result"] for e in events if e["type"] == "result")
        assert result["statistics"]["Count"] == "2"
        artifact = next(e["artifact"] for e in events if e["type"] == "artifact")
        assert client.get(artifact["download_url"]).status_code == 200
        assert client.get(f"/api/v1/assistant/results/{result['result_id']}").json()["table"]["total_rows"] == 2


def test_chat_stream_uses_visible_tokens_only(tmp_path):
    class FakeClient:
        def stream_chat(self, **kwargs):
            yield "Hello "
            yield "locally."
    application = create_app()
    application.dependency_overrides[get_settings] = lambda: Settings(data_dir=tmp_path)
    application.dependency_overrides[get_ollama_client] = lambda: FakeClient()
    with TestClient(application) as client:
        response = client.post("/api/v1/assistant/runs", json={"request_id": str(uuid4()), "mode": "chat", "question": "Hello"})
        events = [json.loads(line) for line in response.text.splitlines()]
        assert [e["text"] for e in events if e["type"] == "token"] == ["Hello ", "locally."]
        assert next(e["result"] for e in events if e["type"] == "result")["answer"] == "Hello locally."
