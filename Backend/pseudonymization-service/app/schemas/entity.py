from dataclasses import dataclass


@dataclass
class DetectedMention:
    text: str
    entity_type: str
    start: int
    end: int
    confidence: float = 1.0
    source: str = "regex"


@dataclass
class ResolvedEntity:
    mention: str
    normalized: str
    entity_type: str
    canonical_id: str
    pseudonym: str
    confidence: float
    start: int
    end: int
    matched: bool = False
