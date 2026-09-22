"""Non-sensitive system and security-evidence endpoints."""

from urllib.parse import urlparse
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.dependencies import get_audit_service, get_model_router, get_qdrant_client, get_readiness_ollama_client
from app.audit.models import NetworkEvidence, SecurityStatusResponse
from app.audit.service import LocalAuditService
from app.core.config import Settings, get_settings
from app.inference.ollama import LocalOllamaClient, OllamaError
from app.model_router.service import LocalModelRouter, ModelTask
from app.rag.qdrant import LocalQdrantClient, QdrantError

router = APIRouter(tags=["system"])


class ServiceReadiness(BaseModel):
    """One non-sensitive local dependency state for the operator UI."""

    status: Literal["ready", "unavailable", "models_missing"]
    detail: str
    missing_models: list[str] = Field(default_factory=list)


class ReadinessResponse(BaseModel):
    """Current readiness of the host-run local AI dependencies."""

    status: Literal["ready", "degraded"]
    local_only_mode: bool
    services: dict[str, ServiceReadiness]


@router.get("/health")
def health(
    settings: Settings = Depends(get_settings),
    model_router: LocalModelRouter = Depends(get_model_router),
) -> dict[str, str | bool]:
    """Report whether the API process is running and its declared operating mode."""
    return {
        "status": "ok",
        "app_name": settings.app_name,
        "environment": settings.environment,
        "local_only_mode": settings.local_only_mode,
        "cloud_model_fallback_enabled": settings.allow_cloud_models,
        "configured_chat_model": model_router.resolve(ModelTask.CHAT).model,
        "inference_location": "local_ollama",
    }


@router.get("/readiness", response_model=ReadinessResponse)
def readiness(
    settings: Settings = Depends(get_settings),
    model_router: LocalModelRouter = Depends(get_model_router),
    ollama: LocalOllamaClient = Depends(get_readiness_ollama_client),
    qdrant: LocalQdrantClient = Depends(get_qdrant_client),
) -> ReadinessResponse:
    """Check live local prerequisites without sending document or prompt content."""
    required_models = sorted({route.model for route in model_router.list_routes()})
    try:
        reported_models = ollama.list_models()
        available_models = {
            model["name"]
            for model in reported_models
            if isinstance(model, dict) and isinstance(model.get("name"), str)
        }
        missing_models = [model for model in required_models if model not in available_models]
        ollama_status = ServiceReadiness(
            status="models_missing" if missing_models else "ready",
            detail=(
                f"{len(missing_models)} configured local model(s) are missing."
                if missing_models
                else f"{len(required_models)} configured local model(s) are available."
            ),
            missing_models=missing_models,
        )
    except OllamaError:
        ollama_status = ServiceReadiness(
            status="unavailable",
            detail="Ollama is not reachable at its configured loopback endpoint.",
        )

    try:
        qdrant.probe()
        qdrant_status = ServiceReadiness(
            status="ready",
            detail="Qdrant is reachable on its configured loopback endpoint.",
        )
    except QdrantError:
        qdrant_status = ServiceReadiness(
            status="unavailable",
            detail="Qdrant is unavailable. Start it with: docker compose up -d qdrant",
        )

    services = {"ollama": ollama_status, "qdrant": qdrant_status}
    return ReadinessResponse(
        status="ready" if all(service.status == "ready" for service in services.values()) else "degraded",
        local_only_mode=settings.local_only_mode,
        services=services,
    )


@router.get("/security/status", response_model=SecurityStatusResponse)
def security_status(
    settings: Settings = Depends(get_settings),
    audit_service: LocalAuditService = Depends(get_audit_service),
) -> SecurityStatusResponse:
    """Report observed app controls without representing them as host-wide monitoring."""
    summary = audit_service.summary()
    return SecurityStatusResponse(
        local_only_mode=settings.local_only_mode,
        cloud_model_fallback_enabled=settings.allow_cloud_models,
        approved_loopback_destinations={
            "ollama": urlparse(settings.ollama_base_url).netloc,
            "qdrant": urlparse(settings.qdrant_base_url).netloc,
        },
        network_evidence=NetworkEvidence(
            application_outbound_ledger="implemented",
            application_outbound_scope=(
                "Records HTTP calls issued through this app's instrumented Ollama and Qdrant "
                "clients after Phase 12; it does not observe other processes or bypasses."
            ),
            observed_non_loopback_requests=summary.observed_non_loopback_requests,
            host_wide_network_monitoring="not_implemented",
            host_wide_limitation=(
                "This prototype has no firewall/eBPF/proxy-based host egress monitor, so it "
                "cannot prove machine-wide zero external calls."
            ),
        ),
        audit_summary=summary,
    )
