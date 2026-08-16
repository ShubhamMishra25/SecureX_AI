from uuid import uuid4


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_resolve_endpoint(client):
    payload = {
        "tenant_id": str(uuid4()),
        "document_id": str(uuid4()),
        "chunks": [{"chunk_id": "c1", "text": "EMP_001 approved the payroll."}],
    }
    response = client.post("/entities/resolve", json=payload)
    assert response.status_code == 200
    body = response.json()
    assert body["sanitized_chunks"][0]["text"] == "EMPLOYEE_001 approved the payroll."
    assert body["entities_found"][0]["pseudonym"] == "EMPLOYEE_001"


def test_depseudonymize_rejects_unauthorized_role(client):
    payload = {
        "tenant_id": str(uuid4()),
        "requester": {"user_id": "u1", "role": "employee"},
        "pseudonyms": ["EMPLOYEE_001"],
    }
    response = client.post("/entities/depseudonymize", json=payload)
    assert response.status_code == 403


def test_pseudonymize_query_endpoint(client):
    payload = {"tenant_id": str(uuid4()), "text": "show leave policy for managers"}
    response = client.post("/entities/pseudonymize-query", json=payload)
    assert response.status_code == 200
    assert response.json()["sanitized_text"] == "show leave policy for managers"
