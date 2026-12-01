"""Tests for Security Engine (RBAC, Auth, Terraform Scanner) and FastAPI Endpoints."""


def test_api_rbac_and_auth_enforcement(api_client):
    # Invalid API key rejected
    bad_auth = api_client.get(
        "/api/v1/status",
        headers={"X-API-Key": "wrong-token", "X-Role": "admin"},
    )
    assert bad_auth.status_code == 401

    # Clinician cannot inject faults or run restore
    denied = api_client.post(
        "/api/v1/faults/inject",
        json={"internet_outage": True},
        headers={"X-API-Key": "test-secret-key", "X-Role": "clinician"},
    )
    assert denied.status_code == 403

    # Clinician can submit clinical transaction
    ok_tx = api_client.post(
        "/api/v1/transactions",
        json={
            "entity_type": "patient_intake",
            "entity_id": "SYN-API-001",
            "payload": {"synthetic": True, "triage": "stable"},
        },
        headers={"X-API-Key": "test-secret-key", "X-Role": "clinician"},
    )
    assert ok_tx.status_code == 201
    assert ok_tx.json()["transaction"]["entity_id"] == "SYN-API-001"


def test_api_status_sync_and_terraform_security_scan(api_client):
    headers = {"X-API-Key": "test-secret-key", "X-Role": "admin"}
    status_resp = api_client.get("/api/v1/status", headers=headers)
    assert status_resp.status_code == 200
    assert "edge_summary" in status_resp.json()

    scan_resp = api_client.get("/api/v1/security/terraform-scan", headers=headers)
    assert scan_resp.status_code == 200
    scan = scan_resp.json()
    assert scan["terraform_files_scanned"] >= 10
    assert scan["failed"] == 0
    assert scan["pass_rate_pct"] == 100.0
