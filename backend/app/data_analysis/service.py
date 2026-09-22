"""No-code, local spreadsheet analysis over one previously uploaded file."""

from __future__ import annotations

import csv
import re
from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
import math
import operator
from pathlib import Path
from typing import Literal

from openpyxl import load_workbook

from app.documents.repository import DocumentRepository
from app.documents.storage import LocalDocumentStorage


class SpreadsheetAnalysisError(RuntimeError):
    """The selected local file cannot be safely analyzed as a spreadsheet."""


AnalysisOperation = Literal["overview", "count", "aggregate", "grouped_aggregate", "filter", "sort"]


@dataclass(frozen=True)
class SpreadsheetAnalysisResult:
    """Bounded factual output from deterministic local spreadsheet analysis."""

    document_id: str
    filename: str
    sheet_name: str
    operation: AnalysisOperation
    answer: str
    headers: list[str]
    rows: list[list[str]]
    analyzed_row_count: int
    source_row_count: int
    source_was_truncated: bool
    result_was_truncated: bool
    all_rows: list[list[str]] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    statistics: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class _SpreadsheetData:
    headers: list[str]
    rows: list[dict[str, str]]
    sheet_name: str
    source_was_truncated: bool


class LocalSpreadsheetAnalysisService:
    """Analyze a fixed local XLSX/CSV upload using approved calculations only.

    This service deliberately does not generate or execute arbitrary Python. It
    reads a repository-owned file, supports a small transparent set of useful
    data operations, and returns a bounded table for the agent to verify.
    """

    _MAX_SOURCE_ROWS = 100_000
    _MAX_SOURCE_COLUMNS = 100
    _MAX_RESULT_ROWS = 40
    _MAX_RESULT_COLUMNS = 12
    _HEADER_SCAN_ROWS = 15

    def __init__(self, data_dir: Path) -> None:
        self.repository = DocumentRepository(data_dir)
        self.repository.initialize()
        self.storage = LocalDocumentStorage(data_dir)

    def analyze(self, document_id: str, question: str, sheet_name: str | None = None, header_row: int | None = None) -> SpreadsheetAnalysisResult:
        """Run a deterministic analysis over one previously-uploaded XLSX or CSV."""
        normalized_question = " ".join(question.split())
        if not normalized_question:
            raise SpreadsheetAnalysisError("A data-analysis question is required.")
        document = self.repository.get(document_id)
        if document is None:
            raise SpreadsheetAnalysisError("The selected local spreadsheet was not found.")
        stored_filename = self.repository.get_stored_filename(document_id)
        path = self.storage.stored_document_path(stored_filename) if stored_filename else None
        if path is None:
            raise SpreadsheetAnalysisError("The selected local spreadsheet file is unavailable.")
        if path.suffix.lower() not in {".xlsx", ".csv"}:
            raise SpreadsheetAnalysisError("Data analysis currently supports uploaded XLSX or CSV files.")

        data = self._read_cached(str(path), path.stat().st_mtime_ns, path.stat().st_size, sheet_name, header_row)
        if not data.headers or not data.rows:
            raise SpreadsheetAnalysisError("The selected spreadsheet has no data rows to analyze.")
        return self._run_operation(document_id, document.original_filename, data, normalized_question)

    @staticmethod
    @lru_cache(maxsize=3)
    def _read_cached(path: str, modified: int, size: int, sheet_name: str | None, header_row: int | None):
        reader = object.__new__(LocalSpreadsheetAnalysisService)
        reader._requested_header_row = header_row
        return reader._read_csv(Path(path)) if path.endswith(".csv") else reader._read_xlsx(Path(path), sheet_name)

    def inspect(self, document_id: str, sheet_name: str | None = None, header_row: int | None = None) -> dict:
        stored = self.repository.get_stored_filename(document_id)
        if not stored:
            raise SpreadsheetAnalysisError("The selected file was not found.")
        path = self.storage.stored_document_path(stored)
        if path.suffix.lower() not in {".csv", ".xlsx"}:
            raise SpreadsheetAnalysisError("Select an XLSX or CSV file.")
        sheets = ["CSV data"]
        if path.suffix.lower() == ".xlsx":
            workbook = load_workbook(path, read_only=True, data_only=True)
            try:
                sheets = [sheet.title for sheet in workbook if sheet.sheet_state == "visible"]
            finally:
                workbook.close()
        data = self._read_cached(str(path), path.stat().st_mtime_ns, path.stat().st_size, sheet_name, header_row)
        return {"sheets": sheets, "sheet_name": data.sheet_name, "headers": data.headers,
                "row_count": len(data.rows), "preview": [[r.get(h, "") for h in data.headers] for r in data.rows[:5]]}

    def preview_plan(self, document_id: str, question: str, sheet_name: str | None = None, header_row: int | None = None) -> dict:
        from app.data_analysis.planner import compile_plan
        stored = self.repository.get_stored_filename(document_id)
        if not stored:
            raise SpreadsheetAnalysisError("The selected file was not found.")
        path = self.storage.stored_document_path(stored)
        if path.suffix not in {".csv", ".xlsx"}:
            raise SpreadsheetAnalysisError("Select an XLSX or CSV file.")
        data = self._read_cached(str(path), path.stat().st_mtime_ns, path.stat().st_size, sheet_name, header_row)
        plan = compile_plan(self, data, question)
        return {"steps": plan.steps, "sheet_name": data.sheet_name, "source_rows": len(data.rows)}

    def _read_csv(self, path: Path) -> _SpreadsheetData:
        try:
            with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as source:
                sample = source.read(8_192)
                source.seek(0)
                try:
                    dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
                except csv.Error:
                    dialect = csv.excel
                reader = csv.reader(source, dialect)
                raw_rows = []
                limit = self._MAX_SOURCE_ROWS + max(self._HEADER_SCAN_ROWS, getattr(self, "_requested_header_row", None) or 0) + 2
                for index, row in enumerate(reader):
                    if index >= limit:
                        raise SpreadsheetAnalysisError("This CSV exceeds the row scan limit. Split it into smaller files; no partial analysis was performed.")
                    raw_rows.append(row)
        except OSError as error:
            raise SpreadsheetAnalysisError("The selected CSV file could not be opened locally.") from error
        return self._normalise_rows(raw_rows, "CSV data")

    def _read_xlsx(self, path: Path, requested_sheet: str | None = None) -> _SpreadsheetData:
        workbook = formulas = None
        try:
            workbook = load_workbook(path, read_only=True, data_only=True)
            visible_sheets = [sheet for sheet in workbook.worksheets if sheet.sheet_state == "visible"]
            if not visible_sheets:
                raise SpreadsheetAnalysisError("The selected XLSX file has no visible worksheet to analyze.")
            if requested_sheet and requested_sheet not in [sheet.title for sheet in visible_sheets]:
                raise SpreadsheetAnalysisError("The selected worksheet was not found.")
            worksheet = workbook[requested_sheet] if requested_sheet else max(visible_sheets, key=lambda sheet: min(sheet.max_row or 0, self._MAX_SOURCE_ROWS) * min(sheet.max_column or 0, self._MAX_SOURCE_COLUMNS))
            if worksheet.max_column and worksheet.max_column > self._MAX_SOURCE_COLUMNS:
                raise SpreadsheetAnalysisError("This sheet exceeds 100 columns. Select a smaller dataset before analysis.")
            limit = self._MAX_SOURCE_ROWS + max(self._HEADER_SCAN_ROWS, getattr(self, "_requested_header_row", None) or 0) + 2
            formulas = load_workbook(path, read_only=True, data_only=False)
            formula_rows = formulas[worksheet.title].iter_rows(max_col=self._MAX_SOURCE_COLUMNS)
            raw_rows = []
            for row_index, (values, cells) in enumerate(zip(worksheet.iter_rows(max_col=self._MAX_SOURCE_COLUMNS, values_only=True), formula_rows)):
                if row_index >= limit:
                    raise SpreadsheetAnalysisError("This sheet exceeds the row scan limit. Split it into smaller files; no partial analysis was performed.")
                for value, cell in zip(values, cells):
                    if cell.data_type == "f" and value is None:
                        raise SpreadsheetAnalysisError("A formula has no saved calculated value. Open this workbook in Excel/WPS, recalculate and save it, then upload the saved copy.")
                raw_rows.append(["" if value is None else str(value) for value in values])
            sheet_name = worksheet.title
        except SpreadsheetAnalysisError:
            raise
        except Exception as error:
            raise SpreadsheetAnalysisError("The selected XLSX file could not be opened locally.") from error
        finally:
            if workbook is not None:
                workbook.close()
            if formulas is not None:
                formulas.close()
        return self._normalise_rows(raw_rows, sheet_name)

    def _normalise_rows(self, raw_rows: list[list[str]], sheet_name: str) -> _SpreadsheetData:
        if any(len(row) > self._MAX_SOURCE_COLUMNS and any(str(v).strip() for v in row[self._MAX_SOURCE_COLUMNS:]) for row in raw_rows):
            raise SpreadsheetAnalysisError("This sheet exceeds 100 columns. Select a smaller dataset before analysis.")
        requested = getattr(self, "_requested_header_row", None)
        if requested:
            if requested < 1 or requested > len(raw_rows):
                raise SpreadsheetAnalysisError("The heading row is outside this worksheet.")
            raw_rows = raw_rows[requested - 1:]
        non_empty_rows = [row[: self._MAX_SOURCE_COLUMNS] for row in raw_rows if any(str(value).strip() for value in row)]
        if len(non_empty_rows) < 2:
            raise SpreadsheetAnalysisError("The selected spreadsheet needs a heading row and at least one data row.")
        header_index = 0 if requested else self._header_row_index(non_empty_rows)
        raw_header_row = non_empty_rows[header_index]
        last_header_index = max(
            index for index, value in enumerate(raw_header_row) if str(value).strip()
        )
        data_width = max((max((i + 1 for i, v in enumerate(row) if str(v).strip()), default=0) for row in non_empty_rows[header_index + 1:]), default=0)
        width = max(last_header_index + 1, data_width)
        raw_headers = (raw_header_row + [""] * width)[:width]
        headers: list[str] = []
        seen: dict[str, int] = {}
        for index, raw_header in enumerate(raw_headers, start=1):
            base = str(raw_header).strip() or f"Column {index}"
            normalized = base.casefold()
            seen[normalized] = seen.get(normalized, 0) + 1
            headers.append(base if seen[normalized] == 1 else f"{base} ({seen[normalized]})")
        if len(non_empty_rows) > header_index + self._MAX_SOURCE_ROWS + 1:
            raise SpreadsheetAnalysisError("This sheet exceeds 100,000 rows. Split it into smaller files; no partial analysis was performed.")
        row_values = non_empty_rows[header_index + 1:]
        rows = [
            {
                header: str(values[index]).strip() if index < len(values) else ""
                for index, header in enumerate(headers)
            }
            for values in row_values
        ]
        return _SpreadsheetData(
            headers=headers,
            rows=rows,
            sheet_name=sheet_name,
            source_was_truncated=len(non_empty_rows) > header_index + self._MAX_SOURCE_ROWS + 1,
        )

    def _header_row_index(self, rows: list[list[str]]) -> int:
        """Choose the strongest early heading row without guessing from later data."""
        candidates = rows[: self._HEADER_SCAN_ROWS]
        return max(
            range(len(candidates)),
            key=lambda index: (
                sum(1 for value in candidates[index] if str(value).strip()),
                sum(
                    1
                    for value in candidates[index]
                    if str(value).strip() and self._number(str(value)) is None
                ),
                -index,
            ),
        )

    def _run_operation(
        self,
        document_id: str,
        filename: str,
        data: _SpreadsheetData,
        question: str,
    ) -> SpreadsheetAnalysisResult:
        from app.data_analysis.executor import execute
        return execute(self, document_id, filename, data, question)

    def _result(
        self,
        document_id: str,
        filename: str,
        data: _SpreadsheetData,
        operation: AnalysisOperation,
        summary: str,
        headers: list[str],
        rows: list[list[str]],
        analyzed_row_count: int,
        result_was_truncated: bool,
    ) -> SpreadsheetAnalysisResult:
        visible_rows = rows[:self._MAX_RESULT_ROWS]
        markdown_headers = [self._markdown_cell(header) for header in headers[:self._MAX_RESULT_COLUMNS]]
        markdown_rows = [
            "| " + " | ".join(self._markdown_cell(value) for value in row[:self._MAX_RESULT_COLUMNS]) + " |"
            for row in visible_rows
        ]
        answer_lines = [
            "**Local data analysis result**",
            summary,
            f"Source: {filename} · {data.sheet_name} · {analyzed_row_count} row(s) analyzed.",
            "",
            "| " + " | ".join(markdown_headers) + " |",
            "| " + " | ".join("---" for _ in headers[:self._MAX_RESULT_COLUMNS]) + " |",
            *markdown_rows,
        ]
        if result_was_truncated or len(rows) > len(visible_rows):
            answer_lines.append("")
            answer_lines.append(
                f"Preview shows the first {len(visible_rows)} rows; exports include all {len(rows)} matching result rows."
            )
        if data.source_was_truncated:
            answer_lines.append("Only the first 10,000 spreadsheet rows were analyzed in this prototype.")
        return SpreadsheetAnalysisResult(
            document_id=document_id,
            filename=filename,
            sheet_name=data.sheet_name,
            operation=operation,
            answer="\n".join(answer_lines),
            headers=headers,
            rows=visible_rows,
            all_rows=rows,
            analyzed_row_count=analyzed_row_count,
            source_row_count=len(data.rows),
            source_was_truncated=data.source_was_truncated,
            result_was_truncated=result_was_truncated or len(rows) > len(visible_rows),
        )

    @staticmethod
    def _normalise(value: str) -> str:
        return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()

    def _header_after_keyword(self, headers: list[str], question: str, keyword: str) -> str | None:
        match = re.search(rf"\b{re.escape(keyword)}\s+(.+)$", question)
        if not match:
            return None
        requested = self._normalise(match.group(1))
        return self._find_header(headers, requested)

    def _requested_numeric_header(self, data: _SpreadsheetData, question: str) -> str | None:
        candidates = [
            header
            for header in data.headers
            if any(self._number(row.get(header, "")) is not None for row in data.rows)
        ]
        requested = self._find_header(candidates, question)
        if requested:
            return requested
        return candidates[0] if len(candidates) == 1 else None

    def _find_header(self, headers: list[str], question: str) -> str | None:
        normal_question = self._normalise(question)
        for header in sorted(headers, key=len, reverse=True):
            normalized_header = self._normalise(header)
            if normalized_header and re.search(rf"(?:^|\s){re.escape(normalized_header)}(?:\s|$)", normal_question):
                return header
        return None

    @staticmethod
    def _operation_word(question: str) -> str | None:
        if any(word in question for word in ("average", "mean")):
            return "average"
        if any(word in question for word in ("total", "sum")):
            return "total"
        if any(word in question for word in ("minimum", "lowest", " min ")):
            return "minimum"
        if any(word in question for word in ("maximum", "highest", " max ")):
            return "maximum"
        if any(word in question for word in ("count", "how many", "number of")):
            return "count"
        return None

    def _filter_rule(self, data: _SpreadsheetData, question: str) -> tuple[str, str, float] | None:
        comparisons = {
            "greater than": ">",
            "more than": ">",
            "over": ">",
            "at least": ">=",
            "less than": "<",
            "below": "<",
            "under": "<",
            "at most": "<=",
        }
        for phrase, comparator in comparisons.items():
            match = re.search(rf"(.+?)\s+{re.escape(phrase)}\s+(-?[0-9][0-9,]*(?:\.[0-9]+)?)\b", question)
            if not match:
                continue
            header = self._find_header(data.headers, match.group(1))
            number = self._number(match.group(2))
            if header and number is not None:
                return header, comparator, number
        return None

    def _sort_request(self, headers: list[str], question: str) -> tuple[str, bool] | None:
        descending = any(phrase in question for phrase in ("descending", "desc order", "high to low", "highest to lowest"))
        ascending = any(phrase in question for phrase in ("ascending", "asc order", "low to high", "lowest to highest"))
        if not descending and not ascending:
            return None
        header = self._find_header(headers, question)
        if header is None:
            raise SpreadsheetAnalysisError(
                "Specify the spreadsheet column to sort, for example: sort performance grade in descending order."
            )
        return header, descending

    def _sort_rows(
        self,
        rows: list[dict[str, str]],
        header: str,
        descending: bool,
    ) -> list[dict[str, str]]:
        non_empty_rows = [row for row in rows if row.get(header, "").strip()]
        empty_rows = [row for row in rows if not row.get(header, "").strip()]
        numeric_values = [self._number(row.get(header, "")) for row in non_empty_rows]
        if non_empty_rows and all(value is not None for value in numeric_values):
            ordered = sorted(
                non_empty_rows,
                key=lambda row: self._number(row.get(header, "")) or 0,
                reverse=descending,
            )
        else:
            ordered = sorted(
                non_empty_rows,
                key=lambda row: row.get(header, "").casefold(),
                reverse=descending,
            )
        return ordered + empty_rows

    @staticmethod
    def _matches_filter(value: str, comparator: str, threshold: float) -> bool:
        number = LocalSpreadsheetAnalysisService._number(value)
        if number is None:
            return False
        return {
            ">": number > threshold,
            ">=": number >= threshold,
            "<": number < threshold,
            "<=": number <= threshold,
        }[comparator]

    @staticmethod
    def _aggregate(values: list[float], operation: str) -> float:
        if operation == "average":
            return sum(values) / len(values)
        if operation == "total":
            return sum(values)
        if operation == "minimum":
            return min(values)
        if operation == "maximum":
            return max(values)
        raise SpreadsheetAnalysisError("The requested local aggregation is not supported.")

    @staticmethod
    def _number(value: str) -> float | None:
        normalized = value.strip().replace(",", "").replace("₹", "").replace("$", "")
        if normalized.endswith("%"):
            normalized = normalized[:-1]
        try:
            number = float(normalized) if normalized else None
            return number if number is not None and math.isfinite(number) else None
        except ValueError:
            return None

    @staticmethod
    def _format_number(value: float) -> str:
        return str(int(value)) if float(value).is_integer() else f"{value:.2f}".rstrip("0").rstrip(".")

    def _table_from_rows(self, headers: list[str], rows: list[dict[str, str]]) -> tuple[list[str], list[list[str]], bool]:
        visible_headers = headers[: self._MAX_RESULT_COLUMNS]
        return (
            visible_headers,
            [[row.get(header, "") for header in visible_headers] for row in rows[: self._MAX_RESULT_ROWS]],
            len(rows) > self._MAX_RESULT_ROWS or len(headers) > self._MAX_RESULT_COLUMNS,
        )

    @staticmethod
    def _sorted_pairs(values: dict[str, object]) -> list[tuple[str, object]]:
        return sorted(values.items(), key=lambda item: (-len(item[1]) if isinstance(item[1], list) else -int(item[1]), item[0]))

    @staticmethod
    def _markdown_cell(value: str) -> str:
        return " ".join(str(value).replace("|", "/").splitlines()).strip() or "—"

    @staticmethod
    def _short(value: str, limit: int) -> str:
        compact = " ".join(value.split())
        return compact if len(compact) <= limit else f"{compact[: limit - 3]}..."
