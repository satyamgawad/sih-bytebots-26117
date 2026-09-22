"""Phase 1 checks for application setup and local-only safety defaults."""

import asyncio

import httpx
import pytest

from app.core.config import Settings
from app.api.dependencies import get_qdrant_client, get_readiness_ollama_client
from app.inference.ollama import OllamaError
from app.main import create_app
from app.rag.qdrant import QdrantUnavailableError


def test_health_endpoint_reports_declared_local_mode() -> None:
    async def request_health() -> httpx.Response:
        transport = httpx.ASGITransport(app=create_app())
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get("/api/v1/health")

    response = asyncio.run(request_health())

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["local_only_mode"] is True
    assert response.json()["cloud_model_fallback_enabled"] is False
    assert response.json()["configured_chat_model"] == "qwen3.5:9b"


def test_local_only_mode_rejects_cloud_fallback() -> None:
    settings = Settings(local_only_mode=True, allow_cloud_models=True)

    with pytest.raises(ValueError, match="ALLOW_CLOUD_MODELS"):
        settings.validate_sovereignty_mode()


def test_local_only_mode_rejects_remote_ollama_endpoint() -> None:
    settings = Settings(
        local_only_mode=True,
        ollama_base_url="https://inference.example.com",
    )

    with pytest.raises(ValueError, match="OLLAMA_BASE_URL"):
        settings.validate_sovereignty_mode()


def test_local_only_mode_rejects_cloud_chat_model() -> None:
    settings = Settings(local_only_mode=True, ollama_chat_model="glm-5.2:cloud")

    with pytest.raises(ValueError, match="OLLAMA_CHAT_MODEL"):
        settings.validate_sovereignty_mode()


def test_readiness_reports_live_local_dependencies() -> None:
    class ReadyOllama:
        def list_models(self) -> list[dict[str, str]]:
            return [
                {"name": "qwen3.5:9b"},
                {"name": "qwen3-embedding:0.6b"},
                {"name": "qwen2.5-coder:7b"},
            ]

    class ReadyQdrant:
        def probe(self) -> None:
            return None

    app = create_app()
    app.dependency_overrides[get_readiness_ollama_client] = lambda: ReadyOllama()
    app.dependency_overrides[get_qdrant_client] = lambda: ReadyQdrant()

    async def request_readiness() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get("/api/v1/readiness")

    response = asyncio.run(request_readiness())

    assert response.status_code == 200
    assert response.json()["status"] == "ready"
    assert response.json()["services"]["ollama"]["status"] == "ready"
    assert response.json()["services"]["qdrant"]["status"] == "ready"


def test_readiness_explains_unavailable_local_dependencies() -> None:
    class OfflineOllama:
        def list_models(self) -> list[dict[str, str]]:
            raise OllamaError("offline")

    class OfflineQdrant:
        def probe(self) -> None:
            raise QdrantUnavailableError("offline")

    app = create_app()
    app.dependency_overrides[get_readiness_ollama_client] = lambda: OfflineOllama()
    app.dependency_overrides[get_qdrant_client] = lambda: OfflineQdrant()

    async def request_readiness() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get("/api/v1/readiness")

    response = asyncio.run(request_readiness())

    assert response.status_code == 200
    assert response.json()["status"] == "degraded"
    assert response.json()["services"]["ollama"]["status"] == "unavailable"
    assert "docker compose up -d qdrant" in response.json()["services"]["qdrant"]["detail"]
