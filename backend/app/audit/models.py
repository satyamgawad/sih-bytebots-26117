"""Safe event contracts for the local security/audit dashboard."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

AuditCategory = Literal[
    "model_inference",
    "outbound_request",
    "tool_execution",
    "document_processing",
    "knowledge_base",
    "agent_run",
    "sandbox_execution",
    "deliverable_generation",
]
AuditStatus = Literal["completed", "failed", "blocked"]
AuditDetails = dict[str, str | int | float | bool]


class AuditEvent(BaseModel):
    """Non-content metadata for one observed local operation."""

    event_id: str
    occurred_at: datetime
    category: AuditCategory
    component: str
    operation: str
    status: AuditStatus
    inference_location: str | None = None
    model: str | None = None
    duration_ms: float | None = None
    details: AuditDetails = Field(default_factory=dict)


class AuditSummary(BaseModel):
    """Aggregates calculated from persisted events, never synthetic security claims."""

    total_events: int
    events_by_category: dict[str, int]
    events_by_status: dict[str, int]
    observed_outbound_requests: int
    observed_non_loopback_requests: int


class NetworkEvidence(BaseModel):
    """State the exact coverage boundary for network-related evidence."""

    application_outbound_ledger: Literal["implemented"]
    application_outbound_scope: str
    observed_non_loopback_requests: int
    host_wide_network_monitoring: Literal["not_implemented"]
    host_wide_limitation: str


class SecurityStatusResponse(BaseModel):
    """Inspectably honest local-sovereignty status for the UI and SIH judges."""

    local_only_mode: bool
    cloud_model_fallback_enabled: bool
    approved_loopback_destinations: dict[str, str]
    network_evidence: NetworkEvidence
    audit_summary: AuditSummary
