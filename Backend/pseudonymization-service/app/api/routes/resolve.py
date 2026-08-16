from fastapi import APIRouter, Depends

from app.api.deps import get_registry
from app.schemas.api import ResolveRequest, ResolveResponse
from app.services.registry import EntityRegistry
from app.services.resolution import resolve_chunks

router = APIRouter(prefix="/entities", tags=["entities"])


@router.post("/resolve", response_model=ResolveResponse)
def resolve(request: ResolveRequest, registry: EntityRegistry = Depends(get_registry)):
    return resolve_chunks(request, registry)
