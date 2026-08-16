from uuid import uuid4

from app.schemas.api import ResolveRequest
from app.schemas.entity import DetectedMention
from app.services import resolution
from app.services.registry import EnrichedAlias


def make_request(text):
    return ResolveRequest(tenant_id=uuid4(), document_id=uuid4(), chunks=[{"chunk_id": "c1", "text": text}])


def resolve_mention_text(registry, tenant, text, entity_type="PERSON"):
    mention = DetectedMention(text=text, entity_type=entity_type, start=0, end=len(text), confidence=0.99)
    return resolution.resolve_mention(mention, tenant, None, text, registry)


def test_bulk_allocates_distinct_pseudonyms_in_order(registry):
    tenant = uuid4()
    response = resolution.resolve_chunks(
        ResolveRequest(
            tenant_id=tenant,
            chunks=[{"chunk_id": "c1", "text": "mail a@b.com, c@d.com, e@f.com then g@h.com to finance."}],
        ),
        registry,
    )
    pseudonyms = [e.pseudonym for e in response.entities_found]
    assert len(pseudonyms) == 4
    assert len(set(pseudonyms)) == 4
    assert pseudonyms == ["EMAIL_001", "EMAIL_002", "EMAIL_003", "EMAIL_004"]


def test_two_phase_reuses_identity_across_chunks(registry):
    tenant = uuid4()
    response = resolution.resolve_chunks(
        ResolveRequest(
            tenant_id=tenant,
            chunks=[
                {"chunk_id": "c1", "text": "mail a@b.com to finance."},
                {"chunk_id": "c2", "text": "then a@b.com too."},
            ],
        ),
        registry,
    )
    found = response.entities_found
    assert len(found) == 2
    assert found[0].canonical_id == found[1].canonical_id
    assert found[0].pseudonym == found[1].pseudonym
    assert found[0].pseudonym == "EMAIL_001"


def test_exact_only_emails_do_not_fuzzy_merge(registry):
    tenant = uuid4()
    first = resolution.resolve_chunks(
        ResolveRequest(tenant_id=tenant, chunks=[{"chunk_id": "c1", "text": "mail a@b.com to finance."}]),
        registry,
    )
    second = resolution.resolve_chunks(
        ResolveRequest(tenant_id=tenant, chunks=[{"chunk_id": "c2", "text": "mail a@c.com to finance."}]),
        registry,
    )

    assert len(first.entities_found) == 1
    assert len(second.entities_found) == 1
    assert first.entities_found[0].entity_type == "EMAIL"
    assert first.entities_found[0].canonical_id != second.entities_found[0].canonical_id
    assert first.entities_found[0].pseudonym != second.entities_found[0].pseudonym


def test_exact_only_money_not_fuzzy_merged(registry):
    tenant = str(uuid4())
    seeded = registry.create_entity(tenant, "MONEY", 1.0)
    registry.add_alias(seeded.canonical_id, tenant, "72,500", "72500", 1.0)
    registry.assign_pseudonym(seeded.canonical_id, tenant, "MONEY", encrypted_original=b"72,500")

    resolved = resolve_mention_text(registry, tenant, "72,501", entity_type="MONEY")

    assert resolved.canonical_id != seeded.canonical_id
    assert resolved.matched is False


def test_exact_only_phones_do_not_fuzzy_merge(registry):
    tenant = str(uuid4())
    seeded = registry.create_entity(tenant, "PHONE", 1.0)
    registry.add_alias(seeded.canonical_id, tenant, "555-123-4567", "5551234567", 1.0)
    registry.assign_pseudonym(seeded.canonical_id, tenant, "PHONE", encrypted_original=b"555-123-4567")

    resolved = resolve_mention_text(registry, tenant, "555-123-4568", entity_type="PHONE")

    assert resolved.canonical_id != seeded.canonical_id


def test_new_entity_reuses_pseudonym_within_request(registry):
    result = resolution.resolve_chunks(make_request("contact a@b.com or email a@b.com."), registry)

    assert len(result.entities_found) == 2
    assert result.entities_found[0].canonical_id == result.entities_found[1].canonical_id
    assert result.entities_found[0].pseudonym == result.entities_found[1].pseudonym


def test_batched_alias_learning_survives_next_request(registry):
    tenant = str(uuid4())
    first = resolution.resolve_chunks(
        ResolveRequest(
            tenant_id=tenant,
            chunks=[{"chunk_id": "c1", "text": "mail new-user@b.com and another@x.org."}],
        ),
        registry,
    )
    pseudonym = first.entities_found[0].pseudonym
    canonical = first.entities_found[0].canonical_id

    second = resolution.resolve_chunks(
        ResolveRequest(tenant_id=tenant, chunks=[{"chunk_id": "c2", "text": "mail new-user@b.com again."}]),
        registry,
    )

    assert second.entities_found[0].canonical_id == canonical
    assert second.entities_found[0].pseudonym == pseudonym


