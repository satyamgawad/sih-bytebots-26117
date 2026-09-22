"""Validated tool wrapper around the Docker-only Python sandbox."""

from __future__ import annotations

from time import perf_counter

from pydantic import ValidationError

from app.sandbox.models import PythonSandboxRequest, PythonSandboxResult
from app.sandbox.service import DockerPythonSandbox, SandboxError
from app.tools.contracts import (
    ToolExecutionError,
    ToolInputValidationError,
    ToolInvocation,
    ToolSpec,
)


class PythonSandboxTool:
    """Run supplied Python only via the hardened local Docker sandbox."""

    _NAME = "run_python"

    def __init__(self, sandbox: DockerPythonSandbox) -> None:
        self.sandbox = sandbox

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=self._NAME,
            description=(
                "Execute bounded Python in a short-lived local Docker container with no "
                "network, no writable project mount, resource limits, and a timeout."
            ),
            input_schema=PythonSandboxRequest.model_json_schema(),
            output_schema=PythonSandboxResult.model_json_schema(),
        )

    def invoke(self, payload: dict[str, object]) -> ToolInvocation:
        try:
            request = PythonSandboxRequest.model_validate(payload)
        except ValidationError as error:
            raise ToolInputValidationError("Invalid input for run_python.") from error
        started_at = perf_counter()
        try:
            result = self.sandbox.execute(request.code)
        except SandboxError as error:
            raise ToolExecutionError(str(error)) from error
        return ToolInvocation(
            name=self._NAME,
            duration_ms=round((perf_counter() - started_at) * 1000, 2),
            input_summary=f"Python code accepted ({len(request.code)} characters).",
            output=result,
        )
