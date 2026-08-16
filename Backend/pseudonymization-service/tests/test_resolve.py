from uuid import UUID, uuid4

from app.schemas.api import ResolveRequest
from app.schemas.entity import DetectedMention
from app.services import resolution


def make_request(text):
    return ResolveRequest(tenant_id=uuid4(), document_id=uuid4(), chunks=[{"chunk_id": "c1", "text": text}])


def seeded_person(registry, tenant, raw="Shubham Chaudhari", normalized="shubham chaudhari"):
    canonical = registry.create_entity(tenant, "PERSON", 1.0)
    registry.add_alias(canonical.canonical_id, tenant, raw, normalized, 1.0)
    registry.assign_pseudonym(canonical.canonical_id, tenant, "EMPLOYEE", encrypted_original=b"shubham chaudhari")
    return canonical


def person_mention(text):
    return DetectedMention(text=text, entity_type="PERSON", start=0, end=len(text), confidence=0.99)


def resolve_mention_text(registry, tenant, text, entity_type="PERSON"):
    mention = DetectedMention(text=text, entity_type=entity_type, start=0, end=len(text), confidence=0.99)
    return resolution.resolve_mention(mention, tenant, None, text, registry)


def test_fuzzy_resolves_similar_alias(registry):
    tenant = str(uuid4())
    canonical = seeded_person(registry, tenant)

    resolved = resolve_mention_text(registry, tenant, "Shubham Choudhari")

    assert resolved.canonical_id == canonical.canonical_id
    assert resolved.pseudonym == "EMPLOYEE_001"
    assert resolved.matched is True


def test_fuzzy_matches_surname_to_full_name(registry):
    tenant = str(uuid4())
    canonical = seeded_person(registry, tenant)

    resolved = resolve_mention_text(registry, tenant, "Choudhari")

    assert resolved.canonical_id == canonical.canonical_id
    assert resolved.pseudonym == "EMPLOYEE_001"


def test_fuzzy_learns_alias_or_queues(registry):
    tenant = str(uuid4())
    seeded_person(registry, tenant)

    resolve_mention_text(registry, tenant, "Shubham Choudhari")

    assert registry.lookup_alias(tenant, "shubham choudhari") is not None or len(registry.review_queue(tenant)) >= 1


def test_fuzzy_miss_creates_new_entity(registry):
    tenant = str(uuid4())
    canonical = seeded_person(registry, tenant)
    seeded_pseudonym = registry.get_pseudonym(tenant, canonical.canonical_id)

    resolved = resolve_mention_text(registry, tenant, "Rajesh Kumar")

    assert resolved.canonical_id != canonical.canonical_id
    assert resolved.pseudonym != seeded_pseudonym
    assert resolved.matched is False


def test_fuzzy_does_not_cross_entity_types(registry):
    tenant = str(uuid4())
    canonical = seeded_person(registry, tenant)

    resolved = resolve_mention_text(registry, tenant, "SHUBHAM_CHAUDHARI", entity_type="EMPLOYEE_ID")

    assert resolved.canonical_id != canonical.canonical_id


def test_same_mention_reuses_pseudonym_across_documents(registry, needs_nlp):
    first = resolution.resolve_chunks(make_request("Niraj Chaudhari signed the NDA."), registry)
    second = resolution.resolve_chunks(make_request("Niraj Chaudhari approved the memo."), registry)

    first_entity = first.entities_found[0]
    second_entity = second.entities_found[0]

    assert first_entity.pseudonym == "EMPLOYEE_001"
    assert first_entity.canonical_id == second_entity.canonical_id
    assert first_entity.pseudonym == second_entity.pseudonym


def test_seeded_aliases_resolve_to_same_identity(registry, needs_nlp):
    tenant = str(uuid4())
    canonical = registry.create_entity(tenant, "PERSON", 1.0)
    registry.add_alias(canonical.canonical_id, tenant, "Niraj Chaudhari", "niraj chaudhari", 1.0)
    registry.add_alias(canonical.canonical_id, tenant, "Mr. Chaudhari", "chaudhari", 1.0)
    registry.assign_pseudonym(canonical.canonical_id, tenant, "EMPLOYEE", encrypted_original=b"niraj chaudhari")

    first = resolution.resolve_chunks(
        ResolveRequest(tenant_id=UUID(tenant), chunks=[{"chunk_id": "c1", "text": "Niraj Chaudhari signed the NDA."}]),
        registry,
    )
    second = resolution.resolve_chunks(
        ResolveRequest(tenant_id=UUID(tenant), chunks=[{"chunk_id": "c2", "text": "Mr. Chaudhari approved it."}]),
        registry,
    )
    assert first.entities_found[0].canonical_id == canonical.canonical_id
    assert second.entities_found[0].canonical_id == canonical.canonical_id
    assert first.entities_found[0].pseudonym == second.entities_found[0].pseudonym == "EMPLOYEE_001"


