from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, LargeBinary, String, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class CanonicalEntity(Base):
    __tablename__ = "canonical_entities"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    entity_type: Mapped[str] = mapped_column(String(50))
    confidence_score: Mapped[float] = mapped_column(Float, default=0.0)


class EntityAlias(Base):
    __tablename__ = "entity_aliases"
    __table_args__ = (Index("idx_alias_normalized", "tenant_id", "normalized_text"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    canonical_entity_id: Mapped[str] = mapped_column(ForeignKey("canonical_entities.id"))
    tenant_id: Mapped[str] = mapped_column(String(36))
    raw_text: Mapped[str] = mapped_column(String(500))
    normalized_text: Mapped[str] = mapped_column(String(500))
    source_document_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    confidence_score: Mapped[float] = mapped_column(Float, default=0.0)


class PseudonymMapping(Base):
    __tablename__ = "pseudonym_mappings"

    canonical_entity_id: Mapped[str] = mapped_column(ForeignKey("canonical_entities.id"), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(36))
    pseudonym: Mapped[str] = mapped_column(String(100))
    reversible: Mapped[bool] = mapped_column(Boolean, default=True)
    encrypted_original: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)


class EntityDocumentLink(Base):
    __tablename__ = "entity_document_links"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    canonical_entity_id: Mapped[str] = mapped_column(ForeignKey("canonical_entities.id"))
    document_id: Mapped[str] = mapped_column(String(36))
    tenant_id: Mapped[str] = mapped_column(String(36))
    mention_count: Mapped[int] = mapped_column(default=1)


class PseudonymSeq(Base):
    __tablename__ = "pseudonym_seq"

    tenant_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    prefix: Mapped[str] = mapped_column(String(100), primary_key=True)
    next_value: Mapped[int] = mapped_column(default=0)


class EntityContext(Base):
    __tablename__ = "entity_contexts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    canonical_entity_id: Mapped[str] = mapped_column(
        ForeignKey("canonical_entities.id"), index=True
    )
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    context_text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class AliasReviewQueue(Base):
    __tablename__ = "alias_review_queue"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    candidate_text: Mapped[str] = mapped_column(String(500))
    matched_canonical_id: Mapped[str | None] = mapped_column(
        ForeignKey("canonical_entities.id"), nullable=True
    )
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    reviewer: Mapped[str | None] = mapped_column(String(100), nullable=True)


class RedactionPolicy(Base):
    __tablename__ = "redaction_policies"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(36))
    entity_type: Mapped[str] = mapped_column(String(50))
    action: Mapped[str] = mapped_column(String(20))
    section_keywords: Mapped[str] = mapped_column(Text, default="")
    priority: Mapped[int] = mapped_column(Integer, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
