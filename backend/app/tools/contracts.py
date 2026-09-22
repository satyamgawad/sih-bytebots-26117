"""Small, typed contracts for auditable local tool invocation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import BaseModel


class ToolError(RuntimeError):
    """Base error for a tool call that could not complete safely."""


class ToolNotFoundError(ToolError):
    """Raised when an agent asks for a tool that was not registered."""


class ToolInputValidationError(ToolError):
    """Raised when a tool input does not match its explicit schema."""


class ToolExecutionError(ToolError):
    """Raised when a registered tool cannot produce its declared result."""


class ToolSpec(BaseModel):
    """Public description of one actually available tool."""

    name: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]


@dataclass(frozen=True)
class ToolInvocation:
    """Factual metadata and internal output from a single tool execution."""

    name: str
    duration_ms: float
    input_summary: str
    output: object


class LocalTool(Protocol):
    """Every callable tool validates inputs and returns a structured result."""

    @property
    def spec(self) -> ToolSpec: ...

    def invoke(self, payload: dict[str, object]) -> ToolInvocation: ...
