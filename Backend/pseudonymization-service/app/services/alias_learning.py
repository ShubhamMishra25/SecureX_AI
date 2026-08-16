import logging

from app.core.config import settings
from app.services import normalization
from app.services.registry import EntityRegistry, EnrichedAlias

logger = logging.getLogger(__name__)


def maybe_learn_alias(
    registry: EntityRegistry,
    tenant_id: str,
    raw_text: str,
    canonical_id: str,
    confidence: float,
    auto_add_threshold: float = 0.9,
    alias_index: dict[str, EnrichedAlias] | None = None,
    entity_type: str | None = None,
    pseudonym: str | None = None,
    alias_batch: list[tuple[str, str, str, float]] | None = None,
    review_batch: list[tuple[str, str | None, float]] | None = None,
) -> str:
    normalized = normalization.normalize(raw_text)
    batched = alias_index is not None and alias_batch is not None
    if alias_index is not None:
        if normalized in alias_index:
            return "skipped"
    elif registry.lookup_alias(tenant_id, normalized) is not None:
        return "skipped"
    if confidence >= auto_add_threshold:
        if batched:
            alias_batch.append((canonical_id, raw_text, normalized, confidence))
            alias_index[normalized] = EnrichedAlias(
                canonical_id, tenant_id, raw_text, normalized, confidence, entity_type or "", pseudonym or ""
            )
        else:
            registry.add_alias(canonical_id, tenant_id, raw_text, normalized, confidence)
        logger.info("auto-learned alias %r -> %s", raw_text, canonical_id)
        return "learned"
    if batched:
        if review_batch is not None:
            review_batch.append((raw_text, canonical_id, confidence))
    else:
        registry.add_review_candidate(tenant_id, raw_text, canonical_id, confidence)
    logger.info("flagged alias %r (conf=%.2f) for review", raw_text, confidence)
    return "reviewed"
