import logging
import time
from dataclasses import replace

from rapidfuzz import fuzz, process

from app.core.config import settings
from app.schemas.api import EntityFound, ResolveRequest, ResolveResponse, SanitizedChunk
from app.schemas.entity import DetectedMention, ResolvedEntity
from app.services import alias_learning, detection, normalization, policy, pseudonymization
from app.services.registry import EnrichedAlias, EntityRegistry, new_id

logger = logging.getLogger(__name__)


def context_window(text: str, start: int, end: int, radius: int = 120) -> str:
    window = text[max(0, start - radius) : start] + text[start:end] + text[end : end + radius]
    return window.strip()


def _fuzzy_candidates(
    normalized: str,
    entity_type: str,
    tenant_id: str,
    registry: EntityRegistry,
) -> list[tuple[object, float]]:
    candidates = registry.list_aliases(tenant_id, entity_type)
    if not candidates:
        return []
    results = process.extract(
        normalized,
        [candidate.normalized_text for candidate in candidates],
        scorer=fuzz.partial_ratio,
        score_cutoff=settings.fuzzy_match_threshold,
        limit=5,
    )
    seen: set[str] = set()
    out: list[tuple[object, float]] = []
    for _, score, index in results:
        alias = candidates[index]
        if alias.canonical_id in seen:
            continue
        seen.add(alias.canonical_id)
        out.append((alias, score / 100.0))
    return out


def _fuzzy_candidates_from(
    alias_list: list,
    normalized: str,
    entity_type: str,
) -> list[tuple[object, float]]:
    candidates = [alias for alias in alias_list if alias.entity_type == entity_type]
    if not candidates:
        return []
    results = process.extract(
        normalized,
        [candidate.normalized_text for candidate in candidates],
        scorer=fuzz.partial_ratio,
        score_cutoff=settings.fuzzy_match_threshold,
        limit=5,
    )
    seen: set[str] = set()
    out: list[tuple[object, float]] = []
    for _, score, index in results:
        alias = candidates[index]
        if alias.canonical_id in seen:
            continue
        seen.add(alias.canonical_id)
        out.append((alias, score / 100.0))
    return out


def _contextual_pick(
    context: str,
    fuzzy: list[tuple[object, float]],
    tenant_id: str,
    registry: EntityRegistry,
) -> tuple[object, float] | None:
    from app.services import contextual

    picked = contextual.disambiguate(
        context,
        [alias.canonical_id for alias, _ in fuzzy],
        tenant_id,
        registry,
    )
    if picked is None:
        return None
    canonical_id, confidence = picked
    for alias, score in fuzzy:
        if alias.canonical_id == canonical_id:
            return alias, max(confidence, score)
    return None


def _track(
    stats: dict | None,
    mention: DetectedMention,
    seq: int,
    outcome: str,
    n_fuzzy: int = 0,
    fuzzy_ms: float = 0.0,
    contextual_ms: float = 0.0,
) -> None:
    if stats is None:
        return
    counts = stats["counts"]
    counts[outcome] = counts.get(outcome, 0) + 1
    stats["fuzzy_ms"] += fuzzy_ms
    stats["contextual_ms"] += contextual_ms
    logger.debug(
        "mention seq=%d type=%s outcome=%s fuzzy_candidates=%d fuzzy_ms=%.1f contextual_ms=%.1f",
        seq,
        mention.entity_type,
        outcome,
        n_fuzzy,
        fuzzy_ms * 1000,
        contextual_ms * 1000,
    )


