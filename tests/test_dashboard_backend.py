"""Integration tests for DashboardBackend and Simulation/Benchmark API endpoints."""

from pathlib import Path
from dashboard.client import DashboardBackend
from backend.config import Settings
from backend.container import ContinuityContainer
from simulations.scenarios import FailureSimulationLab


def test_dashboard_backend_end_to_end(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("CX_EDGE_DB_URL", f"sqlite:///{tmp_path / 'edge.db'}")
    monkeypatch.setenv("CX_PRIMARY_DB_URL", f"sqlite:///{tmp_path / 'primary.db'}")
    monkeypatch.setenv("CX_STANDBY_DB_URL", f"sqlite:///{tmp_path / 'standby.db'}")
    monkeypatch.setenv("CX_BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setenv("CX_LOCAL_CLOUD_STORAGE_DIR", str(tmp_path / "sim_s3"))
    monkeypatch.setenv("CX_LOCAL_QUEUE_DIR", str(tmp_path / "sim_sqs"))

    db_backend = DashboardBackend()
    try:
        overview = db_backend.get_system_overview()
        assert overview["facility_id"] == "clinic-tokyo-01"
        assert overview["failover_state"] == "PRIMARY_ACTIVE"

        tx_res = db_backend.create_transaction(
            "patient_intake",
            "SYN-DASH-001",
            {"synthetic": True, "triage": "normal"},
            priority="normal",
        )
        assert tx_res["sequence_number"] == 1

        sync_res = db_backend.run_sync()
        assert sync_res["synced"] == 1

        bkp = db_backend.create_backup(encrypt=True)
        assert bkp["verified"] is True

        restore = db_backend.restore_backup(bkp["backup_id"], verify_only=True)
        assert restore["consistency_verified"] is True

        tf_files = db_backend.list_terraform_files()
        assert len(tf_files) >= 10
        scan = db_backend.scan_terraform()
        assert scan["failed"] == 0
    finally:
        db_backend.container.close()


def test_simulation_and_catalog_api_endpoints(api_client):
    headers = {"X-API-Key": "test-secret-key", "X-Role": "admin"}
    cat = api_client.get("/api/v1/simulations/catalog", headers=headers)
    assert cat.status_code == 200
    assert len(cat.json()) == 8

    sim_resp = api_client.post("/api/v1/simulations/run/SCEN-01", headers=headers)
    assert sim_resp.status_code == 200
    assert sim_resp.json()["outcome"] == "PASSED"
    assert sim_resp.json()["lost_transactions"] == 0

    hist = api_client.get("/api/v1/simulations/history", headers=headers)
    assert hist.status_code == 200
    assert len(hist.json()) >= 1
