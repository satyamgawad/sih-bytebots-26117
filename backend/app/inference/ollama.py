"""Minimal, local-only client for the Ollama HTTP API.

This client intentionally does not route tasks or select model roles. Those
decisions belong to the model-router phase. It only provides a safe transport
to the local Ollama daemon for diagnostics and the later basic-chat phase.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from time import perf_counter
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from app.audit.service import LocalAuditService


class OllamaError(RuntimeError):
    """Raised when a local Ollama request cannot be completed safely."""


class NonLocalOllamaEndpointError(OllamaError):
    """Raised when an inference endpoint would leave the local machine."""


class NonSovereignModelError(OllamaError):
    """Raised when an explicitly cloud-backed Ollama model is requested."""


class LocalOllamaClient:
    """A deliberately narrow Ollama client restricted to loopback endpoints."""

    _LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}

    def __init__(
        self,
        base_url: str,
        timeout_seconds: int = 120,
        audit_service: LocalAuditService | None = None,
        chat_max_tokens: int | None = None,
    ) -> None:
        self.base_url = self._validate_base_url(base_url)
        self.timeout_seconds = timeout_seconds
        self.audit_service = audit_service
        self.chat_max_tokens = chat_max_tokens

    @classmethod
    def _validate_base_url(cls, base_url: str) -> str:
        parsed = urlparse(base_url)
        if (
            parsed.scheme != "http"
            or parsed.hostname not in cls._LOCAL_HOSTS
            or parsed.username
            or parsed.password
        ):
            raise NonLocalOllamaEndpointError(
                "Ollama inference must use an unauthenticated HTTP loopback endpoint."
            )
        return base_url.rstrip("/")

    @staticmethod
    def _validate_model_name(model: str) -> None:
        if not model.strip():
            raise OllamaError("A model name is required.")
        if model.lower().endswith(":cloud"):
            raise NonSovereignModelError(
                f"{model!r} is marked as cloud-backed and is forbidden in sovereign mode."
            )

    def list_models(self) -> list[dict[str, Any]]:
        """Return metadata for models reported by the local daemon."""
        response = self._request("/api/tags", method="GET")
        models = response.get("models", [])
        if not isinstance(models, list):
            raise OllamaError("Ollama returned an invalid model list.")
        return models

    def show_model(self, model: str) -> dict[str, Any]:
        """Return server-reported details for one local model."""
        self._validate_model_name(model)
        return self._request("/api/show", {"name": model}, model=model)

    def generate(
        self,
        *,
        model: str,
        prompt: str,
        image_path: Path | None = None,
        think: bool | None = None,
        keep_alive: str = "0",
        num_ctx: int | None = None,
    ) -> dict[str, Any]:
        """Make one non-streaming local generation request.

        ``keep_alive='0'`` is the diagnostic default so evaluation does not keep a
        large model resident in memory on the 16 GB development machine.
        """
        self._validate_model_name(model)
        if not prompt.strip():
            raise OllamaError("A prompt is required.")

        options: dict[str, Any] = {"temperature": 0}
        if num_ctx is not None:
            options["num_ctx"] = num_ctx
        payload: dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "keep_alive": keep_alive,
            "options": options,
        }
        if think is not None:
            payload["think"] = think
        if image_path is not None:
            if not image_path.is_file():
                raise OllamaError(f"Image file does not exist: {image_path}")
            payload["images"] = [base64.b64encode(image_path.read_bytes()).decode("ascii")]

        return self._request("/api/generate", payload, model=model)

    def chat(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        think: bool = False,
        keep_alive: str = "5m",
    ) -> dict[str, Any]:
        """Send a validated conversation to one explicitly selected local model."""
        self._validate_model_name(model)
        if not messages:
            raise OllamaError("At least one chat message is required.")

        allowed_roles = {"system", "user", "assistant"}
        for message in messages:
            if message.get("role") not in allowed_roles or not message.get("content", "").strip():
                raise OllamaError("Chat messages require an allowed role and non-empty content.")

        options: dict[str, Any] = {"temperature": 0.2}
        if self.chat_max_tokens is not None:
            options["num_predict"] = self.chat_max_tokens
        response = self._request(
            "/api/chat",
            {
                "model": model,
                "messages": messages,
                "stream": False,
                "think": think,
                "keep_alive": keep_alive,
                "options": options,
            },
            model=model,
        )
        message = response.get("message")
        if not isinstance(message, dict) or not isinstance(message.get("content"), str):
            raise OllamaError("Ollama returned a chat response without message content.")
        return response

    def stream_chat(self, *, model: str, messages: list[dict[str, str]], keep_alive: str = "5m"):
        """Yield visible answer tokens from the loopback Ollama stream."""
        self._validate_model_name(model)
        if not messages or any(m.get("role") not in {"system", "user", "assistant"} or not m.get("content", "").strip() for m in messages):
            raise OllamaError("Chat messages require an allowed role and non-empty content.")
        payload = {"model": model, "messages": messages, "stream": True, "think": False,
                   "keep_alive": keep_alive, "options": {"temperature": 0.2, "num_predict": self.chat_max_tokens or 512}}
        request = Request(f"{self.base_url}/api/chat", data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
        started_at = perf_counter()
        status = "failed"
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                for line in response:
                    if not line.strip():
                        continue
                    item = json.loads(line)
                    if item.get("error"):
                        raise OllamaError(str(item["error"]))
                    token = item.get("message", {}).get("content", "")
                    if token:
                        yield token
                    if item.get("done"):
                        status = "completed"
                        return
                raise OllamaError("The local model stream ended before completion. Please retry.")
        except (URLError, TimeoutError, OSError, json.JSONDecodeError) as error:
            raise OllamaError("Local model streaming failed. Check Ollama and retry.") from error
        finally:
            self._record_outbound("/api/chat", "POST", model, status, started_at)

    def embed(
        self,
        *,
        model: str,
        inputs: list[str],
        keep_alive: str = "0",
    ) -> list[list[float]]:
        """Embed text through the local Ollama endpoint for local vector retrieval."""
        self._validate_model_name(model)
        if not inputs or any(not item.strip() for item in inputs):
            raise OllamaError("Embedding input must contain at least one non-empty text value.")

        response = self._request(
            "/api/embed",
            {
                "model": model,
                "input": inputs,
                "keep_alive": keep_alive,
            },
            model=model,
        )
        embeddings = response.get("embeddings")
        if not isinstance(embeddings, list) or len(embeddings) != len(inputs):
            raise OllamaError("Ollama returned invalid embeddings.")
        try:
            vectors = [[float(value) for value in vector] for vector in embeddings]
        except (TypeError, ValueError) as error:
            raise OllamaError("Ollama returned a malformed embedding vector.") from error
        if not vectors or not vectors[0] or any(len(vector) != len(vectors[0]) for vector in vectors):
            raise OllamaError("Ollama returned inconsistent embedding dimensions.")
        return vectors

    def _request(
        self,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        method: str = "POST",
        model: str | None = None,
    ) -> dict[str, Any]:
        started_at = perf_counter()
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = Request(
            f"{self.base_url}{path}",
            data=body,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                data = json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            detail = ""
            try:
                error_body = json.loads(error.read().decode("utf-8"))
                if isinstance(error_body, dict) and isinstance(error_body.get("error"), str):
                    detail = f" {error_body['error']}"
            except (UnicodeDecodeError, json.JSONDecodeError):
                pass
            self._record_outbound(path, method, model, "failed", started_at)
            raise OllamaError(f"Ollama returned HTTP {error.code} for {path}.{detail}") from error
        except (URLError, TimeoutError) as error:
            self._record_outbound(path, method, model, "failed", started_at)
            raise OllamaError("Unable to reach the local Ollama service.") from error
        except json.JSONDecodeError as error:
            self._record_outbound(path, method, model, "failed", started_at)
            raise OllamaError("Ollama returned malformed JSON.") from error
        if not isinstance(data, dict):
            self._record_outbound(path, method, model, "failed", started_at)
            raise OllamaError("Ollama returned an invalid response object.")
        self._record_outbound(path, method, model, "completed", started_at)
        return data

    def _record_outbound(
        self,
        path: str,
        method: str,
        model: str | None,
        status: str,
        started_at: float,
    ) -> None:
        """Record transport metadata only; prompts, embeddings, images, and replies stay out."""
        if self.audit_service is None:
            return
        try:
            self.audit_service.record(
                category="outbound_request",
                component="ollama",
                operation=f"{method} {path.split('?', maxsplit=1)[0]}",
                status="completed" if status == "completed" else "failed",
                inference_location="local_ollama",
                model=model,
                duration_ms=round((perf_counter() - started_at) * 1000, 2),
                details={"destination_scope": "loopback"},
            )
        except (OSError, ValueError):
            # Observability must not break an otherwise valid local inference call.
            return
