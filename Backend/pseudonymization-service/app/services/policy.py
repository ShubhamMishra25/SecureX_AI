DEFAULT_ACTION = "pseudonymize"

VALID_ACTIONS = {"pseudonymize", "mask", "keep"}

WILDCARD_TENANT = "*"


def action_for(policies, tenant_id: str, entity_type: str, chunk_text: str) -> str:
    matches = [
        p
        for p in policies
        if p.enabled
        and p.entity_type == entity_type
        and p.tenant_id in (tenant_id, WILDCARD_TENANT)
    ]
    lower = chunk_text.lower() if chunk_text else ""
    sectioned = [
        p
        for p in matches
        if p.section_keywords and any(k.strip() in lower for k in p.section_keywords.split(","))
    ]
    if sectioned:
        matches = sectioned
    else:
        matches = [p for p in matches if not p.section_keywords]
    if not matches:
        return DEFAULT_ACTION
    return max(matches, key=lambda p: p.priority).action