def test_sanitizes_mention_in_text(registry):
    result = resolution.resolve_chunks(make_request("EMP_001 approved the payroll."), registry)
    assert result.sanitized_chunks[0].text == "EMPLOYEE_001 approved the payroll."


def test_tenant_isolation(registry):
    tenant_a = uuid4()
    tenant_b = uuid4()
    resolution.resolve_chunks(
        ResolveRequest(tenant_id=tenant_a, chunks=[{"chunk_id": "c1", "text": "EMP_001 is in accounting."}]),
        registry,
    )
    result_b = resolution.resolve_chunks(
        ResolveRequest(tenant_id=tenant_b, chunks=[{"chunk_id": "c2", "text": "EMP_001 is in engineering."}]),
        registry,
    )
    assert result_b.entities_found[0].pseudonym == "EMPLOYEE_001"


def test_pseudonym_counters_are_per_type(registry):
    result = resolution.resolve_chunks(
        make_request("EMP_001 and PRJ_002 are linked."),
        registry,
    )
    pseudonyms = [e.pseudonym for e in result.entities_found]
    assert pseudonyms == ["EMPLOYEE_001", "PROJECT_001"]


def test_depseudonymize_roundtrip(registry):
    from app.services import pseudonymization

    tenant = uuid4()
    resolution.resolve_chunks(
        ResolveRequest(tenant_id=tenant, chunks=[{"chunk_id": "c1", "text": "EMP_001 approved the payroll."}]),
        registry,
    )
    stored = registry.depseudonymize(str(tenant), "EMPLOYEE_001")
    assert stored is not None
    original = pseudonymization.crypto.decrypt(stored) if pseudonymization.crypto.enabled else stored.decode()
    assert original == "EMP_001"


def test_context_window_contains_mention():
    text = "Shubham Chaudhari approved the payroll document and signed off."
    window = resolution.context_window(text, 0, 17)
    assert "Shubham Chaudhari" in window


def test_ambiguous_match_falls_back_deterministically(registry):
    tenant = str(uuid4())
    first = registry.create_entity(tenant, "PERSON", 1.0)
    registry.add_alias(first.canonical_id, tenant, "Niraj Chaudhari", "niraj chaudhari", 1.0)
    registry.assign_pseudonym(first.canonical_id, tenant, "EMPLOYEE", encrypted_original=b"niraj")
    second = registry.create_entity(tenant, "PERSON", 1.0)
    registry.add_alias(second.canonical_id, tenant, "Priya Chaudhari", "priya chaudhari", 1.0)
    registry.assign_pseudonym(second.canonical_id, tenant, "EMPLOYEE", encrypted_original=b"priya")

    resolved = resolve_mention_text(registry, tenant, "Chaudhari")

    assert resolved.matched is True
    assert resolved.canonical_id in {first.canonical_id, second.canonical_id}


def test_contextual_disambiguation_picks_matching_context(registry, needs_context):
    tenant = str(uuid4())
    niraj = registry.create_entity(tenant, "PERSON", 1.0)
    registry.add_alias(niraj.canonical_id, tenant, "Niraj Chaudhari", "niraj chaudhari", 1.0)
    registry.assign_pseudonym(niraj.canonical_id, tenant, "EMPLOYEE", encrypted_original=b"niraj")
    registry.add_context(niraj.canonical_id, tenant, "Niraj Chaudhari led the quarterly payroll audit")

    priya = registry.create_entity(tenant, "PERSON", 1.0)
    registry.add_alias(priya.canonical_id, tenant, "Priya Chaudhari", "priya chaudhari", 1.0)
    registry.assign_pseudonym(priya.canonical_id, tenant, "EMPLOYEE", encrypted_original=b"priya")
    registry.add_context(priya.canonical_id, tenant, "Priya Chaudhari manages the leave policy")

    chunk = "Mr. Chaudhari approved the payroll audit."
    mention = DetectedMention(text="Chaudhari", entity_type="PERSON", start=3, end=13, confidence=0.99)
    resolved = resolution.resolve_mention(mention, tenant, None, chunk, registry)

    assert resolved.canonical_id == niraj.canonical_id
