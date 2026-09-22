"""Bounded API and tool models for isolated Python execution."""

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class PythonSandboxRequest(BaseModel):
    """Code supplied for one isolated, non-networked execution."""

    code: str = Field(min_length=1, max_length=20_000)

    @field_validator("code")
    @classmethod
    def code_must_contain_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Python code must contain text.")
        return value


class PythonSandboxResult(BaseModel):
    """Only execution facts and bounded captured output are returned."""

    execution_id: str
    status: Literal["completed", "failed", "timed_out", "output_limited"]
    exit_code: int | None
    stdout: str
    stderr: str
    stdout_truncated: bool
    stderr_truncated: bool
    duration_ms: float
