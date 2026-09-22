"""Expose the honest inventory of currently callable local tools."""

from fastapi import APIRouter, Depends

from app.api.dependencies import get_tool_registry
from app.tools.contracts import ToolSpec
from app.tools.registry import ToolRegistry

router = APIRouter(tags=["tools"])


@router.get("/tools", response_model=list[ToolSpec])
def list_tools(registry: ToolRegistry = Depends(get_tool_registry)) -> list[ToolSpec]:
    """List only registered, implemented local tools—not future placeholders."""
    return registry.list_specs()
