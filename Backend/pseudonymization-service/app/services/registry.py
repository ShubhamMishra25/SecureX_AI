import contextvars
import logging
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from sqlalchemy import insert, text

from app.core.config import settings

logger = logging.getLogger(__name__)

_current_session: contextvars.ContextVar[tuple[str, Any] | None] = contextvars.ContextVar(
    "entity_registry_session", default=None
)


@dataclass
class CanonicalEntityRecord:
    canonical_id: str
    tenant_id: str
    entity_type: str
    confidence: float


@dataclass
class AliasRecord:
    alias_id: str
    canonical_id: str
    tenant_id: str
    raw_text: str
    normalized_text: str
    confidence: float


@dataclass
class PseudonymRecord:
    canonical_id: str
    tenant_id: str
    pseudonym: str
    reversible: bool
    encrypted_original: bytes | None = None


@dataclass
class ReviewCandidate:
    tenant_id: str
    candidate_text: str
    matched_canonical_id: str | None
    confidence: float


@dataclass
class PolicyRecord:
    policy_id: str
    tenant_id: str
    entity_type: str
    action: str
    section_keywords: str
    priority: int
    enabled: bool


@dataclass
class EnrichedAlias:
    canonical_id: str
    tenant_id: str
    raw_text: str
    normalized_text: str
    confidence: float
    entity_type: str
    pseudonym: str | None


def new_id() -> str:
    return uuid4().hex


WILDCARD_TENANT = "*"

PG_ASSIGN_CTE = text(
    """
    WITH counter AS (
        INSERT INTO pseudonym_seq (tenant_id, prefix, next_value)
        VALUES (:tenant_id, :prefix, 1)
        ON CONFLICT (tenant_id, prefix) DO UPDATE
            SET next_value = pseudonym_seq.next_value + 1
        RETURNING next_value
    )
    INSERT INTO pseudonym_mappings (canonical_entity_id, tenant_id, pseudonym, reversible, encrypted_original)
    SELECT :canonical_id, :tenant_id,
           :prefix || '_' || lpad(counter.next_value::text, 3, '0'),
           :reversible, :encrypted_original
    FROM counter
    RETURNING pseudonym
    """
)

PG_CREATE_ASSIGN_CTE = text(
    """
    WITH new_entity AS (
        INSERT INTO canonical_entities (id, tenant_id, entity_type, confidence_score)
        VALUES (:canonical_id, :tenant_id, :entity_type, :confidence)
        RETURNING id
    ), counter AS (
        INSERT INTO pseudonym_seq (tenant_id, prefix, next_value)
        VALUES (:tenant_id, :prefix, 1)
        ON CONFLICT (tenant_id, prefix) DO UPDATE
            SET next_value = pseudonym_seq.next_value + 1
        RETURNING next_value
    )
    INSERT INTO pseudonym_mappings (canonical_entity_id, tenant_id, pseudonym, reversible, encrypted_original)
    SELECT new_entity.id, :tenant_id,
           :prefix || '_' || lpad(counter.next_value::text, 3, '0'),
           :reversible, :encrypted_original
    FROM new_entity, counter
    RETURNING pseudonym
    """
)


