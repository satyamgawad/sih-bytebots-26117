"""Environment-based configuration for the local-first application."""

from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables or a local .env file."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Sovereign AI Workbench"
    environment: str = "development"
    local_only_mode: bool = True
    allow_cloud_models: bool = False
    cors_origins: str = "http://localhost:5173"
    data_dir: Path = Path("data")
    max_upload_size_mb: int = 50
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_timeout_seconds: int = 120
    ollama_chat_model: str = "qwen3.5:9b"
    ollama_chat_keep_alive: str = "15m"
    ollama_chat_max_tokens: int = 512
    ollama_embedding_model: str = "qwen3-embedding:0.6b"
    ollama_embedding_keep_alive: str = "0"
    ollama_vision_model: str = "qwen3.5:9b"
    ollama_vision_keep_alive: str = "0"
    ollama_vision_context_tokens: int = 8_192
    ollama_coding_model: str = "qwen2.5-coder:7b"
    ollama_coding_keep_alive: str = "0"
    qdrant_base_url: str = "http://127.0.0.1:6333"
    qdrant_collection: str = "workbench_document_chunks"
    rag_min_score: float = 0.35
    sandbox_image: str = "sih-python-sandbox:local"
    sandbox_timeout_seconds: int = 10
    sandbox_memory_mb: int = 256
    sandbox_cpu_limit: float = 0.5
    sandbox_pids_limit: int = 64
    sandbox_max_code_chars: int = 20_000
    sandbox_max_output_bytes: int = 16_000
    ocr_helper_path: Path = Path("data/ocr/macos_document_helper")
    ocr_timeout_seconds: int = 60
    ocr_max_characters_per_page: int = 100_000
    vision_max_question_chars: int = 2_000
    vision_max_page_image_bytes: int = 15 * 1024 * 1024

    @property
    def cors_origin_list(self) -> list[str]:
        """Convert the simple comma-separated environment value to a CORS list."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def validate_sovereignty_mode(self) -> None:
        """Prevent an accidental cloud-model fallback in local-only operation."""
        if self.local_only_mode and self.allow_cloud_models:
            raise ValueError(
                "ALLOW_CLOUD_MODELS cannot be true while LOCAL_ONLY_MODE is enabled."
            )
        endpoint = urlparse(self.ollama_base_url)
        local_hosts = {"localhost", "127.0.0.1", "::1"}
        if self.local_only_mode and (
            endpoint.scheme != "http"
            or endpoint.hostname not in local_hosts
            or endpoint.username
            or endpoint.password
        ):
            raise ValueError(
                "OLLAMA_BASE_URL must use an unauthenticated loopback HTTP endpoint "
                "while LOCAL_ONLY_MODE is enabled."
            )
        if self.local_only_mode and self.ollama_chat_model.lower().endswith(":cloud"):
            raise ValueError(
                "OLLAMA_CHAT_MODEL cannot use a cloud-backed model while "
                "LOCAL_ONLY_MODE is enabled."
            )
        if self.local_only_mode and self.ollama_embedding_model.lower().endswith(":cloud"):
            raise ValueError(
                "OLLAMA_EMBEDDING_MODEL cannot use a cloud-backed model while "
                "LOCAL_ONLY_MODE is enabled."
            )
        if self.local_only_mode and self.ollama_vision_model.lower().endswith(":cloud"):
            raise ValueError(
                "OLLAMA_VISION_MODEL cannot use a cloud-backed model while "
                "LOCAL_ONLY_MODE is enabled."
            )
        if self.local_only_mode and self.ollama_coding_model.lower().endswith(":cloud"):
            raise ValueError(
                "OLLAMA_CODING_MODEL cannot use a cloud-backed model while "
                "LOCAL_ONLY_MODE is enabled."
            )
        qdrant_endpoint = urlparse(self.qdrant_base_url)
        if self.local_only_mode and (
            qdrant_endpoint.scheme != "http"
            or qdrant_endpoint.hostname not in local_hosts
            or qdrant_endpoint.username
            or qdrant_endpoint.password
        ):
            raise ValueError(
                "QDRANT_BASE_URL must use an unauthenticated loopback HTTP endpoint "
                "while LOCAL_ONLY_MODE is enabled."
            )
        if not self.qdrant_collection.replace("_", "").replace("-", "").isalnum():
            raise ValueError("QDRANT_COLLECTION may contain only letters, numbers, hyphens, and underscores.")
        if not 0 <= self.rag_min_score <= 1:
            raise ValueError("RAG_MIN_SCORE must be between 0 and 1.")
        if not 64 <= self.ollama_chat_max_tokens <= 2_048:
            raise ValueError("OLLAMA_CHAT_MAX_TOKENS must be between 64 and 2048.")
        if not 4_096 <= self.ollama_vision_context_tokens <= 32_768:
            raise ValueError("OLLAMA_VISION_CONTEXT_TOKENS must be between 4096 and 32768.")
        if not self.sandbox_image or "/" in self.sandbox_image or "@" in self.sandbox_image:
            raise ValueError("SANDBOX_IMAGE must be a local Docker image tag without a registry path.")
        if not 1 <= self.sandbox_timeout_seconds <= 60:
            raise ValueError("SANDBOX_TIMEOUT_SECONDS must be between 1 and 60.")
        if not 64 <= self.sandbox_memory_mb <= 1_024:
            raise ValueError("SANDBOX_MEMORY_MB must be between 64 and 1024.")
        if not 0.1 <= self.sandbox_cpu_limit <= 2:
            raise ValueError("SANDBOX_CPU_LIMIT must be between 0.1 and 2.")
        if not 16 <= self.sandbox_pids_limit <= 256:
            raise ValueError("SANDBOX_PIDS_LIMIT must be between 16 and 256.")
        if not 100 <= self.sandbox_max_code_chars <= 100_000:
            raise ValueError("SANDBOX_MAX_CODE_CHARS must be between 100 and 100000.")
        if not 1_000 <= self.sandbox_max_output_bytes <= 100_000:
            raise ValueError("SANDBOX_MAX_OUTPUT_BYTES must be between 1000 and 100000.")
        if not 5 <= self.ocr_timeout_seconds <= 180:
            raise ValueError("OCR_TIMEOUT_SECONDS must be between 5 and 180.")
        if not 1_000 <= self.ocr_max_characters_per_page <= 500_000:
            raise ValueError("OCR_MAX_CHARACTERS_PER_PAGE must be between 1000 and 500000.")
        if not 100 <= self.vision_max_question_chars <= 8_000:
            raise ValueError("VISION_MAX_QUESTION_CHARS must be between 100 and 8000.")
        if not 1_000_000 <= self.vision_max_page_image_bytes <= 50 * 1024 * 1024:
            raise ValueError("VISION_MAX_PAGE_IMAGE_BYTES must be between 1 MB and 50 MB.")
        if self.max_upload_size_mb <= 0:
            raise ValueError("MAX_UPLOAD_SIZE_MB must be greater than zero.")


@lru_cache
def get_settings() -> Settings:
    """Return one validated settings object for the running process."""
    settings = Settings()
    settings.validate_sovereignty_mode()
    return settings
