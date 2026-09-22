"""Local download endpoints for actual office-file generation."""

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse

from app.api.dependencies import get_audit_service, get_deliverable_service
from app.audit.service import LocalAuditService
from app.deliverables.models import (
    DeliverableFormat,
    InspectionPackagePreviewResponse,
    InspectionPackageRequest,
    InspectionPackageResponse,
)
from app.deliverables.service import DeliverableError, DeliverableNotFoundError, LocalDeliverableService

router = APIRouter(tags=["deliverables"])


@router.post(
    "/deliverables/inspection-package",
    response_model=InspectionPackageResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_inspection_package(
    request: InspectionPackageRequest,
    service: LocalDeliverableService = Depends(get_deliverable_service),
    audit_service: LocalAuditService = Depends(get_audit_service),
) -> InspectionPackageResponse:
    """Generate selected office files locally from explicitly supplied inspection content."""
    try:
        response = service.generate(request)
    except DeliverableError as error:
        audit_service.record(
            category="deliverable_generation",
            component="office_generator",
            operation="inspection_package",
            status="failed",
            details={"format_count": len(request.formats), "finding_count": len(request.findings)},
        )
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(error)) from error
    audit_service.record(
        category="deliverable_generation",
        component="office_generator",
        operation="inspection_package",
        status="completed",
        details={
            "format_count": len(response.files),
            "finding_count": len(request.findings),
            "source_count": len(request.sources),
        },
    )
    return response


@router.get(
    "/deliverables/{deliverable_id}/preview",
    response_model=InspectionPackagePreviewResponse,
)
def preview_deliverable(
    deliverable_id: str,
    service: LocalDeliverableService = Depends(get_deliverable_service),
) -> InspectionPackagePreviewResponse:
    """Return a bounded preview parsed from the actual locally generated Office files."""
    try:
        return service.preview(deliverable_id)
    except DeliverableNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except DeliverableError as error:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(error)) from error


@router.get("/deliverables/{deliverable_id}/{file_format}")
def download_deliverable(
    deliverable_id: str,
    file_format: DeliverableFormat,
    service: LocalDeliverableService = Depends(get_deliverable_service),
) -> FileResponse:
    """Download one named artifact from its validated local opaque package directory."""
    try:
        path, media_type = service.get_file(deliverable_id, file_format)
    except DeliverableNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    return FileResponse(path=path, media_type=media_type, filename=path.name)
