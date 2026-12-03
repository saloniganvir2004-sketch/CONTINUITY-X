"""Tests for Edge Continuity, Synchronization, Idempotency, Checkpointing, and Conflicts."""

import pytest
from sqlalchemy import func, select

from backend.models import (
    CloudRecord,
    EntityType,
    PriorityLevel,
    TransactionCreateRequest,
    TransactionStatus,
)
from edge.engine import IdempotencyPayloadMismatchError


def test_offline_acceptance_and_sync_recovery(container):
    container.fault_controller.inject(internet_outage=True)

    for i in range(4):
        tx, is_dup = container.edge.accept_transaction(
            TransactionCreateRequest(
                entity_type=EntityType.PATIENT_INTAKE,
                entity_id=f"SYN-PAT-{i}",
                payload={"synthetic": True, "step": i},
                priority=PriorityLevel.HIGH,
            )
        )
        assert not is_dup
        assert tx.accepted_offline is True
        assert tx.status == TransactionStatus.QUEUED_FOR_SYNC.value

    blocked_sync = container.sync.sync_pending()
    assert blocked_sync.synced == 0

    container.fault_controller.reset_all()
    res = container.sync.sync_pending(bypass_retry_backoff=True)
    assert res.synced == 4
    assert res.failed_isolated == 0

    consistency = container.integrity.verify_consistency()
    assert consistency["consistent"] is True
    assert consistency["cloud_record_count"] == 4


def test_idempotency_duplicate_suppression_and_mismatch_rejection(container):
    req = TransactionCreateRequest(
        entity_type=EntityType.DIAGNOSTIC_ORDER,
        entity_id="SYN-ORD-100",
        idempotency_key="fixed-idem-key-100",
        payload={"synthetic": True, "panel": "CBC"},
    )
    tx1, dup1 = container.edge.accept_transaction(req)
    assert dup1 is False

    # Same key, same payload -> suppressed cleanly
    tx2, dup2 = container.edge.accept_transaction(req)
    assert dup2 is True
    assert tx2.transaction_id == tx1.transaction_id

    # Same key, different payload -> rejected
    bad_req = TransactionCreateRequest(
        entity_type=EntityType.DIAGNOSTIC_ORDER,
        entity_id="SYN-ORD-100",
        idempotency_key="fixed-idem-key-100",
        payload={"synthetic": True, "panel": "ALTERED"},
    )
    with pytest.raises(IdempotencyPayloadMismatchError):
        container.edge.accept_transaction(bad_req)

    sync1 = container.sync.sync_pending(bypass_retry_backoff=True)
    assert sync1.synced == 1
    replay = container.sync.replay_duplicate_check(tx1.transaction_id)
    assert replay["prevented_duplicate"] is True

    with container.db.primary_session() as cloud_sess:
        count = cloud_sess.execute(select(func.count(CloudRecord.id))).scalar()
        assert count == 1


def test_interrupted_sync_resumes_safely_from_checkpoint(container):
    for i in range(6):
        container.edge.accept_transaction(
            TransactionCreateRequest(
                entity_type=EntityType.LAB_RESULT,
                entity_id=f"SYN-LAB-{i}",
                payload={"synthetic": True, "idx": i},
            )
        )

    container.fault_controller.inject(interrupt_sync_after_n=2)
    res1 = container.sync.sync_pending(batch_size=10, bypass_retry_backoff=True)
    assert res1.interrupted is True
    assert res1.synced == 2

    container.fault_controller.clear_sync_breakpoint()
    res2 = container.sync.sync_pending(batch_size=10, bypass_retry_backoff=True)
    assert res2.interrupted is False
    assert res2.synced == 4

    summary = container.edge.get_status_summary()
    assert summary["synced_transactions"] == 6
    assert summary["pending_sync_queue"] == 0


def test_conflict_resolution_protects_newer_cloud_state_unless_emergency(container):
    # First sync v2 record to cloud
    container.edge.accept_transaction(
        TransactionCreateRequest(
            entity_type=EntityType.PRESCRIPTION_DISPATCH,
            entity_id="SYN-RX-500",
            version=2,
            payload={"synthetic": True, "dose_mg": 50},
        )
    )
    container.sync.sync_pending(bypass_retry_backoff=True)

    # Stale v1 update without emergency override -> server wins, no overwrite
    container.edge.accept_transaction(
        TransactionCreateRequest(
            entity_type=EntityType.PRESCRIPTION_DISPATCH,
            entity_id="SYN-RX-500",
            version=1,
            emergency_override=False,
            payload={"synthetic": True, "dose_mg": 10},
        )
    )
    res = container.sync.sync_pending(bypass_retry_backoff=True)
    assert res.conflicts_detected == 1
    assert res.conflicts_resolved == 1

    with container.db.primary_session() as cloud_sess:
        rec = cloud_sess.execute(
            select(CloudRecord).where(CloudRecord.entity_id == "SYN-RX-500")
        ).scalar_one()
        assert '"dose_mg":50' in rec.payload_json or '"dose_mg": 50' in rec.payload_json

    # Emergency override v1 -> allowed to override safely with audit
    container.edge.accept_transaction(
        TransactionCreateRequest(
            entity_type=EntityType.PRESCRIPTION_DISPATCH,
            entity_id="SYN-RX-500",
            version=1,
            emergency_override=True,
            payload={"synthetic": True, "dose_mg": 100},
        )
    )
    res_em = container.sync.sync_pending(bypass_retry_backoff=True)
    assert res_em.conflicts_detected == 1
    conflicts = container.sync.list_conflicts()
    assert conflicts[0].resolution == "EMERGENCY_OVERRIDE_APPLIED"
