"""Registered local no-code spreadsheet-analysis tool for the bounded agent."""

from __future__ import annotations

from time import perf_counter

from pydantic import BaseModel, Field, ValidationError, field_validator

from app.data_analysis.service import LocalSpreadsheetAnalysisService, SpreadsheetAnalysisError
from app.tools.contracts import ToolExecutionError, ToolInputValidationError, ToolInvocation, ToolSpec


class SpreadsheetAnalysisInput(BaseModel):
    """Only a stored document ID and a bounded natural-language task are accepted."""

    document_id: str = Field(min_length=1, max_length=64)
    question: str = Field(min_length=1, max_length=2_000)
    sheet_name: str | None = None
    header_row: int | None = Field(default=None, ge=1, le=1000)

    @field_validator("document_id", "question")
    @classmethod
    def fields_must_contain_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("The spreadsheet-analysis input must contain text.")
        return value.strip()


class SpreadsheetAnalysisOutput(BaseModel):
    """A display- and export-ready result from a local approved calculation."""

    document_id: str
    filename: str
    sheet_name: str
    operation: str
    answer: str
    headers: list[str]
    rows: list[list[str]]
    analyzed_row_count: int
    source_row_count: int
    source_was_truncated: bool
    all_rows: list[list[str]] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)
    statistics: dict[str, str] = Field(default_factory=dict)
    result_was_truncated: bool


class SpreadsheetAnalysisTool:
    """Execute approved local spreadsheet operations; no user Python is generated."""

    _NAME = "analyze_spreadsheet"

    def __init__(self, service: LocalSpreadsheetAnalysisService) -> None:
        self.service = service

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self._NAME,
            description=(
                "Analyze one uploaded local XLSX or CSV using approved no-code operations: "
                "overview, count, average, total, minimum, maximum, grouping, numeric filters, and sorting."
            ),
            input_schema=SpreadsheetAnalysisInput.model_json_schema(),
            output_schema=SpreadsheetAnalysisOutput.model_json_schema(),
        )

    def invoke(self, payload: dict[str, object]) -> ToolInvocation:
        try:
            request = SpreadsheetAnalysisInput.model_validate(payload)
        except ValidationError as error:
            raise ToolInputValidationError("Invalid input for analyze_spreadsheet.") from error
        started_at = perf_counter()
        try:
            result = self.service.analyze(request.document_id, request.question, request.sheet_name, request.header_row)
        except SpreadsheetAnalysisError as error:
            raise ToolExecutionError(str(error)) from error
        return ToolInvocation(
            name=self._NAME,
            duration_ms=round((perf_counter() - started_at) * 1000, 2),
            input_summary=(
                "Selected local spreadsheet accepted; analysis request contains "
                f"{len(request.question)} character(s)."
            ),
            output=SpreadsheetAnalysisOutput(**result.__dict__),
        )
