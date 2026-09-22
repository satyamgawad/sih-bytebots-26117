"""Run untrusted Python only in a short-lived, hardened Docker container."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from time import monotonic, sleep
from dataclasses import dataclass
from threading import Lock, Thread
from typing import Callable
from uuid import uuid4

from app.core.config import Settings
from app.sandbox.models import PythonSandboxResult


class SandboxError(RuntimeError):
    """Base error when the local Docker sandbox cannot be started safely."""


class DockerSandboxUnavailableError(SandboxError):
    """Raised when Docker or the pre-built sandbox image is unavailable."""


@dataclass(frozen=True)
class CommandOutcome:
    """Bounded process results collected from the Docker CLI."""

    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool = False
    output_limited: bool = False
    stdout_truncated: bool = False
    stderr_truncated: bool = False


CommandRunner = Callable[[list[str], str], CommandOutcome]


class DockerPythonSandbox:
    """Create a one-file, read-only Docker workload with no network access."""

    def __init__(self, settings: Settings, command_runner: CommandRunner | None = None) -> None:
        self.settings = settings
        self._command_runner = command_runner or self._run_docker_command

    def execute(self, code: str) -> PythonSandboxResult:
        """Write code into an isolated temporary directory and run it in Docker only."""
        if not code.strip():
            raise SandboxError("Python code must contain text.")
        if len(code) > self.settings.sandbox_max_code_chars:
            raise SandboxError("Python code exceeds the configured sandbox limit.")

        jobs_dir = self.settings.data_dir / "sandbox_jobs"
        jobs_dir.mkdir(parents=True, exist_ok=True)
        job_dir = Path(tempfile.mkdtemp(prefix="job-", dir=jobs_dir))
        code_path = job_dir / "main.py"
        execution_id = str(uuid4())
        container_name = f"sih-sandbox-{execution_id.replace('-', '')}"
        try:
            code_path.write_text(code, encoding="utf-8")
            os.chmod(code_path, 0o444)
            os.chmod(job_dir, 0o755)
            command = self.build_command(job_dir, container_name)
            started_at = monotonic()
            outcome = self._command_runner(command, container_name)
            duration_ms = round((monotonic() - started_at) * 1000, 2)
        finally:
            # This is a unique service-created job directory, never a user supplied path.
            shutil.rmtree(job_dir, ignore_errors=True)

        if outcome.exit_code == 125 and not outcome.timed_out and not outcome.output_limited:
            raise DockerSandboxUnavailableError(
                "The local Docker sandbox image is unavailable. Build the local sandbox image first."
            )
        if outcome.timed_out:
            status = "timed_out"
        elif outcome.output_limited:
            status = "output_limited"
        elif outcome.exit_code == 0:
            status = "completed"
        else:
            status = "failed"
        return PythonSandboxResult(
            execution_id=execution_id,
            status=status,
            exit_code=outcome.exit_code,
            stdout=outcome.stdout,
            stderr=outcome.stderr,
            stdout_truncated=outcome.stdout_truncated,
            stderr_truncated=outcome.stderr_truncated,
            duration_ms=duration_ms,
        )

    def build_command(self, job_dir: Path, container_name: str) -> list[str]:
        """Return an argument-only Docker command with the full security profile."""
        return [
            "docker",
            "run",
            "--rm",
            f"--name={container_name}",
            "--pull=never",
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges=true",
            "--pids-limit=" + str(self.settings.sandbox_pids_limit),
            "--memory=" + str(self.settings.sandbox_memory_mb) + "m",
            "--memory-swap=" + str(self.settings.sandbox_memory_mb) + "m",
            "--cpus=" + str(self.settings.sandbox_cpu_limit),
            "--ulimit=nofile=64:64",
            "--tmpfs=/tmp:rw,noexec,nosuid,size=16m",
            "--user=10001:10001",
            "--workdir=/workspace",
            "--env=PYTHONDONTWRITEBYTECODE=1",
            f"--mount=type=bind,src={job_dir.resolve()},dst=/workspace,readonly",
            self.settings.sandbox_image,
        ]

    def _run_docker_command(self, command: list[str], container_name: str) -> CommandOutcome:
        """Drain output with size limits and force-remove a timed-out container."""
        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except FileNotFoundError as error:
            raise DockerSandboxUnavailableError("Docker is not installed or not on PATH.") from error
        except OSError as error:
            raise DockerSandboxUnavailableError("The local Docker sandbox could not be started.") from error

        stdout, stderr = bytearray(), bytearray()
        stdout_truncated = False
        stderr_truncated = False
        output_limited = False
        lock = Lock()

        def drain(stream: object, target: bytearray, stream_name: str) -> None:
            nonlocal stdout_truncated, stderr_truncated, output_limited
            assert hasattr(stream, "read")
            while chunk := stream.read(4096):  # type: ignore[union-attr]
                with lock:
                    remaining = self.settings.sandbox_max_output_bytes - len(target)
                    if remaining > 0:
                        target.extend(chunk[:remaining])
                    if len(chunk) > remaining:
                        output_limited = True
                        if stream_name == "stdout":
                            stdout_truncated = True
                        else:
                            stderr_truncated = True

        assert process.stdout is not None and process.stderr is not None
        stdout_thread = Thread(target=drain, args=(process.stdout, stdout, "stdout"), daemon=True)
        stderr_thread = Thread(target=drain, args=(process.stderr, stderr, "stderr"), daemon=True)
        stdout_thread.start()
        stderr_thread.start()

        deadline = monotonic() + self.settings.sandbox_timeout_seconds
        timed_out = False
        while process.poll() is None:
            if output_limited:
                self._force_remove_container(container_name)
                break
            if monotonic() >= deadline:
                timed_out = True
                self._force_remove_container(container_name)
                break
            sleep(0.02)

        try:
            exit_code = process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            exit_code = process.wait(timeout=2)
        stdout_thread.join(timeout=1)
        stderr_thread.join(timeout=1)
        return CommandOutcome(
            exit_code=exit_code,
            stdout=stdout.decode("utf-8", errors="replace"),
            stderr=stderr.decode("utf-8", errors="replace"),
            timed_out=timed_out,
            output_limited=output_limited,
            stdout_truncated=stdout_truncated,
            stderr_truncated=stderr_truncated,
        )

    @staticmethod
    def _force_remove_container(container_name: str) -> None:
        """Stop only this UUID-named service-created container after an enforced limit."""
        try:
            subprocess.run(
                ["docker", "rm", "--force", container_name],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3,
                check=False,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass
