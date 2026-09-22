"""Persist exact answer snapshots and export their complete tables locally."""

import json
import re
import math
import sqlite3
from pathlib import Path
from uuid import UUID, uuid4

from docx import Document
from docx.shared import Inches, Pt
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from pptx import Presentation
from pptx.util import Inches as SlideInches, Pt as SlidePt

from app.deliverables.service import LocalDeliverableService


class ResultStore:
    def __init__(self, data_dir: Path):
        self.root = data_dir / "saved_results"
        self.root.mkdir(parents=True, exist_ok=True)
        self.database = data_dir / "results.sqlite3"
        with sqlite3.connect(self.database) as db:
            db.execute("CREATE TABLE IF NOT EXISTS results (id TEXT PRIMARY KEY, content TEXT NOT NULL)")

    def save(self, result: dict) -> dict:
        result = {**result, "result_id": str(uuid4())}
        with sqlite3.connect(self.database) as db:
            db.execute("INSERT INTO results VALUES (?, ?)", (result["result_id"], json.dumps(result)))
        return self.public(result)

    @staticmethod
    def public(result: dict) -> dict:
        table = result.get("table")
        return {**result, "table": {"headers": table["headers"], "rows": table["rows"][:40], "total_rows": len(table["rows"])} if table else None}

    def get(self, result_id: str) -> dict:
        safe_id = str(UUID(result_id))
        with sqlite3.connect(self.database) as db:
            row = db.execute("SELECT content FROM results WHERE id = ?", (safe_id,)).fetchone()
        if not row:
            raise ValueError("This saved result is no longer available.")
        return json.loads(row[0])

    def file_path(self, result_id: str, format: str) -> Path:
        if format not in {"xlsx", "docx", "pptx"}:
            raise ValueError("Choose Excel, Word, or PowerPoint.")
        return self.root / str(UUID(result_id)) / f"Result.{format}"

    def export(self, result_id: str, format: str) -> dict:
        result = self.get(result_id)
        path = self.file_path(result_id, format)
        table = result.get("table") or {"headers": [], "rows": []}
        if format != "xlsx" and (len(table["rows"]) > 2000 or len(table["headers"]) > 24):
            raise ValueError("This result is too large for a readable Word/PowerPoint report (2,000 rows, 24 columns maximum). Choose Excel to export every row and column.")
        if any(len(row) != len(table["headers"]) for row in table["rows"]):
            raise ValueError("The saved table has an incomplete row. Ask for a complete result before exporting.")
        if any(len(str(value)) > 32767 for row in table["rows"] for value in row):
            raise ValueError("A result cell exceeds the Office export length limit. Shorten that field before exporting.")
        path.parent.mkdir(exist_ok=True)
        # Different requests/formats never expose a half-written artifact.
        temporary = path.with_name(f"{uuid4()}.{format}")
        try:
            getattr(self, f"_write_{format}")(temporary, result, table)
            preview = getattr(LocalDeliverableService, f"_preview_{format}")(temporary)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
        return {"format": format, "filename": path.name, "byte_size": path.stat().st_size,
                "download_url": f"/api/v1/assistant/results/{result_id}/files/{format}",
                "total_rows": len(table["rows"]), "sections": [section.model_dump() for section in preview[:12]],
                "preview_limited": len(preview) > 12}

    @staticmethod
    def _metadata(result):
        return [("Question", result["question"]), ("Answer", result["answer"]),
                *list(result.get("statistics", {}).items()),
                *[("Source", f"{s['filename']} · {s.get('section', 'Page ' + str(s.get('page_number', 1)))}") for s in result.get("sources", [])]]

    @staticmethod
    def _write_xlsx(path, result, table):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Results"
        if table["headers"]:
            sheet.append(table["headers"])
            for values in table["rows"]:
                sheet.append(values)
            numeric_columns = set()
            for i, heading in enumerate(table["headers"]):
                values = [str(row[i]).strip() for row in table["rows"] if str(row[i]).strip()]
                # Preserve identifier columns and leading-zero codes.
                if re.search(r"(?:^|[ _])(id|code|phone|zip|postal)(?:$|[ _])", heading, re.I):
                    continue
                if values and all(re.fullmatch(r"-?(?:0|[1-9]\d*)(?:\.\d+)?", value) and math.isfinite(float(value)) and len(value.replace(".", "").replace("-", "")) <= 15 for value in values):
                    numeric_columns.add(i + 1)
            # Keep identifiers, leading zeros and formula-like source text literal.
            for row in sheet:
                for cell in row:
                    if cell.row > 1 and cell.column in numeric_columns and cell.value not in {"", None}:
                        number = float(cell.value)
                        cell.value = int(number) if number.is_integer() else number
                        cell.data_type = "n"
                    else:
                        cell.data_type = "s"
                    cell.alignment = Alignment(vertical="top", wrap_text=True)
            for column in range(1, len(table["headers"]) + 1):
                letter = get_column_letter(column)
                sample = [str(table["headers"][column-1]), *[str(r[column-1]) for r in table["rows"][:100]]]
                sheet.column_dimensions[letter].width = min(48, max(14, max(map(len, sample)) + 2))
                sheet.cell(1, column).fill = PatternFill("solid", fgColor="17324D")
                sheet.cell(1, column).font = Font(color="FFFFFF", bold=True)
            sheet.auto_filter.ref = sheet.dimensions
            sheet.freeze_panes = "A2"
        summary = workbook.create_sheet("Summary")
        for key, value in ResultStore._metadata(result):
            # Excel cells cannot hold more than 32,767 characters.
            for offset in range(0, max(1, len(str(value))), 32000):
                summary.append([key, str(value)[offset:offset + 32000]])
        for row in summary:
            for cell in row:
                cell.data_type = "s"
                cell.alignment = Alignment(wrap_text=True, vertical="top")
        summary.column_dimensions["A"].width = 26
        summary.column_dimensions["B"].width = 100
        workbook.save(path)
        check = load_workbook(path, read_only=True)
        try:
            if table["headers"] and check["Results"].max_row != len(table["rows"]) + 1:
                raise ValueError("Export row count did not match the saved result.")
        finally:
            check.close()

    @staticmethod
    def _write_docx(path, result, table):
        document = Document()
        document.styles["Normal"].font.size = Pt(10)
        section = document.sections[0]
        section.page_width, section.page_height = Inches(11.7), Inches(8.3)
        section.left_margin = section.right_margin = Inches(.6)
        document.add_heading("Analysis result", 0)
        for key, value in ResultStore._metadata(result):
            document.add_heading(key, 2)
            document.add_paragraph(str(value))
        # Wide tables are split into labeled column groups; no cells are dropped.
        for start in range(0, len(table["headers"]), 6):
            columns = table["headers"][start:start + 6]
            document.add_heading(f"Result columns {start + 1}–{start + len(columns)}", 1)
            grid = document.add_table(rows=1, cols=len(columns) + 1)
            grid.style = "Light Shading Accent 1"
            for i, label in enumerate(["Row", *columns]):
                grid.rows[0].cells[i].text = label
            for index, row in enumerate(table["rows"], 1):
                cells = grid.add_row().cells
                for i, value in enumerate([str(index), *row[start:start + 6]]):
                    cells[i].text = str(value)
        document.save(path)

    @staticmethod
    def _write_pptx(path, result, table):
        deck = Presentation()
        deck.slide_width, deck.slide_height = SlideInches(13.33), SlideInches(7.5)

        def text_slide(title, body):
            slide = deck.slides.add_slide(deck.slide_layouts[5])
            slide.shapes.title.text = title
            frame = slide.shapes.add_textbox(SlideInches(.7), SlideInches(1.5), SlideInches(12), SlideInches(5.5)).text_frame
            frame.word_wrap = True
            frame.text = body
            for p in frame.paragraphs:
                p.font.size = SlidePt(18)
            return slide

        for key, value in ResultStore._metadata(result):
            value = str(value)
            # Text pagination preserves all content, including the full answer.
            for offset in range(0, max(1, len(value)), 650):
                text_slide(key, value[offset:offset + 650])
        for start in range(0, len(table["headers"]), 4):
            for offset in range(0, len(table["rows"]), 6):
                rows = table["rows"][offset:offset + 6]
                headers = table["headers"][start:start + 4]
                # Long cells need text slides to remain legible; preserve them verbatim.
                if any(len(str(v)) > 100 for row in rows for v in row[start:start + 4]):
                    for row_index, row in enumerate(rows, offset + 1):
                        for h, value in zip(headers, row[start:start + 4]):
                            for pos in range(0, max(1, len(value)), 650):
                                text_slide(f"Row {row_index} · {h}", value[pos:pos + 650])
                    continue
                slide = text_slide(f"Rows {offset + 1}–{offset + len(rows)} · Columns {start + 1}–{start + len(headers)}", "")
                grid = slide.shapes.add_table(len(rows) + 1, len(headers) + 1, SlideInches(.5), SlideInches(1.6), SlideInches(12.3), SlideInches(4.8)).table
                for i, label in enumerate(["Row", *headers]):
                    grid.cell(0, i).text = label
                for j, row in enumerate(rows, 1):
                    for i, value in enumerate([str(offset + j), *row[start:start + 4]]):
                        grid.cell(j, i).text = str(value)
                for row in grid.rows:
                    for cell in row.cells:
                        for paragraph in cell.text_frame.paragraphs:
                            paragraph.font.size = SlidePt(12)
        deck.save(path)


def extract_answer_table(answer: str) -> dict | None:
    lines = answer.splitlines()
    for i in range(len(lines) - 1):
        headers = [v.strip() for v in lines[i].strip().strip("|").split("|")]
        divider = [v.strip() for v in lines[i + 1].strip().strip("|").split("|")]
        if len(headers) < 2 or len(headers) != len(divider) or not all(re.fullmatch(r":?-{3,}:?", v) for v in divider):
            continue
        rows = []
        for line in lines[i + 2:]:
            if "|" not in line:
                break
            row = [v.strip() for v in line.strip().strip("|").split("|")]
            if len(row) != len(headers):
                raise ValueError("The answer contains an incomplete table row. Ask for a complete table before exporting.")
            rows.append(row)
        return {"headers": headers, "rows": rows}
    return None