def test_fuzzy_learning_collects_in_batches(registry):
    tenant = str(uuid4())
    canonical = registry.create_entity(tenant, "PERSON", 1.0)
    registry.add_alias(canonical.canonical_id, tenant, "Niraj Chaudhari", "niraj chaudhari", 1.0)
    registry.assign_pseudonym(canonical.canonical_id, tenant, "EMPLOYEE", encrypted_original=b"niraj")

    alias_list = registry.load_aliases_enriched(tenant)
    alias_index = {a.normalized_text: a for a in alias_list}
    alias_batch: list = []
    review_batch: list = []
    mention = DetectedMention(text="Niraj Chodari", entity_type="PERSON", start=0, end=13, confidence=0.99)
    resolution.resolve_mention(
        mention,
        tenant,
        None,
        "Niraj Chodari approved.",
        registry,
        alias_index=alias_index,
        alias_list=alias_list,
        alias_batch=alias_batch,
        review_batch=review_batch,
    )

    assert registry.review_queue(tenant) == []
    assert alias_batch or review_batch


def test_alias_cache_invalidated_on_new_alias(registry):
    tenant = str(uuid4())
    assert registry.load_aliases_enriched(tenant) == []

    canonical = registry.create_entity(tenant, "PERSON", 1.0)
    registry.add_alias(canonical.canonical_id, tenant, "Niraj Chaudhari", "niraj chaudhari", 1.0)
    assert len(registry.load_aliases_enriched(tenant)) == 1

    registry.add_alias(canonical.canonical_id, tenant, "Niraj C.", "niraj c", 0.95)
    assert len(registry.load_aliases_enriched(tenant)) == 2


def test_alias_cache_isolated_per_tenant(registry):
    tenant_a = str(uuid4())
    tenant_b = str(uuid4())
    canonical = registry.create_entity(tenant_a, "PERSON", 1.0)
    registry.add_alias(canonical.canonical_id, tenant_a, "Niraj Chaudhari", "niraj chaudhari", 1.0)
    registry.assign_pseudonym(canonical.canonical_id, tenant_a, "EMPLOYEE", encrypted_original=b"niraj")

    aliases_a = registry.load_aliases_enriched(tenant_a)
    aliases_b = registry.load_aliases_enriched(tenant_b)

    assert len(aliases_a) == 1
    assert aliases_b == []


def test_create_and_assign_returns_distinct_pseudonyms(registry):
    tenant = str(uuid4())
    first = registry.create_and_assign(tenant, "PERSON", 0.99, "EMPLOYEE", encrypted_original=b"a")
    second = registry.create_and_assign(tenant, "PERSON", 0.99, "EMPLOYEE", encrypted_original=b"b")

    assert first[0] != second[0]
    assert first[1] == "EMPLOYEE_001"
    assert second[1] == "EMPLOYEE_002"
    assert registry.get_pseudonym(tenant, first[0]) == first[1]


def test_policy_cache_invalidated_on_add_policy(registry):
    tenant = str(uuid4())
    assert registry.list_policies(tenant) == []

    registry.add_policy(tenant, "PERSON", "mask")
    assert len(registry.list_policies(tenant)) == 1

    registry.add_policy(tenant, "MONEY", "pseudonymize")
    assert len(registry.list_policies(tenant)) == 2


def test_regex_wins_over_ner_on_overlap():
    from app.services.detection import _dedupe

    phone = DetectedMention("+91-9812345670", "PHONE", 5, 19, 1.0, "regex")
    date = DetectedMention("+91-9812345670", "DATE", 5, 19, 1.0, "ner")
    kept = _dedupe([date, phone])
    assert len(kept) == 1
    assert kept[0].entity_type == "PHONE"


def test_gstin_and_invoice_detected():
    from app.services import detection

    mentions = detection.detect("GSTIN27ABCDE1234F1Z5 and INV-2026-45872 and 555-123-4567")
    types = {m.entity_type for m in mentions}
    assert "GSTIN" in types
    assert "INVOICE" in types
    assert "PHONE" in types


def test_same_request_first_name_merges(registry):
    tenant = str(uuid4())
    canonical = registry.create_entity(tenant, "PERSON", 1.0)
    registry.assign_pseudonym(canonical.canonical_id, tenant, "EMPLOYEE", encrypted_original=b"ananya")

    alias_index = {
        "ananya rao": EnrichedAlias(
            canonical_id=canonical.canonical_id,
            tenant_id=tenant,
            raw_text="Ananya Rao",
            normalized_text="ananya rao",
            confidence=1.0,
            entity_type="PERSON",
            pseudonym="EMPLOYEE_001",
        )
    }
    mention = DetectedMention("Ananya", "PERSON", 0, 6, 0.99)
    resolved = resolution.resolve_mention(
        mention,
        tenant,
        None,
        "Ananya approved.",
        registry,
        alias_index=alias_index,
        alias_list=[],
        alias_batch=[],
        review_batch=[],
    )

    assert resolved.canonical_id == canonical.canonical_id
    assert resolved.matched is True