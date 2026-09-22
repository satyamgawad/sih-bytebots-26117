"""Phase 10 tests for deterministic, local-only model role routing."""

import asyncio

import httpx
import pytest

from app.api.dependencies import get_model_router
from app.core.config import Settings
from app.main import create_app
from app.model_router.service import LocalModelRouter, ModelTask


def test_router_maps_each_supported_task_to_one_explicit_local_role(tmp_path) -> None:
    settings = Settings(
        data_dir=tmp_path,
        ollama_chat_model="local-general",
        ollama_embedding_model="local-embed",
        ollama_vision_model="local-vision",
        ollama_coding_model="local-coder",
    )

    router = LocalModelRouter(settings)

    assert router.resolve(ModelTask.CHAT).model == "local-general"
    assert router.resolve(ModelTask.RAG_ANSWER).model == "local-general"
    assert router.resolve(ModelTask.EMBEDDING).model == "local-embed"
    assert router.resolve(ModelTask.OCR).model == "local-vision"
    assert router.resolve(ModelTask.VISION_ANALYSIS).model == "local-vision"
    assert router.resolve(ModelTask.CODE_GENERATION).model == "local-coder"
    assert [route.task for route in router.list_routes()] == list(ModelTask)


def test_local_only_mode_rejects_cloud_coding_model() -> None:
    settings = Settings(local_only_mode=True, ollama_coding_model="glm-5.2:cloud")

    with pytest.raises(ValueError, match="OLLAMA_CODING_MODEL"):
        settings.validate_sovereignty_mode()


def test_routes_endpoint_reports_configured_models_without_contacting_ollama(tmp_path) -> None:
    async def get_routes() -> httpx.Response:
        settings = Settings(data_dir=tmp_path, ollama_coding_model="local-coder")
        app = create_app()
        app.dependency_overrides[get_model_router] = lambda: LocalModelRouter(settings)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get("/api/v1/models/routes")

    response = asyncio.run(get_routes())

    assert response.status_code == 200
    routes = {item["task"]: item for item in response.json()}
    assert routes["embedding"]["capability"] == "embedding"
    assert routes["code_generation"]["model"] == "local-coder"
    assert routes["vision_analysis"]["inference_location"] == "local_ollama"
