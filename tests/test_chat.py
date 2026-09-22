"""API checks for Phase 3 basic local chat, using no live model."""

import asyncio

import httpx

from app.api.dependencies import get_model_router, get_ollama_client
from app.inference.ollama import OllamaError
from app.main import create_app
from app.model_router.service import LocalModelRouter
from app.core.config import Settings


class FakeOllamaClient:
    """Captures requests so API behavior can be tested without model inference."""

    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def chat(self, **kwargs: object) -> dict[str, object]:
        self.calls.append(kwargs)
        return {
            "model": "qwen3.5:9b",
            "message": {"role": "assistant", "content": "A relief valve limits pressure."},
            "total_duration": 1_250_000,
            "eval_count": 8,
        }


async def post_json(app: object, path: str, payload: dict[str, object]) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(path, json=payload)


def test_chat_returns_a_local_model_reply() -> None:
    app = create_app()
    fake_client = FakeOllamaClient()
    app.dependency_overrides[get_ollama_client] = lambda: fake_client
    app.dependency_overrides[get_model_router] = lambda: LocalModelRouter(
        Settings(ollama_chat_model="router-selected-chat")
    )

    response = asyncio.run(
        post_json(app, "/api/v1/chat", {"messages": [{"role": "user", "content": "What is a relief valve?"}]})
    )

    assert response.status_code == 200
    body = response.json()
    assert body["reply"] == "A relief valve limits pressure."
    assert body["model"] == "qwen3.5:9b"
    assert body["inference_location"] == "local_ollama"
    assert body["total_duration_ms"] == 1.25
    assert fake_client.calls[0]["messages"][0]["role"] == "system"  # type: ignore[index]
    assert fake_client.calls[0]["messages"][-1]["content"] == "What is a relief valve?"  # type: ignore[index]
    assert fake_client.calls[0]["model"] == "router-selected-chat"


def test_chat_requires_the_last_message_to_be_from_user() -> None:
    app = create_app()

    response = asyncio.run(
        post_json(app, "/api/v1/chat", {"messages": [{"role": "assistant", "content": "Previous reply"}]})
    )

    assert response.status_code == 422


def test_chat_returns_clear_error_when_local_model_is_unavailable() -> None:
    class UnavailableOllamaClient:
        def chat(self, **_: object) -> dict[str, object]:
            raise OllamaError("connection refused")

    app = create_app()
    app.dependency_overrides[get_ollama_client] = UnavailableOllamaClient

    response = asyncio.run(
        post_json(app, "/api/v1/chat", {"messages": [{"role": "user", "content": "Hello"}]})
    )

    assert response.status_code == 503
    assert "configured local Ollama model is unavailable" in response.json()["detail"]
