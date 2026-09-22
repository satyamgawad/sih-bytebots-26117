"""FastAPI application entry point for the Sovereign AI Workbench."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import (
    agent,
    assistant,
    audit,
    chat,
    deliverables,
    documents,
    knowledge_base,
    models,
    sandbox,
    system,
    tools,
)
from app.core.config import get_settings


def create_app() -> FastAPI:
    """Build the application without initializing future AI services prematurely."""
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="Local-first backend scaffold. AI services are added incrementally.",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "Authorization", "X-Request-ID"],
    )
    app.include_router(system.router, prefix="/api/v1")
    app.include_router(audit.router, prefix="/api/v1")
    app.include_router(chat.router, prefix="/api/v1")
    app.include_router(documents.router, prefix="/api/v1")
    app.include_router(deliverables.router, prefix="/api/v1")
    app.include_router(knowledge_base.router, prefix="/api/v1")
    app.include_router(models.router, prefix="/api/v1")
    app.include_router(agent.router, prefix="/api/v1")
    app.include_router(assistant.router, prefix="/api/v1")
    app.include_router(tools.router, prefix="/api/v1")
    app.include_router(sandbox.router, prefix="/api/v1")
    return app


app = create_app()
