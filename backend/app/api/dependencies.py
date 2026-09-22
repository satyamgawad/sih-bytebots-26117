"""Shared FastAPI dependencies for local infrastructure clients."""

from fastapi import Depends

from app.agent.service import LocalDocumentAgent
from app.audit.service import LocalAuditService
from app.core.config import Settings, get_settings
from app.data_analysis.service import LocalSpreadsheetAnalysisService
from app.deliverables.service import LocalDeliverableService
from app.documents.service import DocumentIngestionService
from app.inference.ollama import LocalOllamaClient
from app.model_router.service import LocalModelRouter, ModelTask
from app.documents.repository import DocumentRepository
from app.rag.qdrant import LocalQdrantClient
from app.rag.service import LocalRagService
from app.tools.knowledge_search import KnowledgeSearchTool
from app.tools.document_page_vision import DocumentPageVisionTool
from app.tools.inspection_package import GenerateInspectionPackageTool
from app.tools.python_sandbox import PythonSandboxTool
from app.tools.registry import ToolRegistry
from app.tools.spreadsheet_analysis import SpreadsheetAnalysisTool
from app.sandbox.service import DockerPythonSandbox
from app.vision.macos_document import MacOSPdfPageRenderer
from app.vision.service import LocalDocumentVisionService, LocalOcrService


def get_ollama_client(settings: Settings = Depends(get_settings)) -> LocalOllamaClient:
    """Create the local-only inference client for an individual API request."""
    return LocalOllamaClient(
        base_url=settings.ollama_base_url,
        timeout_seconds=settings.ollama_timeout_seconds,
        audit_service=LocalAuditService(settings.data_dir),
        chat_max_tokens=settings.ollama_chat_max_tokens,
    )


def get_readiness_ollama_client(settings: Settings = Depends(get_settings)) -> LocalOllamaClient:
    """Use a short timeout for UI readiness checks, never for inference requests."""
    return LocalOllamaClient(
        base_url=settings.ollama_base_url,
        timeout_seconds=min(5, settings.ollama_timeout_seconds),
        audit_service=LocalAuditService(settings.data_dir),
    )


def get_audit_service(settings: Settings = Depends(get_settings)) -> LocalAuditService:
    """Provide the local append-only, content-minimising audit ledger."""
    return LocalAuditService(settings.data_dir)


def get_model_router(settings: Settings = Depends(get_settings)) -> LocalModelRouter:
    """Provide deterministic task routing from the validated local configuration."""
    return LocalModelRouter(settings)


def get_qdrant_client(settings: Settings = Depends(get_settings)) -> LocalQdrantClient:
    """Create the loopback-only Qdrant client for a single diagnostic request."""
    return LocalQdrantClient(
        settings.qdrant_base_url,
        timeout_seconds=5,
        audit_service=LocalAuditService(settings.data_dir),
    )


def get_document_service(
    settings: Settings = Depends(get_settings),
) -> DocumentIngestionService:
    """Create a local document service scoped to the configured data directory."""
    return DocumentIngestionService(
        data_dir=settings.data_dir,
        max_upload_size_mb=settings.max_upload_size_mb,
    )


def get_deliverable_service(
    settings: Settings = Depends(get_settings),
) -> LocalDeliverableService:
    """Provide the local office-file service under the configured data directory."""
    return LocalDeliverableService(settings.data_dir)


def get_rag_service(
    settings: Settings = Depends(get_settings),
    model_router: LocalModelRouter = Depends(get_model_router),
) -> LocalRagService:
    """Build the local RAG service without initializing cloud or remote providers."""
    repository = DocumentRepository(settings.data_dir)
    repository.initialize()
    return LocalRagService(
        settings=settings,
        repository=repository,
        ollama=LocalOllamaClient(
            base_url=settings.ollama_base_url,
            timeout_seconds=settings.ollama_timeout_seconds,
            audit_service=LocalAuditService(settings.data_dir),
            chat_max_tokens=settings.ollama_chat_max_tokens,
        ),
        qdrant=LocalQdrantClient(
            settings.qdrant_base_url,
            audit_service=LocalAuditService(settings.data_dir),
        ),
        model_router=model_router,
    )


