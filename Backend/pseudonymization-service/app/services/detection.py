import logging

from app.core.config import settings
from app.patterns.enterprise import PATTERNS
from app.schemas.entity import DetectedMention

logger = logging.getLogger(__name__)

_NER_LABELS = {"PERSON", "ORG", "GPE", "LOC", "MONEY", "DATE", "PRODUCT"}
_nlp = None


def _load_nlp():
    global _nlp
    if _nlp is not None:
        return _nlp
    try:
        import spacy

        _nlp = spacy.load(settings.spacy_model)
        logger.info("loaded spaCy model %s", settings.spacy_model)
    except Exception as exc:
        logger.warning("spaCy model '%s' unavailable, regex detection only: %s", settings.spacy_model, exc)
        _nlp = False
    return _nlp


def _from_ner(text: str) -> list[DetectedMention]:
    nlp = _load_nlp()
    if not nlp:
        return []
    mentions = []
    for ent in nlp(text).ents:
        score = getattr(ent, "score", 1.0)
        if ent.label_ in _NER_LABELS and score >= settings.ner_confidence_threshold:
            mentions.append(
                DetectedMention(
                    text=ent.text,
                    entity_type=ent.label_,
                    start=ent.start_char,
                    end=ent.end_char,
                    confidence=float(score),
                    source="ner",
                )
            )
    return mentions


def _from_regex(text: str) -> list[DetectedMention]:
    mentions = []
    for entity_type, pattern in PATTERNS:
        for match in pattern.finditer(text):
            mentions.append(
                DetectedMention(
                    text=match.group(),
                    entity_type=entity_type,
                    start=match.start(),
                    end=match.end(),
                    confidence=1.0,
                    source="regex",
                )
            )
    return mentions


def _dedupe(mentions: list[DetectedMention]) -> list[DetectedMention]:
    regex = [m for m in mentions if m.source == "regex"]
    ner = [m for m in mentions if m.source != "regex"]
    kept: list[DetectedMention] = []
    for mention in sorted(regex, key=lambda m: (m.start, -(m.end - m.start))):
        if any(not (mention.end <= prev.start or mention.start >= prev.end) for prev in kept):
            continue
        kept.append(mention)
    for mention in sorted(ner, key=lambda m: (m.start, -(m.end - m.start))):
        if any(not (mention.end <= prev.start or mention.start >= prev.end) for prev in kept):
            continue
        kept.append(mention)
    return sorted(kept, key=lambda m: m.start)


def detect(text: str) -> list[DetectedMention]:
    mentions = _from_ner(text) + _from_regex(text)
    return _dedupe(mentions)
