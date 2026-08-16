from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import get_registry
from app.schemas.api import (
    DepseudonymizeRequest,
    DepseudonymizeResponse,
    MappingRecord,
    PseudonymizeQueryRequest,
    PseudonymizeQueryResponse,
    ResolveRequest,
)
from app.services import pseudonymization
from app.services.registry import EntityRegistry
from app.services.resolution import resolve_chunks

router = APIRouter(prefix="/entities", tags=["entities"])

_DEPSEUDONIMIZE_ROLES = {"admin", "hr_manager"}


@router.post("/depseudonymize", response_model=DepseudonymizeResponse)
def depseudonymize(request: DepseudonymizeRequest, registry: EntityRegistry = Depends(get_registry)):
    permitted = request.requester.role in _DEPSEUDONIMIZE_ROLES
    if not permitted:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"role '{request.requester.role}' is not allowed to de-pseudonymize",
        )
    tenant_id = str(request.tenant_id)
    mappings = []
    for pseudonym in request.pseudonyms:
        stored = registry.depseudonymize(tenant_id, pseudonym)
        original = None
        if stored is not None:
            original = pseudonymization.crypto.decrypt(stored)
        mappings.append(MappingRecord(pseudonym=pseudonym, original=original, permitted=True))
    return DepseudonymizeResponse(mappings=mappings)


@router.post("/pseudonymize-query", response_model=PseudonymizeQueryResponse)
def pseudonymize_query(request: PseudonymizeQueryRequest, registry: EntityRegistry = Depends(get_registry)):
    resolved = resolve_chunks(
        ResolveRequest(tenant_id=request.tenant_id, chunks=[{"chunk_id": "query", "text": request.text}]),
        registry,
    )
    return PseudonymizeQueryResponse(
        sanitized_text=resolved.sanitized_chunks[0].text,
        entities_found=resolved.entities_found,
    )
