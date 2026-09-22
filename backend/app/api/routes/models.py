"""Inspectable local model-routing endpoints for Phase 10."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.dependencies import get_model_router
from app.model_router.service import LocalModelRouter, ModelRoute, ModelTask

router = APIRouter(tags=["models"])


class ModelRouteResponse(BaseModel):
    task: ModelTask
    model: str
    keep_alive: str
    capability: str
    description: str
    inference_location: str


def route_response(route: ModelRoute) -> ModelRouteResponse:
    return ModelRouteResponse(**route.__dict__)


@router.get("/models/routes", response_model=list[ModelRouteResponse])
def list_model_routes(
    model_router: LocalModelRouter = Depends(get_model_router),
) -> list[ModelRouteResponse]:
    """List only configured local task routes; this endpoint never selects a new model."""
    return [route_response(route) for route in model_router.list_routes()]


@router.get("/models/routes/{task}", response_model=ModelRouteResponse)
def get_model_route(
    task: ModelTask,
    model_router: LocalModelRouter = Depends(get_model_router),
) -> ModelRouteResponse:
    """Resolve one enum-defined task to its configured local model role."""
    return route_response(model_router.resolve(task))
