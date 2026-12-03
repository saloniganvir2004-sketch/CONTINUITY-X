"""Module B: Cloud Synchronization Engine.

Performs reliable, checkpointed, batch and incremental synchronization from
Edge local outbox to Cloud Primary with idempotency, exponential backoff,
failed-event isolation, and explicit conflict resolution.
"""

import json
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from backend.config import Settings
from backend.database import DatabaseManager
from backend.fault_state import FaultController
from backend.models import (
    CloudRecord,
    ConflictRecord,
    EdgeEventLog,
    EdgeSyncQueueItem,
    EdgeTransaction,
    SyncCheckpoint,
    SyncQueueStatus,
    SyncResult,
    TransactionStatus,
)
from cloud.aws_adapter import CloudAdapter, CloudUnavailableError
from synchronization.integrity import TransactionIntegrityEngine


class CloudSynchronizationEngine:
    """Orchestrates safe local-to-cloud synchronization with checkpoints and conflict resolution."""

    def __init__(
        self,
        settings: Settings,
        db: DatabaseManager,
        fault_controller: FaultController,
        cloud_adapter: CloudAdapter,
        integrity_engine: TransactionIntegrityEngine,
    ) -> None:
        self.settings = settings
        self.db = db
        self.fault_controller = fault_controller
        self.cloud_adapter = cloud_adapter
        self.integrity = integrity_engine

    def _ensure_utc(self, dt: datetime) -> datetime:
        if dt.tzinfo is None:
            return dt.replace(tzinfo=UTC)
        return dt

    def _resolve_conflict(
        self,
        cloud_session,
        tx: EdgeTransaction,
        existing_record: CloudRecord,
    ) -> dict[str, Any]:
        """Apply explicit conflict resolution policy without blindly overwriting newer data."""
        policy = self.settings.conflict_policy
        tx_created = self._ensure_utc(tx.created_at)
        rec_updated = self._ensure_utc(existing_record.record_updated_at)

        is_stale_version = tx.version < existing_record.version
        is_older_timestamp = tx.version == existing_record.version and tx_created < rec_updated

        if not is_stale_version and not is_older_timestamp:
            # Clean forward progression (newer version or newer timestamp on same version)
            existing_record.version = max(existing_record.version + 1, tx.version)
            existing_record.last_transaction_id = tx.transaction_id
            existing_record.last_sequence_number = tx.sequence_number
            existing_record.payload_json = tx.payload_json
            existing_record.payload_checksum = tx.payload_checksum
            existing_record.emergency_override = tx.emergency_override
            existing_record.record_updated_at = tx_created
            existing_record.synced_at = datetime.now(UTC)
            return {"conflict": False, "resolved": True, "resolution": "FORWARD_UPDATE"}

        # Explicit conflict detected
        conflict_id = f"cfl-{uuid.uuid4().hex[:12]}"
        if policy == "manual_escalation":
            conflict = ConflictRecord(
                conflict_id=conflict_id,
                transaction_id=tx.transaction_id,
                entity_type=tx.entity_type,
                entity_id=tx.entity_id,
                policy_applied=policy,
                resolution="ESCALATED_MANUAL_REVIEW",
                incoming_version=tx.version,
                existing_version=existing_record.version,
                incoming_payload_json=tx.payload_json,
                existing_payload_json=existing_record.payload_json,
                resolved=False,
                notes="Held for operator review: incoming update older/lower version than cloud record.",
            )
            cloud_session.add(conflict)
            return {
                "conflict": True,
                "resolved": False,
                "conflict_id": conflict_id,
                "resolution": "ESCALATED_MANUAL_REVIEW",
            }

        if policy == "server_wins_unless_emergency_override":
            if tx.emergency_override and not existing_record.emergency_override:
                resolution = "EMERGENCY_OVERRIDE_APPLIED"
                existing_record.version = existing_record.version + 1
                existing_record.last_transaction_id = tx.transaction_id
                existing_record.last_sequence_number = tx.sequence_number
                existing_record.payload_json = tx.payload_json
                existing_record.payload_checksum = tx.payload_checksum
                existing_record.emergency_override = True
                existing_record.record_updated_at = datetime.now(UTC)
                existing_record.synced_at = datetime.now(UTC)
                notes = "Clinical emergency override applied over non-emergency cloud record."
            else:
                resolution = "SERVER_RECORD_PRESERVED"
                notes = "Protected newer cloud state; stale edge update audited without overwrite."
        else:  # latest_timestamp_wins
            if tx_created > rec_updated:
                resolution = "INCOMING_LATEST_TIMESTAMP_APPLIED"
                existing_record.version = existing_record.version + 1
                existing_record.last_transaction_id = tx.transaction_id
                existing_record.last_sequence_number = tx.sequence_number
                existing_record.payload_json = tx.payload_json
                existing_record.payload_checksum = tx.payload_checksum
                existing_record.record_updated_at = tx_created
                existing_record.synced_at = datetime.now(UTC)
                notes = "Incoming record timestamp was newer."
            else:
                resolution = "SERVER_RECORD_PRESERVED"
                notes = "Cloud record timestamp was newer; incoming stale record preserved in audit only."

        conflict = ConflictRecord(
            conflict_id=conflict_id,
            transaction_id=tx.transaction_id,
            entity_type=tx.entity_type,
            entity_id=tx.entity_id,
            policy_applied=policy,
            resolution=resolution,
            incoming_version=tx.version,
            existing_version=existing_record.version,
            incoming_payload_json=tx.payload_json,
            existing_payload_json=existing_record.payload_json,
            resolved=True,
            notes=notes,
        )
        cloud_session.add(conflict)
        return {
            "conflict": True,
            "resolved": True,
            "conflict_id": conflict_id,
            "resolution": resolution,
        }

    def sync_pending(
        self, batch_size: int | None = None, bypass_retry_backoff: bool = False
    ) -> SyncResult:
        """Synchronize pending transactions in causal sequence order."""
        started = time.perf_counter()
        batch_limit = batch_size or self.settings.sync_batch_size
        batch_id = f"sync-{uuid.uuid4().hex[:12]}"
        fault_state = self.fault_controller.get_state()

        if not self.fault_controller.is_cloud_reachable():
            return SyncResult(
                batch_id=batch_id,
                attempted=0,
                synced=0,
                deduplicated=0,
                conflicts_detected=0,
                conflicts_resolved=0,
                failed_isolated=0,
                dlq_moved=0,
                interrupted=False,
                message="Cloud unreachable (internet/region outage); transactions remain safe in edge queue.",
            )

        if not self.fault_controller.is_primary_db_available():
            return SyncResult(
                batch_id=batch_id,
                attempted=0,
                synced=0,
                deduplicated=0,
                conflicts_detected=0,
                conflicts_resolved=0,
                failed_isolated=0,
                dlq_moved=0,
                interrupted=False,
                message="Primary Cloud DB unavailable; transactions retained in edge queue.",
            )

        if fault_state.sync_interrupted:
            return SyncResult(
                batch_id=batch_id,
                attempted=0,
                synced=0,
                deduplicated=0,
                conflicts_detected=0,
                conflicts_resolved=0,
                failed_isolated=0,
                dlq_moved=0,
                interrupted=True,
                message="Synchronization interrupted by fault flag; resume safe from checkpoint.",
            )

        if fault_state.injected_latency_ms > 0:
            time.sleep(min(fault_state.injected_latency_ms / 1000.0, 1.5))

        now = datetime.now(UTC)
        with self.db.edge_session() as edge_sess:
            q_items = list(
                edge_sess.execute(
                    select(EdgeSyncQueueItem)
                    .where(
                        EdgeSyncQueueItem.queue_status.in_(
                            [SyncQueueStatus.PENDING.value, SyncQueueStatus.RETRY_WAIT.value]
                        )
                    )
                    .order_by(EdgeSyncQueueItem.sequence_number.asc())
                    .limit(batch_limit)
                )
                .scalars()
                .all()
            )
            eligible_tx_ids: list[str] = []
            for item in q_items:
                if (
                    bypass_retry_backoff
                    or item.next_retry_at is None
                    or self._ensure_utc(item.next_retry_at) <= now
                ):
                    eligible_tx_ids.append(item.transaction_id)

        if not eligible_tx_ids:
            return SyncResult(
                batch_id=batch_id,
                attempted=0,
                synced=0,
                deduplicated=0,
                conflicts_detected=0,
                conflicts_resolved=0,
                failed_isolated=0,
                dlq_moved=0,
                interrupted=False,
                message="No pending transactions due for synchronization.",
            )

        synced = 0
        deduplicated = 0
        conflicts_detected = 0
        conflicts_resolved = 0
        failed_isolated = 0
        dlq_moved = 0
        interrupted = False
        last_synced_seq = 0
        details: list[dict[str, Any]] = []

        interrupt_after = fault_state.interrupt_sync_after_n

        for idx, tx_id in enumerate(eligible_tx_ids):
            if interrupt_after is not None and idx >= interrupt_after:
                interrupted = True
                self.fault_controller.inject(sync_interrupted=True)
                break

            with self.db.edge_session() as edge_sess:
                tx = edge_sess.execute(
                    select(EdgeTransaction).where(EdgeTransaction.transaction_id == tx_id)
                ).scalar_one()
                q_item = edge_sess.execute(
                    select(EdgeSyncQueueItem).where(EdgeSyncQueueItem.transaction_id == tx_id)
                ).scalar_one()

                if not self.integrity.verify_edge_checksum(tx):
                    q_item.queue_status = SyncQueueStatus.FAILED_ISOLATED.value
                    q_item.last_error = "Local payload checksum verification failed"
                    tx.status = TransactionStatus.FAILED_ISOLATED.value
                    failed_isolated += 1
                    details.append({"transaction_id": tx_id, "outcome": "FAILED_CHECKSUM"})
                    continue

            try:
                # Optional queue event emission (non-blocking warning if queue down unless strict)
                queue_emitted = False
                try:
                    self.cloud_adapter.publish_queue_event(
                        tx.transaction_id,
                        {
                            "transaction_id": tx.transaction_id,
                            "idempotency_key": tx.idempotency_key,
                            "entity_type": tx.entity_type,
                            "entity_id": tx.entity_id,
                            "sequence_number": tx.sequence_number,
                        },
                    )
                    queue_emitted = True
                except CloudUnavailableError:
                    # Queue outage: we still persist to Cloud Primary if DB is reachable,
                    # or record retry if queue-only failure is being tested.
                    queue_emitted = False

                with self.db.primary_session() as cloud_sess:
                    idem_status, _ = self.integrity.check_or_record_idempotency(cloud_sess, tx)

                    if idem_status == "CHECKSUM_MISMATCH":
                        with self.db.edge_session() as edge_sess:
                            tx_e = edge_sess.execute(
                                select(EdgeTransaction).where(
                                    EdgeTransaction.transaction_id == tx_id
                                )
                            ).scalar_one()
                            q_e = edge_sess.execute(
                                select(EdgeSyncQueueItem).where(
                                    EdgeSyncQueueItem.transaction_id == tx_id
                                )
                            ).scalar_one()
                            tx_e.status = TransactionStatus.FAILED_ISOLATED.value
                            q_e.queue_status = SyncQueueStatus.FAILED_ISOLATED.value
                            q_e.last_error = "Idempotency key collision with mismatched payload"
                        failed_isolated += 1
                        details.append({"transaction_id": tx_id, "outcome": "CHECKSUM_MISMATCH"})
                        continue

                    if idem_status == "DUPLICATE_REPLAY":
                        deduplicated += 1
                        with self.db.edge_session() as edge_sess:
                            tx_e = edge_sess.execute(
                                select(EdgeTransaction).where(
                                    EdgeTransaction.transaction_id == tx_id
                                )
                            ).scalar_one()
                            q_e = edge_sess.execute(
                                select(EdgeSyncQueueItem).where(
                                    EdgeSyncQueueItem.transaction_id == tx_id
                                )
                            ).scalar_one()
                            tx_e.status = TransactionStatus.SYNCED_CLOUD.value
                            tx_e.synced_at = datetime.now(UTC)
                            q_e.queue_status = SyncQueueStatus.COMPLETED.value
                        last_synced_seq = max(last_synced_seq, tx.sequence_number)
                        details.append({"transaction_id": tx_id, "outcome": "DEDUPLICATED"})
                        continue

                    # NEW idempotent write -> upsert CloudRecord with conflict evaluation
                    existing_rec = cloud_sess.execute(
                        select(CloudRecord).where(CloudRecord.entity_id == tx.entity_id)
                    ).scalar_one_or_none()

                    final_tx_status = TransactionStatus.SYNCED_CLOUD.value
                    resolution_info = {"conflict": False, "resolved": True, "resolution": "CREATED"}

                    if existing_rec is None:
                        cloud_sess.add(
                            CloudRecord(
                                entity_type=tx.entity_type,
                                entity_id=tx.entity_id,
                                facility_id=tx.facility_id,
                                version=tx.version,
                                last_transaction_id=tx.transaction_id,
                                last_sequence_number=tx.sequence_number,
                                payload_json=tx.payload_json,
                                payload_checksum=tx.payload_checksum,
                                emergency_override=tx.emergency_override,
                                record_updated_at=self._ensure_utc(tx.created_at),
                                synced_at=datetime.now(UTC),
                            )
                        )
                    else:
                        resolution_info = self._resolve_conflict(cloud_sess, tx, existing_rec)
                        if resolution_info["conflict"]:
                            conflicts_detected += 1
                            if resolution_info["resolved"]:
                                conflicts_resolved += 1
                                final_tx_status = TransactionStatus.CONFLICT_RESOLVED.value
                            else:
                                final_tx_status = TransactionStatus.CONFLICT_DETECTED.value

                with self.db.edge_session() as edge_sess:
                    tx_e = edge_sess.execute(
                        select(EdgeTransaction).where(EdgeTransaction.transaction_id == tx_id)
                    ).scalar_one()
                    q_e = edge_sess.execute(
                        select(EdgeSyncQueueItem).where(EdgeSyncQueueItem.transaction_id == tx_id)
                    ).scalar_one()
                    now_done = datetime.now(UTC)
                    tx_e.status = final_tx_status
                    tx_e.updated_at = now_done
                    tx_e.synced_at = now_done
                    q_e.queue_status = SyncQueueStatus.COMPLETED.value
                    q_e.updated_at = now_done
                    if not queue_emitted:
                        edge_sess.add(
                            EdgeEventLog(
                                event_id=f"evt-{uuid.uuid4().hex[:12]}",
                                event_type="SYNC_QUEUE_BYPASS_DIRECT_DB",
                                severity="WARNING",
                                actor="sync-engine",
                                message=f"SQS unavailable; synced {tx_id} directly to Cloud DB with idempotency ledger",
                                metadata_json=json.dumps({"transaction_id": tx_id}),
                            )
                        )

                synced += 1
                last_synced_seq = max(last_synced_seq, tx.sequence_number)
                details.append(
                    {
                        "transaction_id": tx_id,
                        "outcome": final_tx_status,
                        "resolution": resolution_info["resolution"],
                        "queue_emitted": queue_emitted,
                    }
                )

            except Exception as exc:  # noqa: BLE001
                with self.db.edge_session() as edge_sess:
                    q_e = edge_sess.execute(
                        select(EdgeSyncQueueItem).where(EdgeSyncQueueItem.transaction_id == tx_id)
                    ).scalar_one()
                    tx_e = edge_sess.execute(
                        select(EdgeTransaction).where(EdgeTransaction.transaction_id == tx_id)
                    ).scalar_one()
                    q_e.retry_count += 1
                    q_e.last_error = str(exc)
                    q_e.updated_at = datetime.now(UTC)
                    if q_e.retry_count >= self.settings.sync_max_retries:
                        q_e.queue_status = SyncQueueStatus.DLQ.value
                        tx_e.status = TransactionStatus.DLQ.value
                        dlq_moved += 1
                    else:
                        backoff = min(2**q_e.retry_count, 60)
                        q_e.queue_status = SyncQueueStatus.RETRY_WAIT.value
                        q_e.next_retry_at = datetime.now(UTC) + timedelta(seconds=backoff)
                        failed_isolated += 1
                details.append(
                    {"transaction_id": tx_id, "outcome": "RETRY_OR_DLQ", "error": str(exc)}
                )

        # Persist checkpoint in Cloud Primary
        with self.db.primary_session() as cloud_sess:
            cloud_sess.add(
                SyncCheckpoint(
                    checkpoint_id=batch_id,
                    facility_id=self.settings.facility_id,
                    last_synced_seq=last_synced_seq,
                    batch_size=len(eligible_tx_ids),
                    synced_count=synced,
                    duplicate_count=deduplicated,
                    conflict_count=conflicts_detected,
                    status="INTERRUPTED" if interrupted else "COMPLETED",
                )
            )

        elapsed = max(time.perf_counter() - started, 1e-6)
        throughput = round((synced + deduplicated) / elapsed, 2)
        msg = (
            f"Sync interrupted after {synced + deduplicated} items; checkpoint saved at seq {last_synced_seq}."
            if interrupted
            else f"Synchronized {synced} new, {deduplicated} deduplicated, {conflicts_detected} conflicts."
        )

        return SyncResult(
            batch_id=batch_id,
            attempted=len(eligible_tx_ids),
            synced=synced,
            deduplicated=deduplicated,
            conflicts_detected=conflicts_detected,
            conflicts_resolved=conflicts_resolved,
            failed_isolated=failed_isolated,
            dlq_moved=dlq_moved,
            interrupted=interrupted,
            message=msg,
            throughput_tx_per_sec=throughput,
            details=details,
        )

    def replay_duplicate_check(self, transaction_id: str) -> dict[str, Any]:
        """Re-submit an existing transaction directly through the idempotency ledger to verify duplicate prevention."""
        with self.db.edge_session() as edge_sess:
            tx = edge_sess.execute(
                select(EdgeTransaction).where(EdgeTransaction.transaction_id == transaction_id)
            ).scalar_one_or_none()
            if tx is None:
                raise ValueError(f"Transaction not found: {transaction_id}")

        with self.db.primary_session() as cloud_sess:
            status, ledger = self.integrity.check_or_record_idempotency(cloud_sess, tx)
            return {
                "transaction_id": transaction_id,
                "idempotency_key": tx.idempotency_key,
                "ledger_result": status,
                "duplicate_hits": ledger.duplicate_hits if ledger else 0,
                "prevented_duplicate": status == "DUPLICATE_REPLAY",
            }

    def list_conflicts(self, limit: int = 50) -> list[ConflictRecord]:
        with self.db.primary_session() as cloud_sess:
            return list(
                cloud_sess.execute(
                    select(ConflictRecord).order_by(ConflictRecord.id.desc()).limit(limit)
                )
                .scalars()
                .all()
            )

    def list_checkpoints(self, limit: int = 30) -> list[SyncCheckpoint]:
        with self.db.primary_session() as cloud_sess:
            return list(
                cloud_sess.execute(
                    select(SyncCheckpoint).order_by(SyncCheckpoint.id.desc()).limit(limit)
                )
                .scalars()
                .all()
            )
