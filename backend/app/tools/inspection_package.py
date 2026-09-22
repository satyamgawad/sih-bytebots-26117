"""Registered local tool for generating auditable office report packages."""

from __future__ import annotations

from time import perf_counter

from pydantic import ValidationError

from app.deliverables.models import InspectionPackageRequest, InspectionPackageResponse
from app.deliverables.service import DeliverableError, LocalDeliverableService
from app.tools.contracts import ToolExecutionError, ToolInputValidationError, ToolInvocation, ToolSpec


class GenerateInspectionPackageTool:
    """Produce actual local DOCX/XLSX/PPTX files only from structured, caller-supplied content."""

    _NAME = "generate_inspection_package"

    def __init__(self, deliverable_service: LocalDeliverableService) -> None:
        self.deliverable_service = deliverable_service

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self._NAME,
            description=(
                "Generate a local DOCX brief, XLSX risk register with formulas, and/or PPTX "
                "management report from supplied findings, recommendations, and source metadata."
            ),
            input_schema=InspectionPackageRequest.model_json_schema(),
            output_schema=InspectionPackageResponse.model_json_schema(),
        )

    def invoke(self, payload: dict[str, object]) -> ToolInvocation:
        try:
            request = InspectionPackageRequest.model_validate(payload)
        except ValidationError as error:
            raise ToolInputValidationError("Invalid input for generate_inspection_package.") from error
        started_at = perf_counter()
        try:
            result = self.deliverable_service.generate(request)
        except DeliverableError as error:
            raise ToolExecutionError(str(error)) from error
        return ToolInvocation(
            name=self._NAME,
            duration_ms=round((perf_counter() - started_at) * 1000, 2),
            input_summary=(
                f"Inspection package requested in {len(request.formats)} format(s), with "
                f"{len(request.findings)} finding(s) and {len(request.sources)} source reference(s)."
            ),
            output=result,
        )
