import logging

from app.core.config import settings
from app.services.registry import EntityRegistry

logger = logging.getLogger(__name__)

_model = None


def get_model():
    global _model
    if _model is not None:
        return _model
    try:
        from sentence_transformers import SentenceTransformer

        _model = SentenceTransformer(settings.context_embedding_model)
        logger.info("loaded embedding model %s", settings.context_embedding_model)
    except Exception as exc:
        logger.warning(
            "embedding model %s unavailable, contextual disambiguation disabled: %s",
            settings.context_embedding_model,
            exc,
        )
        _model = False
    return _model


def embed(text: str):
    model = get_model()
    if not model:
        return None
    return model.encode(text, normalize_embeddings=True)


def cosine(a, b) -> float:
    if a is None or b is None:
        return 0.0
    return float(a @ b)


def disambiguate(
    context: str,
    candidate_ids: list[str],
    tenant_id: str,
    registry: EntityRegistry,
) -> tuple[str, float] | None:
    model = get_model()
    if not model or not context or not candidate_ids:
        return None
    query_vec = embed(context)
    if query_vec is None:
        return None
    stored = registry.list_contexts(tenant_id, candidate_ids)
    best_id: str | None = None
    best_score = settings.contextual_confidence_floor
    for canonical_id in candidate_ids:
        contexts = stored.get(canonical_id, [])
        if not contexts:
            continue
        scores = [cosine(query_vec, embed(text)) for text in contexts]
        score = max(scores)
        if score > best_score:
            best_score = score
            best_id = canonical_id
    if best_id is None:
        return None
    return best_id, best_score