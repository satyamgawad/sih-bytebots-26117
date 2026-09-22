"""Read-only endpoints for content-minimising local audit evidence."""

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import get_audit_service
from app.audit.models import AuditEvent, AuditSummary
from app.audit.service import LocalAuditService

router = APIRouter(tags=["audit"])


@router.get("/audit/events", response_model=list[AuditEvent])
def list_audit_events(
    limit: int = Query(default=20, ge=1, le=100),
    audit_service: LocalAuditService = Depends(get_audit_service),
) -> list[AuditEvent]:
    """List recent non-content audit metadata from the local append-only ledger."""
    return audit_service.list_events(limit)


@router.get("/audit/summary", response_model=AuditSummary)
def audit_summary(
    audit_service: LocalAuditService = Depends(get_audit_service),
) -> AuditSummary:
    """Return calculated audit counts, including the app-level outbound-call ledger."""
    return audit_service.summary()
