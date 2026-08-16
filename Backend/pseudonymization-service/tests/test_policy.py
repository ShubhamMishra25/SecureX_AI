from uuid import uuid4

from app.schemas.api import ResolveRequest
from app.services import policy, resolution
from app.services.registry import WILDCARD_TENANT


def make_request(text, tenant_id=None):
    return ResolveRequest(
        tenant_id=tenant_id or uuid4(),
        document_id=uuid4(),
        chunks=[{"chunk_id": "c1", "text": text}],
    )


def test_action_defaults_to_pseudonymize(registry):
    tenant = str(uuid4())
    assert policy.action_for([], tenant, "EMPLOYEE_ID", "EMP_001 in accounting.") == "pseudonymize"


def test_policy_action_precedence(registry):
    tenant = str(uuid4())
    low = registry.add_policy(tenant, "EMPLOYEE_ID", "mask", priority=1)
    high = registry.add_policy(tenant, "EMPLOYEE_ID", "keep", priority=2)
    policies = registry.list_policies(tenant)
    assert policy.action_for(policies, tenant, "EMPLOYEE_ID", "EMP_001 in accounting.") == "keep"
    assert low.priority == 1 and high.priority == 2


def test_policy_section_keywords_only_apply_when_matching(registry):
    tenant = str(uuid4())
    registry.add_policy(tenant, "EMPLOYEE_ID", "mask", section_keywords="salary, compensation")
    registry.add_policy(tenant, "EMPLOYEE_ID", "keep", section_keywords="", priority=5)
    policies = registry.list_policies(tenant)

    assert policy.action_for(policies, tenant, "EMPLOYEE_ID", "EMP_001 has a salary of 90000.") == "mask"
    assert policy.action_for(policies, tenant, "EMPLOYEE_ID", "EMP_001 joined last year.") == "keep"


def test_wildcard_tenant_policy_applies(registry):
    tenant = str(uuid4())
    registry.add_policy(WILDCARD_TENANT, "EMPLOYEE_ID", "mask")
    policies = registry.list_policies(tenant)
    assert policy.action_for(policies, tenant, "EMPLOYEE_ID", "EMP_001 is here.") == "mask"


def test_masked_mention_replaced_with_placeholder(registry):
    tenant = uuid4()
    registry.add_policy(str(tenant), "EMPLOYEE_ID", "mask")
    result = resolution.resolve_chunks(make_request("EMP_001 approved the payroll.", tenant), registry)
    assert result.sanitized_chunks[0].text == "[REDACTED] approved the payroll."
    assert result.entities_found == []


def test_kept_mention_left_untouched(registry):
    tenant = uuid4()
    registry.add_policy(str(tenant), "EMPLOYEE_ID", "keep")
    result = resolution.resolve_chunks(make_request("EMP_001 approved the payroll.", tenant), registry)
    assert result.sanitized_chunks[0].text == "EMP_001 approved the payroll."
    assert result.entities_found == []


def test_pseudonymize_policy_behaves_like_default(registry):
    tenant = uuid4()
    registry.add_policy(str(tenant), "EMPLOYEE_ID", "pseudonymize")
    result = resolution.resolve_chunks(make_request("EMP_001 approved the payroll.", tenant), registry)
    assert result.sanitized_chunks[0].text == "EMPLOYEE_001 approved the payroll."
    assert result.entities_found[0].pseudonym == "EMPLOYEE_001"


def test_request_session_scopes_operations(registry):
    tenant = str(uuid4())
    with registry.request_session(tenant):
        canonical = registry.create_entity(tenant, "PERSON", 1.0)
        registry.add_alias(canonical.canonical_id, tenant, "Kunal Patil", "kunal patil", 1.0)
        registry.assign_pseudonym(canonical.canonical_id, tenant, "EMPLOYEE", encrypted_original=b"kunal")
        alias = registry.lookup_alias(tenant, "kunal patil")
    assert alias is not None
    assert alias.canonical_id == canonical.canonical_id


def test_request_session_rejects_cross_tenant_use(registry):
    tenant = str(uuid4())
    other = str(uuid4())
    with registry.request_session(tenant):
        try:
            registry.create_entity(other, "PERSON", 1.0)
            raised = False
        except RuntimeError:
            raised = True
    assert raised is True