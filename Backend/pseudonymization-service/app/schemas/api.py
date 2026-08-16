from uuid import UUID

from pydantic import BaseModel, Field


class ChunkIn(BaseModel):
    chunk_id: str
    text: str


class ResolveRequest(BaseModel):
    tenant_id: UUID
    document_id: UUID | None = None
    chunks: list[ChunkIn] = Field(min_length=1)


class EntityFound(BaseModel):
    mention: str
    canonical_id: str
    pseudonym: str
    entity_type: str
    confidence: float


class SanitizedChunk(BaseModel):
    chunk_id: str
    text: str


class ResolveResponse(BaseModel):
    sanitized_chunks: list[SanitizedChunk]
    entities_found: list[EntityFound]


class Requester(BaseModel):
    user_id: str
    role: str


class DepseudonymizeRequest(BaseModel):
    tenant_id: UUID
    requester: Requester
    pseudonyms: list[str] = Field(min_length=1)


class MappingRecord(BaseModel):
    pseudonym: str
    original: str | None
    permitted: bool


class DepseudonymizeResponse(BaseModel):
    mappings: list[MappingRecord]


class PseudonymizeQueryRequest(BaseModel):
    tenant_id: UUID
    text: str


class PseudonymizeQueryResponse(BaseModel):
    sanitized_text: str
    entities_found: list[EntityFound]
