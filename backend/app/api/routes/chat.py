"""Phase 3 local chat endpoint; RAG and agent orchestration are not used here."""

from __future__ import annotations

from time import perf_counter
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, model_validator

from app.api.dependencies import get_audit_service, get_model_router, get_ollama_client
from app.audit.service import LocalAuditService
from app.inference.ollama import LocalOllamaClient, OllamaError
from app.model_router.service import LocalModelRouter, ModelTask

router = APIRouter(tags=["chat"])

MAX_HISTORY_MESSAGES = 8
MAX_MESSAGE_CHARS = 8_000
LOCAL_CHAT_SYSTEM_MESSAGE = (
    "You are the local chat assistant for a confidential industrial AI workbench. "
    "Answer clearly, honestly, and concisely unless the user asks for detail. This phase has no document retrieval, tools, or "
    "agent workflow, so do not claim to have searched documents or executed actions."
)


class ChatMessage(BaseModel):
    """One user-visible conversation message accepted by the Phase 3 API."""

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)


class ChatRequest(BaseModel):
    """A bounded conversation whose final message must be from the user."""

    messages: list[ChatMessage] = Field(min_length=1, max_length=MAX_HISTORY_MESSAGES)

    @model_validator(mode="after")
    def final_message_is_user(self) -> "ChatRequest":
        if self.messages[-1].role != "user":
            raise ValueError("The final chat message must have the user role.")
        return self


class ChatResponse(BaseModel):
    """Only factual local-inference metadata is returned to the user interface."""

    request_id: str
    reply: str
    model: str
    inference_location: Literal["local_ollama"]
    total_duration_ms: float | None = None
    generated_tokens: int | None = None


@router.post("/chat", response_model=ChatResponse, status_code=status.HTTP_200_OK)
def chat(
    request: ChatRequest,
    client: LocalOllamaClient = Depends(get_ollama_client),
    model_router: LocalModelRouter = Depends(get_model_router),
    audit_service: LocalAuditService = Depends(get_audit_service),
) -> ChatResponse:
    """Run a basic conversation against the configured local Ollama model."""
    request_id = str(uuid4())
    messages = [
        {"role": "system", "content": LOCAL_CHAT_SYSTEM_MESSAGE},
        *[{"role": message.role, "content": message.content} for message in request.messages],
    ]
    started_at = perf_counter()
    route = model_router.resolve(ModelTask.CHAT)
    try:
        result = client.chat(
            model=route.model,
            messages=messages,
            keep_alive=route.keep_alive,
        )
    except OllamaError as error:
        audit_service.record(
            category="model_inference",
            component="chat",
            operation="local_chat",
            status="failed",
            inference_location="local_ollama",
            model=route.model,
            details={"message_count": len(request.messages)},
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "The configured local Ollama model is unavailable. Start Ollama and "
                "confirm the configured model is installed."
            ),
        ) from error

    result_message = result["message"]
    reply = result_message["content"].strip()
    if not reply:
        audit_service.record(
            category="model_inference",
            component="chat",
            operation="local_chat",
            status="failed",
            inference_location="local_ollama",
            model=route.model,
            details={"message_count": len(request.messages)},
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The local model returned an empty response.",
        )

    reported_duration = result.get("total_duration")
    total_duration_ms = (
        round(reported_duration / 1_000_000, 2)
        if isinstance(reported_duration, int)
        else round((perf_counter() - started_at) * 1000, 2)
    )
    generated_tokens = result.get("eval_count")
    response = ChatResponse(
        request_id=request_id,
        reply=reply,
        model=result.get("model", route.model),
        inference_location="local_ollama",
        total_duration_ms=total_duration_ms,
        generated_tokens=generated_tokens if isinstance(generated_tokens, int) else None,
    )
    audit_service.record(
        category="model_inference",
        component="chat",
        operation="local_chat",
        status="completed",
        inference_location="local_ollama",
        model=response.model,
        duration_ms=response.total_duration_ms,
        details={
            "message_count": len(request.messages),
            "generated_tokens": response.generated_tokens or 0,
        },
    )
    return response