def resolve_mention(
    mention: DetectedMention,
    tenant_id: str,
    document_id: str | None,
    chunk_text: str,
    registry: EntityRegistry,
    alias_index: dict[str, object] | None = None,
    alias_list: list | None = None,
    context_rows: list | None = None,
    alias_batch: list | None = None,
    review_batch: list | None = None,
    stats: dict | None = None,
    seq: int = 0,
    new_entities: list | None = None,
) -> ResolvedEntity:
    normalized = normalization.normalize(mention.text)
    ctx = context_window(chunk_text, mention.start, mention.end)
    is_deterministic = mention.entity_type in settings.exact_only_entity_types

    enriched = alias_index.get(normalized) if alias_index is not None else None
    if enriched is not None:
        if context_rows is not None:
            context_rows.append((enriched.canonical_id, ctx))
        else:
            registry.add_context(enriched.canonical_id, tenant_id, ctx)
        _track(stats, mention, seq, "exact")
        return ResolvedEntity(
            mention=mention.text,
            normalized=normalized,
            entity_type=enriched.entity_type,
            canonical_id=enriched.canonical_id,
            pseudonym=enriched.pseudonym or "",
            confidence=enriched.confidence,
            start=mention.start,
            end=mention.end,
            matched=True,
        )

    if alias_index is None:
        alias = registry.lookup_alias(tenant_id, normalized)
        if alias is not None:
            entity = registry.get_entity(tenant_id, alias.canonical_id)
            pseudonym = registry.get_pseudonym(tenant_id, alias.canonical_id)
            if context_rows is not None:
                context_rows.append((entity.canonical_id, ctx))
            else:
                registry.add_context(entity.canonical_id, tenant_id, ctx)
            _track(stats, mention, seq, "exact")
            return ResolvedEntity(
                mention=mention.text,
                normalized=normalized,
                entity_type=entity.entity_type,
                canonical_id=entity.canonical_id,
                pseudonym=pseudonym,
                confidence=alias.confidence,
                start=mention.start,
                end=mention.end,
                matched=True,
            )

    fuzzy: list[tuple[object, float]] = []
    fuzzy_ms = 0.0
    if not is_deterministic:
        t = time.perf_counter()
        if alias_index is not None:
            fuzzy = _fuzzy_candidates_from(list(alias_index.values()), normalized, mention.entity_type)
        elif alias_list is not None:
            fuzzy = _fuzzy_candidates_from(alias_list, normalized, mention.entity_type)
        else:
            fuzzy = _fuzzy_candidates(normalized, mention.entity_type, tenant_id, registry)
        fuzzy_ms = time.perf_counter() - t
    if fuzzy:
        top_alias, top_score = fuzzy[0]
        ambiguous = len(fuzzy) > 1 and (fuzzy[0][1] - fuzzy[1][1]) < settings.ambiguous_match_margin
        contextual_ms = 0.0
        if ambiguous:
            t = time.perf_counter()
            picked = _contextual_pick(ctx, fuzzy, tenant_id, registry)
            contextual_ms = time.perf_counter() - t
            if picked is None:
                logger.warning(
                    "ambiguous match for %r has no disambiguation signal, using top fuzzy candidate",
                    mention.text,
                )
                picked = (top_alias, top_score)
            alias, confidence = picked
        else:
            alias, confidence = top_alias, top_score
        if alias_index is not None:
            canonical_id = alias.canonical_id
            entity_type = alias.entity_type
            pseudonym = alias.pseudonym
        else:
            entity = registry.get_entity(tenant_id, alias.canonical_id)
            canonical_id = entity.canonical_id
            entity_type = entity.entity_type
            pseudonym = registry.get_pseudonym(tenant_id, canonical_id)
        t = time.perf_counter()
        outcome = alias_learning.maybe_learn_alias(
            registry,
            tenant_id,
            mention.text,
            canonical_id,
            confidence,
            alias_index=alias_index,
            entity_type=entity_type,
            pseudonym=pseudonym,
            alias_batch=alias_batch,
            review_batch=review_batch,
        )
        if stats is not None:
            stats["learning_ms"] += time.perf_counter() - t
            if outcome in ("learned", "reviewed"):
                stats["counts"][outcome] = stats["counts"].get(outcome, 0) + 1
        if context_rows is not None:
            context_rows.append((canonical_id, ctx))
        else:
            registry.add_context(canonical_id, tenant_id, ctx)
        _track(stats, mention, seq, "fuzzy", len(fuzzy), fuzzy_ms, contextual_ms)
        return ResolvedEntity(
            mention=mention.text,
            normalized=normalized,
            entity_type=entity_type,
            canonical_id=canonical_id,
            pseudonym=pseudonym or "",
            confidence=confidence,
            start=mention.start,
            end=mention.end,
            matched=True,
        )

    try:
        encrypted = pseudonymization.crypto.encrypt(mention.text)
    except RuntimeError:
        encrypted = mention.text.encode()
    prefix = settings.entity_type_prefixes.get(mention.entity_type, "ENTITY")
    if new_entities is not None:
        canonical_id = new_id()
        new_entities.append(
            (canonical_id, mention.entity_type, mention.confidence, prefix, encrypted)
        )
        if alias_index is not None:
            alias_index[normalized] = EnrichedAlias(
                canonical_id=canonical_id,
                tenant_id=tenant_id,
                raw_text=mention.text,
                normalized_text=normalized,
                confidence=mention.confidence,
                entity_type=mention.entity_type,
                pseudonym="",
            )
        pseudonym = ""
    else:
        canonical_id, pseudonym = registry.create_and_assign(
            tenant_id,
            mention.entity_type,
            mention.confidence,
            prefix,
            reversible=True,
            encrypted_original=encrypted,
        )
    if alias_batch is not None:
        alias_batch.append((canonical_id, mention.text, normalized, mention.confidence))
        if alias_index is not None:
            alias_index[normalized] = EnrichedAlias(
                canonical_id=canonical_id,
                tenant_id=tenant_id,
                raw_text=mention.text,
                normalized_text=normalized,
                confidence=mention.confidence,
                entity_type=mention.entity_type,
                pseudonym=pseudonym,
            )
    else:
        registry.add_alias(canonical_id, tenant_id, mention.text, normalized, mention.confidence)
    if context_rows is not None:
        context_rows.append((canonical_id, ctx))
    else:
        registry.add_context(canonical_id, tenant_id, ctx)
    _track(stats, mention, seq, "new")
    return ResolvedEntity(
        mention=mention.text,
        normalized=normalized,
        entity_type=mention.entity_type,
        canonical_id=canonical_id,
        pseudonym=pseudonym,
        confidence=mention.confidence,
        start=mention.start,
        end=mention.end,
        matched=False,
    )


