"""Phase 8 API for explicitly requested Docker-isolated Python execution."""

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.dependencies import get_audit_service, get_sandbox_service
from app.audit.service import LocalAuditService
from app.sandbox.models import PythonSandboxRequest, PythonSandboxResult
from app.sandbox.service import DockerPythonSandbox, SandboxError

router = APIRouter(tags=["sandbox"])


@router.post("/sandbox/python", response_model=PythonSandboxResult, status_code=status.HTTP_200_OK)
def run_python(
    request: PythonSandboxRequest,
    sandbox: DockerPythonSandbox = Depends(get_sandbox_service),
    audit_service: LocalAuditService = Depends(get_audit_service),
) -> PythonSandboxResult:
    """Run code in Docker; there is intentionally no host-Python fallback."""
    try:
        result = sandbox.execute(request.code)
    except SandboxError as error:
        audit_service.record(
            category="sandbox_execution",
            component="docker_sandbox",
            operation="run_python",
            status="failed",
            details={"code_characters": len(request.code)},
        )
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)) from error
    audit_service.record(
        category="sandbox_execution",
        component="docker_sandbox",
        operation="run_python",
        status="completed" if result.status == "completed" else "failed",
        duration_ms=result.duration_ms,
        details={
            "code_characters": len(request.code),
            "exit_code": result.exit_code if result.exit_code is not None else -1,
            "result_status": result.status,
        },
    )
    return result
