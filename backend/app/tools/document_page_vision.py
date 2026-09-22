"""Typed tool wrapper for explicitly requested local PDF page analysis."""

from __future__ import annotations

from time import perf_counter

from pydantic import ValidationError

from app.tools.contracts import ToolExecutionError, ToolInputValidationError, ToolInvocation, ToolSpec
from app.vision.models import DocumentVisionToolRequest, VisionPageResponse
from app.vision.service import DocumentVisionError, LocalDocumentVisionService


class DocumentPageVisionTool:
    """Analyze exactly one local PDF page through the configured local vision model."""

    _NAME = "analyze_document_page"

    def __init__(self, vision_service: LocalDocumentVisionService) -> None:
        self.vision_service = vision_service

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self._NAME,
            description=(
                "Render one already-stored local PDF page and analyze it with the configured "
                "local vision model. The temporary page image is deleted after the call."
            ),
            input_schema=DocumentVisionToolRequest.model_json_schema(),
            output_schema=VisionPageResponse.model_json_schema(),
        )

    def invoke(self, payload: dict[str, object]) -> ToolInvocation:
        try:
            request = DocumentVisionToolRequest.model_validate(payload)
        except ValidationError as error:
            raise ToolInputValidationError("Invalid input for analyze_document_page.") from error
        started_at = perf_counter()
        try:
            result = self.vision_service.analyze_page(
                request.document_id, request.page_number, request.question
            )
        except DocumentVisionError as error:
            raise ToolExecutionError(str(error)) from error
        return ToolInvocation(
            name=self._NAME,
            duration_ms=round((perf_counter() - started_at) * 1000, 2),
            input_summary=(
                f"Document page {request.page_number}; vision question accepted "
                f"({len(request.question)} characters)."
            ),
            output=result,
        )