def replace_mentions(text: str, resolved: list[ResolvedEntity]) -> str:
    if not resolved:
        return text
    parts: list[str] = []
    cursor = 0
    for entity in sorted(resolved, key=lambda e: e.start):
        if entity.start < cursor:
            continue
        parts.append(text[cursor : entity.start])
        parts.append(entity.pseudonym)
        cursor = entity.end
    parts.append(text[cursor:])
    return "".join(parts)


def resolve_chunks(request: ResolveRequest, registry: EntityRegistry) -> ResolveResponse:
    started = time.perf_counter()
    timings = {"conn": 0.0, "db": 0.0, "detection": 0.0, "resolve": 0.0, "exit": 0.0}
    sanitized_chunks: list[SanitizedChunk] = []
    entities_found: list[EntityFound] = []
    tenant_id = str(request.tenant_id)
    document_id = str(request.document_id) if request.document_id else None

    t = time.perf_counter()
    with registry.request_session(tenant_id):
        timings["conn"] = time.perf_counter() - t
        t = time.perf_counter()
        policies = registry.list_policies(tenant_id)
        timings["db"] += time.perf_counter() - t

        t = time.perf_counter()
        alias_list = registry.load_aliases_enriched(tenant_id)
        timings["db"] += time.perf_counter() - t
        alias_index = {alias.normalized_text: alias for alias in alias_list}
        context_rows: list[tuple[str, str]] = []
        alias_batch: list[tuple[str, str, str, float]] = []
        review_batch: list[tuple[str, str | None, float]] = []
        new_entities: list[tuple[str, str, float, str, bytes | None]] = []
        stats: dict = {"counts": {}, "fuzzy_ms": 0.0, "contextual_ms": 0.0, "learning_ms": 0.0}

        resolved_chunks: list[tuple[object, list[ResolvedEntity]]] = []
        mention_count = 0
        for chunk in request.chunks:
            t = time.perf_counter()
            mentions = detection.detect(chunk.text)
            timings["detection"] += time.perf_counter() - t
            mention_count += len(mentions)

            t = time.perf_counter()
            resolved: list[ResolvedEntity] = []
            for seq, mention in enumerate(mentions):
                action = policy.action_for(policies, tenant_id, mention.entity_type, chunk.text)
                if action == "keep":
                    continue
                if action == "mask":
                    resolved.append(
                        ResolvedEntity(
                            mention=mention.text,
                            normalized="",
                            entity_type=mention.entity_type,
                            canonical_id="",
                            pseudonym=settings.mask_placeholder,
                            confidence=mention.confidence,
                            start=mention.start,
                            end=mention.end,
                            matched=False,
                        )
                    )
                    continue
                resolved.append(
                    resolve_mention(
                        mention,
                        tenant_id,
                        document_id,
                        chunk.text,
                        registry,
                        alias_index=alias_index,
                        alias_list=alias_list,
                        context_rows=context_rows,
                        alias_batch=alias_batch,
                        review_batch=review_batch,
                        stats=stats,
                        seq=seq,
                        new_entities=new_entities,
                    )
                )
            timings["resolve"] += time.perf_counter() - t
            resolved_chunks.append((chunk, resolved))

        t = time.perf_counter()
        pseudonym_map = registry.create_entities_assign_bulk(tenant_id, new_entities)
        timings["resolve"] += time.perf_counter() - t

        for chunk, resolved in resolved_chunks:
            filled = [
                replace(entity, pseudonym=pseudonym_map[entity.canonical_id])
                if entity.canonical_id in pseudonym_map
                else entity
                for entity in resolved
            ]
            sanitized_chunks.append(
                SanitizedChunk(chunk_id=chunk.chunk_id, text=replace_mentions(chunk.text, filled))
            )
            for entity in filled:
                if not entity.canonical_id:
                    continue
                entities_found.append(
                    EntityFound(
                        mention=entity.mention,
                        canonical_id=entity.canonical_id,
                        pseudonym=entity.pseudonym,
                        entity_type=entity.entity_type,
                        confidence=entity.confidence,
                    )
                )
        t = time.perf_counter()
        registry.add_aliases_bulk(tenant_id, alias_batch)
        registry.add_review_candidates_bulk(tenant_id, review_batch)
        registry.add_contexts(tenant_id, context_rows)
        timings["db"] += time.perf_counter() - t
        t = time.perf_counter()
    timings["exit"] = time.perf_counter() - t
    total = time.perf_counter() - started
    counts = stats["counts"]
    logger.info(
        "resolve_chunks total=%.0fms conn=%.0fms db=%.0fms detection=%.0fms resolve=%.0fms exit=%.0fms mentions=%d "
        "exact=%d fuzzy=%d new=%d learned=%d reviewed=%d "
        "fuzzy_ms=%.0f contextual_ms=%.0f learning_ms=%.0f",
        total * 1000,
        timings["conn"] * 1000,
        timings["db"] * 1000,
        timings["detection"] * 1000,
        timings["resolve"] * 1000,
        timings["exit"] * 1000,
        mention_count,
        counts.get("exact", 0),
        counts.get("fuzzy", 0),
        counts.get("new", 0),
        counts.get("learned", 0),
        counts.get("reviewed", 0),
        stats["fuzzy_ms"] * 1000,
        stats["contextual_ms"] * 1000,
        stats["learning_ms"] * 1000,
    )
    return ResolveResponse(sanitized_chunks=sanitized_chunks, entities_found=entities_found)
