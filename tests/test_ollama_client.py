"""Safety checks for the Phase 2 local Ollama transport."""

import pytest

from app.inference.ollama import (
    LocalOllamaClient,
    NonLocalOllamaEndpointError,
    NonSovereignModelError,
)


def test_client_rejects_non_loopback_endpoint() -> None:
    with pytest.raises(NonLocalOllamaEndpointError):
        LocalOllamaClient("https://example.com")


def test_client_rejects_explicit_cloud_model() -> None:
    client = LocalOllamaClient("http://127.0.0.1:11434")

    with pytest.raises(NonSovereignModelError):
        client.generate(model="glm-5.2:cloud", prompt="hello")


def test_chat_applies_the_configured_concise_output_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    client = LocalOllamaClient("http://127.0.0.1:11434", chat_max_tokens=512)
    captured: dict[str, object] = {}

    def fake_request(path: str, payload: dict[str, object] | None = None, **_: object) -> dict[str, object]:
        captured["path"] = path
        captured["payload"] = payload
        return {"message": {"content": "Concise local answer."}}

    monkeypatch.setattr(client, "_request", fake_request)

    client.chat(model="qwen3.5:9b", messages=[{"role": "user", "content": "Summarize this."}])

    assert captured["path"] == "/api/chat"
    assert captured["payload"] == {
        "model": "qwen3.5:9b",
        "messages": [{"role": "user", "content": "Summarize this."}],
        "stream": False,
        "think": False,
        "keep_alive": "5m",
        "options": {"temperature": 0.2, "num_predict": 512},
    }