class EntityRegistry:
    def __init__(self, session_factory):
        self._session_factory = session_factory
        self._alias_cache: dict[str, tuple[float, list[EnrichedAlias]]] = {}
        self._policy_cache: dict[str, tuple[float, list[PolicyRecord]]] = {}

    @contextmanager
    def request_session(self, tenant_id: str):
        session = self._session_factory()
        session.autoflush = True
        self._set_tenant_session(session, tenant_id)
        token = _current_session.set((tenant_id, session))
        try:
            yield
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            _current_session.reset(token)
            try:
                self._clear_tenant_session(session)
            except Exception:
                pass
            if session.info.get("cache_dirty", False):
                self._invalidate_alias_cache(tenant_id)
                self._invalidate_policy_cache(tenant_id)
            session.close()

    def _maybe_commit(self, session) -> None:
        if _current_session.get() is not None:
            return
        session.commit()

    def _invalidate_alias_cache(self, tenant_id: str) -> None:
        self._alias_cache.pop(tenant_id, None)

    def _invalidate_policy_cache(self, tenant_id: str) -> None:
        self._policy_cache.pop(tenant_id, None)

    @contextmanager
    def _session(self, tenant_id: str | None = None):
        current = _current_session.get()
        if current is not None:
            if tenant_id is not None and current[0] != tenant_id:
                raise RuntimeError(f"session is bound to tenant {current[0]!r}, requested {tenant_id!r}")
            yield current[1]
            return
        session = self._session_factory()
        try:
            if tenant_id:
                self._set_tenant(session, tenant_id)
            yield session
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @staticmethod
    def _set_tenant(session, tenant_id: str) -> None:
        if session.get_bind().dialect.name != "postgresql":
            return
        session.execute(
            text("SELECT set_config('app.current_tenant', :tenant, true)"),
            {"tenant": tenant_id},
        )

    @staticmethod
    def _set_tenant_session(session, tenant_id: str) -> None:
        if session.get_bind().dialect.name != "postgresql":
            return
        session.execute(
            text("SELECT set_config('app.current_tenant', :tenant, false)"),
            {"tenant": tenant_id},
        )

    @staticmethod
    def _clear_tenant_session(session) -> None:
        if session.get_bind().dialect.name != "postgresql":
            return
        session.execute(text("SELECT set_config('app.current_tenant', '', false)"))

    def lookup_alias(self, tenant_id: str, normalized_text: str) -> AliasRecord | None:
        from app.models.registry import EntityAlias

        with self._session(tenant_id) as session:
            row = (
                session.query(EntityAlias)
                .filter_by(tenant_id=tenant_id, normalized_text=normalized_text)
                .first()
            )
        if row is None:
            return None
        return AliasRecord(row.id, row.canonical_entity_id, row.tenant_id, row.raw_text, row.normalized_text, row.confidence_score)

    def get_entity(self, tenant_id: str, canonical_id: str) -> CanonicalEntityRecord | None:
        from app.models.registry import CanonicalEntity

        with self._session(tenant_id) as session:
            row = session.get(CanonicalEntity, canonical_id)
        if row is None:
            return None
        return CanonicalEntityRecord(row.id, row.tenant_id, row.entity_type, row.confidence_score)

    def create_entity(self, tenant_id: str, entity_type: str, confidence: float) -> CanonicalEntityRecord:
        from app.models.registry import CanonicalEntity

        record = CanonicalEntityRecord(new_id(), tenant_id, entity_type, confidence)
        with self._session(tenant_id) as session:
            session.add(
                CanonicalEntity(
                    id=record.canonical_id,
                    tenant_id=tenant_id,
                    entity_type=entity_type,
                    confidence_score=confidence,
                )
            )
            self._maybe_commit(session)
        return record

    def add_alias(
        self,
        canonical_id: str,
        tenant_id: str,
        raw_text: str,
        normalized_text: str,
        confidence: float,
    ) -> AliasRecord:
        from app.models.registry import EntityAlias

        record = AliasRecord(new_id(), canonical_id, tenant_id, raw_text, normalized_text, confidence)
        with self._session(tenant_id) as session:
            session.add(
                EntityAlias(
                    id=record.alias_id,
                    canonical_entity_id=canonical_id,
                    tenant_id=tenant_id,
                    raw_text=raw_text,
                    normalized_text=normalized_text,
                    confidence_score=confidence,
                )
            )
            self._maybe_commit(session)
        if _current_session.get() is not None:
            session.info["cache_dirty"] = True
        else:
            self._invalidate_alias_cache(tenant_id)
        return record

    def list_aliases(self, tenant_id: str, entity_type: str | None = None) -> list[AliasRecord]:
        from app.models.registry import CanonicalEntity, EntityAlias

        with self._session(tenant_id) as session:
            query = session.query(EntityAlias).filter(EntityAlias.tenant_id == tenant_id)
            if entity_type is not None:
                query = (
                    query.join(CanonicalEntity, EntityAlias.canonical_entity_id == CanonicalEntity.id)
                    .filter(CanonicalEntity.entity_type == entity_type)
                )
            rows = query.all()
        return [
            AliasRecord(r.id, r.canonical_entity_id, r.tenant_id, r.raw_text, r.normalized_text, r.confidence_score)
            for r in rows
        ]

    def _next_pseudonym_value(self, session, tenant_id: str, prefix: str) -> str:
        from sqlalchemy.dialects import postgresql, sqlite

        from app.models.registry import PseudonymSeq

        dialect = session.get_bind().dialect.name
        if dialect == "postgresql":
            stmt = postgresql.insert(PseudonymSeq).values(
                tenant_id=tenant_id, prefix=prefix, next_value=1
            )
        else:
            stmt = sqlite.insert(PseudonymSeq).values(
                tenant_id=tenant_id, prefix=prefix, next_value=1
            )
        result = session.execute(
            stmt.on_conflict_do_update(
                index_elements=[PseudonymSeq.tenant_id, PseudonymSeq.prefix],
                set_={"next_value": PseudonymSeq.next_value + 1},
            ).returning(PseudonymSeq.next_value)
        )
        return f"{prefix}_{result.scalar_one():03d}"

    def next_pseudonym(self, tenant_id: str, prefix: str) -> str:
        with self._session(tenant_id) as session:
            pseudonym = self._next_pseudonym_value(session, tenant_id, prefix)
            self._maybe_commit(session)
        return pseudonym

    def assign_pseudonym(
        self,
        canonical_id: str,
        tenant_id: str,
        prefix: str,
        reversible: bool = True,
        encrypted_original: bytes | None = None,
    ) -> PseudonymRecord:
        from app.models.registry import PseudonymMapping

        with self._session(tenant_id) as session:
            if session.get_bind().dialect.name == "postgresql":
                session.flush()
                result = session.execute(
                    PG_ASSIGN_CTE,
                    {
                        "tenant_id": tenant_id,
                        "prefix": prefix,
                        "canonical_id": canonical_id,
                        "reversible": reversible,
                        "encrypted_original": encrypted_original,
                    },
                )
                pseudonym = result.scalar_one()
            else:
                pseudonym = self._next_pseudonym_value(session, tenant_id, prefix)
                session.add(
                    PseudonymMapping(
                        canonical_entity_id=canonical_id,
                        tenant_id=tenant_id,
                        pseudonym=pseudonym,
                        reversible=reversible,
                        encrypted_original=encrypted_original,
                    )
                )
                session.flush()
            self._maybe_commit(session)
        return PseudonymRecord(canonical_id, tenant_id, pseudonym, reversible, encrypted_original)

    def create_and_assign(
        self,
        tenant_id: str,
        entity_type: str,
        confidence: float,
        prefix: str,
        reversible: bool = True,
        encrypted_original: bytes | None = None,
    ) -> tuple[str, str]:
        canonical_id = new_id()
        with self._session(tenant_id) as session:
            if session.get_bind().dialect.name == "postgresql":
                result = session.execute(
                    PG_CREATE_ASSIGN_CTE,
                    {
                        "canonical_id": canonical_id,
                        "tenant_id": tenant_id,
                        "entity_type": entity_type,
                        "confidence": confidence,
                        "prefix": prefix,
                        "reversible": reversible,
                        "encrypted_original": encrypted_original,
                    },
                )
                pseudonym = result.scalar_one()
                self._maybe_commit(session)
                return canonical_id, pseudonym
        entity = self.create_entity(tenant_id, entity_type, confidence)
        pseudonym = self.assign_pseudonym(
            entity.canonical_id, tenant_id, prefix, reversible, encrypted_original
        ).pseudonym
        return entity.canonical_id, pseudonym

    def create_entities_assign_bulk(
        self,
        tenant_id: str,
        rows: list[tuple[str, str, float, str, bytes | None]],
    ) -> dict[str, str]:
        from sqlalchemy.dialects import postgresql

        from app.models.registry import CanonicalEntity, PseudonymMapping, PseudonymSeq

        if not rows:
            return {}
        with self._session(tenant_id) as session:
            if session.get_bind().dialect.name != "postgresql":
                result: dict[str, str] = {}
                for canonical_id, entity_type, confidence, prefix, encrypted_original in rows:
                    session.add(
                        CanonicalEntity(
                            id=canonical_id,
                            tenant_id=tenant_id,
                            entity_type=entity_type,
                            confidence_score=confidence,
                        )
                    )
                    pseudonym = self._next_pseudonym_value(session, tenant_id, prefix)
                    session.add(
                        PseudonymMapping(
                            canonical_entity_id=canonical_id,
                            tenant_id=tenant_id,
                            pseudonym=pseudonym,
                            reversible=True,
                            encrypted_original=encrypted_original,
                        )
                    )
                    result[canonical_id] = pseudonym
                self._maybe_commit(session)
                return result

            counts: dict[str, int] = {}
            for _, _, _, prefix, _ in rows:
                counts[prefix] = counts.get(prefix, 0) + 1

            ins = postgresql.insert(PseudonymSeq).values(
                [
                    {"tenant_id": tenant_id, "prefix": prefix, "next_value": count}
                    for prefix, count in counts.items()
                ]
            )
            reserved = session.execute(
                ins.on_conflict_do_update(
                    index_elements=[PseudonymSeq.tenant_id, PseudonymSeq.prefix],
                    set_={"next_value": PseudonymSeq.next_value + ins.excluded.next_value},
                ).returning(PseudonymSeq.prefix, PseudonymSeq.next_value)
            ).all()
            block_start: dict[str, int] = {}
            for prefix, end in reserved:
                block_start[prefix] = end - counts[prefix] + 1

            slots = dict(block_start)
            result = {}
            canonical_rows: list[dict] = []
            mapping_rows: list[dict] = []
            for canonical_id, entity_type, confidence, prefix, encrypted_original in rows:
                value = slots[prefix]
                slots[prefix] = value + 1
                pseudonym = f"{prefix}_{value:03d}"
                result[canonical_id] = pseudonym
                canonical_rows.append(
                    {
                        "id": canonical_id,
                        "tenant_id": tenant_id,
                        "entity_type": entity_type,
                        "confidence_score": confidence,
                    }
                )
                mapping_rows.append(
                    {
                        "canonical_entity_id": canonical_id,
                        "tenant_id": tenant_id,
                        "pseudonym": pseudonym,
                        "reversible": True,
                        "encrypted_original": encrypted_original,
                    }
                )
            session.execute(insert(CanonicalEntity), canonical_rows)
            session.execute(insert(PseudonymMapping), mapping_rows)
            self._maybe_commit(session)
        return result

    def get_pseudonym(self, tenant_id: str, canonical_id: str) -> str | None:
        from app.models.registry import PseudonymMapping

        with self._session(tenant_id) as session:
            row = session.get(PseudonymMapping, canonical_id)
        return row.pseudonym if row else None

    def depseudonymize(self, tenant_id: str, pseudonym: str) -> bytes | None:
        from app.models.registry import PseudonymMapping

        with self._session(tenant_id) as session:
            row = (
                session.query(PseudonymMapping)
                .filter_by(tenant_id=tenant_id, pseudonym=pseudonym)
                .first()
            )
        if row is None or row.encrypted_original is None:
            return None
        return row.encrypted_original

    def add_review_candidates_bulk(
        self, tenant_id: str, rows: list[tuple[str, str | None, float]]
    ) -> None:
        from app.models.registry import AliasReviewQueue

        if not rows:
            return
        with self._session(tenant_id) as session:
            session.execute(
                insert(AliasReviewQueue),
                [
                    {
                        "id": new_id(),
                        "tenant_id": tenant_id,
                        "candidate_text": candidate_text,
                        "matched_canonical_id": matched_canonical_id,
                        "confidence": confidence,
                    }
                    for candidate_text, matched_canonical_id, confidence in rows
                ],
            )
            self._maybe_commit(session)

    def add_aliases_bulk(
        self, tenant_id: str, rows: list[tuple[str, str, str, float]]
    ) -> None:
        from app.models.registry import EntityAlias

        if not rows:
            return
        with self._session(tenant_id) as session:
            session.execute(
                insert(EntityAlias),
                [
                    {
                        "id": new_id(),
                        "canonical_entity_id": canonical_id,
                        "tenant_id": tenant_id,
                        "raw_text": raw_text,
                        "normalized_text": normalized_text,
                        "confidence_score": confidence,
                    }
                    for canonical_id, raw_text, normalized_text, confidence in rows
                ],
            )
            self._maybe_commit(session)
        if _current_session.get() is not None:
            session.info["cache_dirty"] = True
        else:
            self._invalidate_alias_cache(tenant_id)

    def add_review_candidate(
        self,
        tenant_id: str,
        candidate_text: str,
        matched_canonical_id: str | None,
        confidence: float,
    ) -> None:
        from app.models.registry import AliasReviewQueue

        with self._session(tenant_id) as session:
            session.add(
                AliasReviewQueue(
                    id=new_id(),
                    tenant_id=tenant_id,
                    candidate_text=candidate_text,
                    matched_canonical_id=matched_canonical_id,
                    confidence=confidence,
                )
            )
            self._maybe_commit(session)

    def review_queue(self, tenant_id: str) -> list[ReviewCandidate]:
        from app.models.registry import AliasReviewQueue

        with self._session(tenant_id) as session:
            rows = (
                session.query(AliasReviewQueue)
                .filter_by(tenant_id=tenant_id)
                .order_by(AliasReviewQueue.confidence)
                .all()
            )
        return [ReviewCandidate(r.tenant_id, r.candidate_text, r.matched_canonical_id, r.confidence) for r in rows]

    def add_context(self, canonical_id: str, tenant_id: str, context_text: str) -> None:
        from app.models.registry import EntityContext

        with self._session(tenant_id) as session:
            session.add(
                EntityContext(
                    id=new_id(),
                    canonical_entity_id=canonical_id,
                    tenant_id=tenant_id,
                    context_text=context_text,
                )
            )
            self._maybe_commit(session)

    def list_contexts(self, tenant_id: str, canonical_ids: list[str] | None = None) -> dict[str, list[str]]:
        from app.models.registry import EntityContext

        with self._session(tenant_id) as session:
            query = session.query(EntityContext).filter(EntityContext.tenant_id == tenant_id)
            if canonical_ids:
                query = query.filter(EntityContext.canonical_entity_id.in_(canonical_ids))
            rows = query.all()
        result: dict[str, list[str]] = {}
        for row in rows:
            result.setdefault(row.canonical_entity_id, []).append(row.context_text)
        return result

    def add_policy(
        self,
        tenant_id: str,
        entity_type: str,
        action: str,
        section_keywords: str = "",
        priority: int = 0,
        enabled: bool = True,
    ) -> PolicyRecord:
        from app.models.registry import RedactionPolicy

        record = PolicyRecord(new_id(), tenant_id, entity_type, action, section_keywords, priority, enabled)
        with self._session(tenant_id) as session:
            session.add(
                RedactionPolicy(
                    id=record.policy_id,
                    tenant_id=tenant_id,
                    entity_type=entity_type,
                    action=action,
                    section_keywords=section_keywords,
                    priority=priority,
                    enabled=enabled,
                )
            )
            self._maybe_commit(session)
        if _current_session.get() is not None:
            session.info["cache_dirty"] = True
        else:
            self._invalidate_policy_cache(tenant_id)
        return record

    def list_policies(self, tenant_id: str | None = None) -> list[PolicyRecord]:
        from app.models.registry import RedactionPolicy

        if tenant_id is not None:
            now = time.monotonic()
            cached = self._policy_cache.get(tenant_id)
            if cached and (now - cached[0]) < settings.alias_cache_ttl:
                return cached[1]

        with self._session(tenant_id) as session:
            query = session.query(RedactionPolicy)
            if tenant_id:
                query = query.filter(
                    RedactionPolicy.tenant_id.in_([tenant_id, WILDCARD_TENANT]),
                    RedactionPolicy.enabled.is_(True),
                )
            rows = query.all()
        result = [
            PolicyRecord(r.id, r.tenant_id, r.entity_type, r.action, r.section_keywords, r.priority, r.enabled)
            for r in rows
        ]
        if tenant_id is not None and settings.alias_cache_ttl > 0:
            self._policy_cache[tenant_id] = (time.monotonic(), result)
        return result

    def load_aliases_enriched(self, tenant_id: str) -> list[EnrichedAlias]:
        from app.models.registry import CanonicalEntity, EntityAlias, PseudonymMapping

        now = time.monotonic()
        cached = self._alias_cache.get(tenant_id)
        if cached and (now - cached[0]) < settings.alias_cache_ttl:
            return cached[1]

        with self._session(tenant_id) as session:
            rows = (
                session.query(EntityAlias, CanonicalEntity.entity_type, PseudonymMapping.pseudonym)
                .join(CanonicalEntity, EntityAlias.canonical_entity_id == CanonicalEntity.id)
                .outerjoin(PseudonymMapping, PseudonymMapping.canonical_entity_id == EntityAlias.canonical_entity_id)
                .filter(EntityAlias.tenant_id == tenant_id)
                .all()
            )
        result = [
            EnrichedAlias(
                canonical_id=row[0].canonical_entity_id,
                tenant_id=row[0].tenant_id,
                raw_text=row[0].raw_text,
                normalized_text=row[0].normalized_text,
                confidence=row[0].confidence_score,
                entity_type=row[1],
                pseudonym=row[2],
            )
            for row in rows
        ]
        if settings.alias_cache_ttl > 0:
            self._alias_cache[tenant_id] = (time.monotonic(), result)
        return result

    def add_contexts(self, tenant_id: str, rows: list[tuple[str, str]]) -> None:
        from app.models.registry import EntityContext

        if not rows:
            return
        with self._session(tenant_id) as session:
            session.execute(
                insert(EntityContext),
                [
                    {
                        "id": new_id(),
                        "canonical_entity_id": canonical_id,
                        "tenant_id": tenant_id,
                        "context_text": context_text,
                    }
                    for canonical_id, context_text in rows
                ],
            )
            self._maybe_commit(session)
