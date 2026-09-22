"""Registry that makes the set of callable local tools explicit."""

from __future__ import annotations

from app.audit.service import LocalAuditService
from app.tools.contracts import LocalTool, ToolError, ToolInvocation, ToolNotFoundError, ToolSpec


class ToolRegistry:
    """Expose and invoke only tools deliberately registered by the backend."""

    def __init__(self, tools: list[LocalTool], audit_service: LocalAuditService | None = None) -> None:
        self._tools = {tool.spec.name: tool for tool in tools}
        self._audit_service = audit_service
        if len(self._tools) != len(tools):
            raise ValueError("Tool names must be unique.")

    def list_specs(self) -> list[ToolSpec]:
        """Return a stable inventory suitable for the UI and API."""
        return [self._tools[name].spec for name in sorted(self._tools)]

    def invoke(self, name: str, payload: dict[str, object]) -> ToolInvocation:
        """Run one known tool; arbitrary callables can never be supplied by a request."""
        tool = self._tools.get(name)
        if tool is None:
            raise ToolNotFoundError(f"The requested tool {name!r} is not available locally.")
        try:
            invocation = tool.invoke(payload)
        except ToolError:
            self._record_invocation(name, "failed")
            raise
        self._record_invocation(invocation.name, "completed", duration_ms=invocation.duration_ms)
        return invocation

    def _record_invocation(self, name: str, status: str, duration_ms: float | None = None) -> None:
        """Persist tool name/status only; payloads and outputs can be confidential."""
        if self._audit_service is None:
            return
        try:
            self._audit_service.record(
                category="tool_execution",
                component="tool_registry",
                operation=name,
                status="completed" if status == "completed" else "failed",
                duration_ms=duration_ms,
            )
        except (OSError, ValueError):
            return
