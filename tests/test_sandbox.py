"""Phase 8 tests: sandbox commands are hardened and never fall back to host Python."""

import asyncio
from pathlib import Path

import httpx
import pytest

from app.api.dependencies import get_sandbox_service
from app.core.config import Settings
from app.main import create_app
from app.sandbox.models import PythonSandboxResult
from app.sandbox.service import CommandOutcome, DockerPythonSandbox, DockerSandboxUnavailableError
from app.tools.contracts import ToolInputValidationError
from app.tools.python_sandbox import PythonSandboxTool


def settings_for(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path, sandbox_timeout_seconds=2, sandbox_max_code_chars=200)


def test_sandbox_builds_hardened_docker_command(tmp_path: Path) -> None:
    sandbox = DockerPythonSandbox(settings_for(tmp_path))

    command = sandbox.build_command(tmp_path / "job", "sih-sandbox-test")

    assert command[:3] == ["docker", "run", "--rm"]
    assert "--pull=never" in command
    assert "--network=none" in command
    assert "--read-only" in command
    assert "--cap-drop=ALL" in command
    assert "--security-opt=no-new-privileges=true" in command
    assert "--pids-limit=64" in command
    assert "--memory=256m" in command
    assert "--memory-swap=256m" in command
    assert "--cpus=0.5" in command
    assert "--user=10001:10001" in command
    assert any(argument.endswith("dst=/workspace,readonly") for argument in command)
    assert command[-1] == "sih-python-sandbox:local"


def test_sandbox_returns_bounded_result_and_removes_unique_job_directory(tmp_path: Path) -> None:
    received: list[tuple[list[str], str]] = []

    def fake_runner(command: list[str], name: str) -> CommandOutcome:
        received.append((command, name))
        return CommandOutcome(exit_code=0, stdout="answer=12\n", stderr="")

    sandbox = DockerPythonSandbox(settings_for(tmp_path), command_runner=fake_runner)
    result = sandbox.execute("print('answer=12')")

    assert result.status == "completed"
    assert result.exit_code == 0
    assert result.stdout == "answer=12\n"
    assert received[0][0][0:2] == ["docker", "run"]
    assert list((tmp_path / "sandbox_jobs").iterdir()) == []


@pytest.mark.parametrize(
    ("outcome", "expected_status"),
    [
        (CommandOutcome(exit_code=137, stdout="", stderr="", timed_out=True), "timed_out"),
        (
            CommandOutcome(
                exit_code=137,
                stdout="partial",
                stderr="",
                output_limited=True,
                stdout_truncated=True,
            ),
            "output_limited",
        ),
        (CommandOutcome(exit_code=1, stdout="", stderr="NameError"), "failed"),
    ],
)
def test_sandbox_reports_timeout_output_and_code_failure(tmp_path: Path, outcome: CommandOutcome, expected_status: str) -> None:
    sandbox = DockerPythonSandbox(settings_for(tmp_path), command_runner=lambda *_: outcome)

    result = sandbox.execute("print('test')")

    assert result.status == expected_status


def test_sandbox_reports_missing_local_image_without_host_fallback(tmp_path: Path) -> None:
    sandbox = DockerPythonSandbox(
        settings_for(tmp_path),
        command_runner=lambda *_: CommandOutcome(exit_code=125, stdout="", stderr="image missing"),
    )

    with pytest.raises(DockerSandboxUnavailableError):
        sandbox.execute("print('must not execute on host')")


def test_python_tool_validates_and_records_only_safe_input_summary(tmp_path: Path) -> None:
    result = PythonSandboxResult(
        execution_id="execution-1",
        status="completed",
        exit_code=0,
        stdout="12\n",
        stderr="",
        stdout_truncated=False,
        stderr_truncated=False,
        duration_ms=4.0,
    )

    class FakeSandbox:
        def execute(self, _: str) -> PythonSandboxResult:
            return result

    tool = PythonSandboxTool(FakeSandbox())  # type: ignore[arg-type]
    invocation = tool.invoke({"code": "print(12)"})

    assert invocation.name == "run_python"
    assert invocation.output == result
    assert "print(12)" not in invocation.input_summary
    with pytest.raises(ToolInputValidationError):
        tool.invoke({"code": "  "})


async def post_json(app: object, path: str, payload: dict[str, object]) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(path, json=payload)


def test_sandbox_endpoint_returns_container_result_and_rejects_blank_code() -> None:
    class FakeSandbox:
        def execute(self, _: str) -> PythonSandboxResult:
            return PythonSandboxResult(
                execution_id="execution-1",
                status="completed",
                exit_code=0,
                stdout="12\n",
                stderr="",
                stdout_truncated=False,
                stderr_truncated=False,
                duration_ms=4.0,
            )

    app = create_app()
    app.dependency_overrides[get_sandbox_service] = lambda: FakeSandbox()

    response = asyncio.run(post_json(app, "/api/v1/sandbox/python", {"code": "print(12)"}))
    assert response.status_code == 200
    assert response.json()["stdout"] == "12\n"

    invalid_response = asyncio.run(post_json(app, "/api/v1/sandbox/python", {"code": "  "}))
    assert invalid_response.status_code == 422
