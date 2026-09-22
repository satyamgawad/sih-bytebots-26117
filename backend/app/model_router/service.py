"""Deterministic task-to-model routing for the local workbench."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Literal

from app.core.config import Settings


class ModelTask(str, Enum):
    """Tasks with an intentionally configured local model role."""

    CHAT = "chat"
    RAG_ANSWER = "rag_answer"
    EMBEDDING = "embedding"
    OCR = "ocr"
    VISION_ANALYSIS = "vision_analysis"
    CODE_GENERATION = "code_generation"


@dataclass(frozen=True)
class ModelRoute:
    """One inspectable local model assignment; no dynamic fallback is implied."""

    task: ModelTask
    model: str
    keep_alive: str
    capability: Literal["text", "embedding", "vision", "code"]
    description: str
    inference_location: Literal["local_ollama"] = "local_ollama"


class LocalModelRouter:
    """Map supported tasks to configured local models without calling an LLM."""

    def __init__(self, settings: Settings) -> None:
        self._routes = {
            ModelTask.CHAT: ModelRoute(
                task=ModelTask.CHAT,
                model=settings.ollama_chat_model,
                keep_alive=settings.ollama_chat_keep_alive,
                capability="text",
                description="Direct local conversational responses.",
            ),
            ModelTask.RAG_ANSWER: ModelRoute(
                task=ModelTask.RAG_ANSWER,
                model=settings.ollama_chat_model,
                keep_alive=settings.ollama_chat_keep_alive,
                capability="text",
                description="Evidence-bound answers over retrieved local chunks.",
            ),
            ModelTask.EMBEDDING: ModelRoute(
                task=ModelTask.EMBEDDING,
                model=settings.ollama_embedding_model,
                keep_alive=settings.ollama_embedding_keep_alive,
                capability="embedding",
                description="Local vector embeddings for document indexing and retrieval.",
            ),
            ModelTask.OCR: ModelRoute(
                task=ModelTask.OCR,
                model=settings.ollama_vision_model,
                keep_alive=settings.ollama_vision_keep_alive,
                capability="vision",
                description="Local transcription of a temporary rendered PDF page.",
            ),
            ModelTask.VISION_ANALYSIS: ModelRoute(
                task=ModelTask.VISION_ANALYSIS,
                model=settings.ollama_vision_model,
                keep_alive=settings.ollama_vision_keep_alive,
                capability="vision",
                description="Question answering over one temporary rendered PDF page.",
            ),
            ModelTask.CODE_GENERATION: ModelRoute(
                task=ModelTask.CODE_GENERATION,
                model=settings.ollama_coding_model,
                keep_alive=settings.ollama_coding_keep_alive,
                capability="code",
                description="Future local code-generation tasks; generated code remains untrusted.",
            ),
        }
        for route in self._routes.values():
            if not route.model.strip() or route.model.lower().endswith(":cloud"):
                raise ValueError(f"The {route.task.value} route must name an approved local model.")

    def resolve(self, task: ModelTask) -> ModelRoute:
        """Return the one configured role for a known task; there is no fallback list."""
        return self._routes[task]

    def list_routes(self) -> list[ModelRoute]:
        """Expose a stable inventory for the UI, API, and SIH review."""
        return [self._routes[task] for task in ModelTask]