def get_sandbox_service(settings: Settings = Depends(get_settings)) -> DockerPythonSandbox:
    """Provide the Docker-only sandbox without a host-Python fallback."""
    return DockerPythonSandbox(settings)


def get_document_processor(settings: Settings = Depends(get_settings)) -> MacOSPdfPageRenderer:
    """Create the host-local PDF page processor; availability is checked on use."""
    return MacOSPdfPageRenderer(
        helper_path=settings.ocr_helper_path,
        timeout_seconds=settings.ocr_timeout_seconds,
        max_page_image_bytes=settings.vision_max_page_image_bytes,
    )


def get_ocr_service(
    settings: Settings = Depends(get_settings),
    processor: MacOSPdfPageRenderer = Depends(get_document_processor),
    model_router: LocalModelRouter = Depends(get_model_router),
) -> LocalOcrService:
    """Provide OCR that uses only the local macOS Vision helper."""
    repository = DocumentRepository(settings.data_dir)
    repository.initialize()
    return LocalOcrService(
        data_dir=settings.data_dir,
        repository=repository,
        processor=processor,
        ollama=LocalOllamaClient(
            base_url=settings.ollama_base_url,
            timeout_seconds=settings.ollama_timeout_seconds,
            audit_service=LocalAuditService(settings.data_dir),
        ),
        model_route=model_router.resolve(ModelTask.OCR),
        max_characters_per_page=settings.ocr_max_characters_per_page,
        context_tokens=settings.ollama_vision_context_tokens,
    )


def get_document_vision_service(
    settings: Settings = Depends(get_settings),
    processor: MacOSPdfPageRenderer = Depends(get_document_processor),
    model_router: LocalModelRouter = Depends(get_model_router),
) -> LocalDocumentVisionService:
    """Provide one-page local vision analysis without persistent raster copies."""
    repository = DocumentRepository(settings.data_dir)
    repository.initialize()
    return LocalDocumentVisionService(
        data_dir=settings.data_dir,
        repository=repository,
        processor=processor,
        ollama=LocalOllamaClient(
            base_url=settings.ollama_base_url,
            timeout_seconds=settings.ollama_timeout_seconds,
            audit_service=LocalAuditService(settings.data_dir),
        ),
        model_route=model_router.resolve(ModelTask.VISION_ANALYSIS),
        max_question_chars=settings.vision_max_question_chars,
        context_tokens=settings.ollama_vision_context_tokens,
    )


def get_tool_registry(
    settings: Settings = Depends(get_settings),
    rag_service: LocalRagService = Depends(get_rag_service),
    sandbox: DockerPythonSandbox = Depends(get_sandbox_service),
    vision_service: LocalDocumentVisionService = Depends(get_document_vision_service),
    deliverable_service: LocalDeliverableService = Depends(get_deliverable_service),
    audit_service: LocalAuditService = Depends(get_audit_service),
) -> ToolRegistry:
    """Register only tools that are fully implemented and local at this phase."""
    return ToolRegistry(
        [
            KnowledgeSearchTool(rag_service),
            PythonSandboxTool(sandbox),
            DocumentPageVisionTool(vision_service),
            GenerateInspectionPackageTool(deliverable_service),
            SpreadsheetAnalysisTool(LocalSpreadsheetAnalysisService(settings.data_dir)),
        ],
        audit_service=audit_service,
    )


def get_agent_service(
    rag_service: LocalRagService = Depends(get_rag_service),
    tool_registry: ToolRegistry = Depends(get_tool_registry),
    document_service: DocumentIngestionService = Depends(get_document_service),
) -> LocalDocumentAgent:
    """Provide the bounded agent with its local RAG, tool registry, and file metadata."""
    return LocalDocumentAgent(rag_service, tool_registry, document_service)
