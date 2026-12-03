"""Tests for Failure Detection, Intelligent Recovery, Failover Orchestration, and Disaster Recovery."""

from pathlib import Path

import pytest

from backend.models import EntityType, FailoverRequest, TransactionCreateRequest
from recovery.failover import FailoverBlockedError


def test_transient_vs_persistent_failure_detection(container):
    container.fault_controller.inject(primary_db_down=True)

    # Probe 1 and 2 should be transient (threshold = 3)
    p1 = container.detector.run_health_check(persist=False)
    assert p1["overall_status"] == "TRANSIENT_WARNING"
    assert p1["persistent_failures"] == 0

    p2 = container.detector.run_health_check(persist=False)
    assert p2["overall_status"] == "TRANSIENT_WARNING"

    # Probe 3 crosses threshold -> persistent failure
    p3 = container.detector.run_health_check(persist=False)
    assert p3["overall_status"] == "CRITICAL_DEGRADED"
    assert p3["persistent_failures"] >= 1

    decision = container.intelligent.evaluate(p3)
    assert decision.recommended_action == "FAILOVER_TO_STANDBY_WITH_APPROVAL"
    assert decision.requires_human_approval is True


def test_failover_human_approval_gate_and_rollback(container):
    container.fault_controller.inject(primary_db_down=True)
    health = container.detector.run_consecutive_probes(3)

    # Standby promotion without human approval must be blocked
    with pytest.raises(FailoverBlockedError):
        container.failover.execute_transition(
            FailoverRequest(
                target_mode="FAILOVER_STANDBY_ACTIVE",
                reason="Unapproved test",
                human_approved=False,
            ),
            health,
        )

    # With human approval -> succeeds
    res = container.failover.execute_transition(
        FailoverRequest(
            target_mode="FAILOVER_STANDBY_ACTIVE",
            reason="Approved DB outage failover",
            human_approved=True,
            approved_by="sre-lead",
        ),
        health,
    )
    assert res["to_state"] == "FAILOVER_STANDBY_ACTIVE"

    # Rollback while primary DB is still down must be blocked
    with pytest.raises(FailoverBlockedError):
        container.failover.execute_transition(
            FailoverRequest(target_mode="PRIMARY_ACTIVE", reason="Premature rollback"),
            health,
        )

    # Restore primary DB -> rollback succeeds
    container.fault_controller.reset_all()
    rb = container.failover.execute_transition(
        FailoverRequest(target_mode="PRIMARY_ACTIVE", reason="Primary DB healthy again"),
        container.detector.run_health_check(persist=False),
    )
    assert rb["to_state"] == "PRIMARY_ACTIVE"
    assert rb["action"] == "ROLLBACK_TO_PRIMARY"


def test_encrypted_backup_verify_tamper_detection_and_restore(container):
    for i in range(5):
        container.edge.accept_transaction(
            TransactionCreateRequest(
                entity_type=EntityType.CRITICAL_ALERT,
                entity_id=f"SYN-DR-{i}",
                payload={"synthetic": True, "alert": f"code-{i}"},
            )
        )
    container.sync.sync_pending(bypass_retry_backoff=True)

    bkp = container.dr.create_backup(encrypt=True)
    assert bkp["verified"] is True
    assert bkp["encrypted"] is True

    verify_ok = container.dr.verify_backup_integrity(bkp["backup_id"])
    assert verify_ok["verified"] is True

    restore_res = container.dr.restore_backup(bkp["backup_id"], verify_only=False)
    assert restore_res["consistency_verified"] is True
    assert restore_res["rto_met"] is True
    assert restore_res["records_restored"] == 5

    # Corrupt backup file -> verify must catch checksum mismatch
    Path(bkp["file_path"]).write_bytes(b"corrupted-payload")
    verify_bad = container.dr.verify_backup_integrity(bkp["backup_id"])
    assert verify_bad["verified"] is False
