"""Module A: Edge Continuity Engine.

Guarantees local-first operational continuity when primary cloud, database,
network, queue, or storage infrastructure is unavailable.
"""

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select

from backend.config import Settings
from backend.database import DatabaseManager
from backend.fault_state import FaultController
from backend.models import (
    EdgeEventLog,
    EdgeSyncQueueItem,
    EdgeTransaction,
    SyncQueueStatus,
    TransactionCreateRequest,
    TransactionStatus,
)


def compute_payload_checksum(payload: dict[str, Any]) -> str:
    """Compute deterministic SHA-256 digest of canonical JSON payload."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class IdempotencyPayloadMismatchError(ValueError):
    """Raised when an idempotency key is reused with a different payload."""


class EdgeContinuityEngine:
    """Local operational continuity layer with WAL persistence and durable sync outbox."""

    def __init__(
        self,
        settings: Settings,
        db: DatabaseManager,
        fault_controller: FaultController,
    ) -> None:
        self.settings = settings
        self.db = db
        self.fault_controller = fault_controller

    def _next_sequence_number(self, session) -> int:
        max_seq = session.execute(select(func.max(EdgeTransaction.sequence_number))).scalar()
        return int(max_seq or 0) + 1

    def log_event(
        self,
        event_type: str,
        message: str,
        severity: str = "INFO",
        actor: str = "edge-engine",
        metadata: dict[str, Any] | None = None,
    ) -> None:
        with self.db.edge_session() as session:
            entry = EdgeEventLog(
                event_id=f"evt-{uuid.uuid4().hex[:12]}",
                event_type=event_type,
                severity=severity,
                actor=actor,
                message=message,
                metadata_json=json.dumps(metadata or {}, default=str),
            )
            session.add(entry)

    def accept_transaction(self, req: TransactionCreateRequest) -> tuple[EdgeTransaction, bool]:
        """Accept a clinical/operational transaction locally, even offline.

        Returns (transaction, is_duplicate_replay).
        Never silently drops valid transactions when cloud services are down.
        """
        checksum = compute_payload_checksum(req.payload)
        idem_key = req.idempotency_key or (
            f"idem-{self.settings.facility_id}-{req.entity_type.value}-"
            f"{req.entity_id}-v{req.version}-{checksum[:16]}"
        )
        cloud_reachable = (
            self.fault_controller.is_cloud_reachable()
            and self.fault_controller.is_primary_db_available()
            and self.fault_controller.is_primary_api_available()
        )
        accepted_offline = not cloud_reachable

        with self.db.edge_session() as session:
            existing = session.execute(
                select(EdgeTransaction).where(EdgeTransaction.idempotency_key == idem_key)
            ).scalar_one_or_none()

            if existing is not None:
                if existing.payload_checksum != checksum:
                    raise IdempotencyPayloadMismatchError(
                        f"Idempotency key '{idem_key}' already bound to a different payload checksum"
                    )
                session.add(
                    EdgeEventLog(
                        event_id=f"evt-{uuid.uuid4().hex[:12]}",
                        event_type="EDGE_IDEMPOTENT_REPLAY",
                        severity="WARNING",
                        actor="edge-engine",
                        message=f"Duplicate transaction suppressed at edge for key {idem_key}",
                        metadata_json=json.dumps(
                            {
                                "transaction_id": existing.transaction_id,
                                "idempotency_key": idem_key,
                            }
                        ),
                    )
                )
                return existing, True

            seq = self._next_sequence_number(session)
            tx_id = f"tx-{uuid.uuid4().hex[:16]}"
            now = datetime.now(UTC)

            tx = EdgeTransaction(
                transaction_id=tx_id,
                idempotency_key=idem_key,
                facility_id=self.settings.facility_id,
                source_node=self.settings.edge_node_id,
                entity_type=req.entity_type.value,
                entity_id=req.entity_id,
                sequence_number=seq,
                version=req.version,
                priority=req.priority.value,
                emergency_override=req.emergency_override,
                payload_json=json.dumps(req.payload, sort_keys=True, default=str),
                payload_checksum=checksum,
                status=TransactionStatus.QUEUED_FOR_SYNC.value,
                accepted_offline=accepted_offline,
                created_at=now,
                updated_at=now,
            )
            queue_item = EdgeSyncQueueItem(
                transaction_id=tx_id,
                idempotency_key=idem_key,
                sequence_number=seq,
                queue_status=SyncQueueStatus.PENDING.value,
                retry_count=0,
                created_at=now,
                updated_at=now,
            )
            log_entry = EdgeEventLog(
                event_id=f"evt-{uuid.uuid4().hex[:12]}",
                event_type="TRANSACTION_ACCEPTED_LOCAL",
                severity="INFO" if not accepted_offline else "WARNING",
                actor="edge-engine",
                message=(
                    f"Accepted {req.entity_type.value} ({req.entity_id}) seq={seq} "
                    f"mode={'OFFLINE_AUTONOMOUS' if accepted_offline else 'ONLINE_QUEUED'}"
                ),
                metadata_json=json.dumps(
                    {
                        "transaction_id": tx_id,
                        "entity_id": req.entity_id,
                        "sequence_number": seq,
                        "accepted_offline": accepted_offline,
                    }
                ),
            )
            session.add(tx)
            session.add(queue_item)
            session.add(log_entry)
            session.flush()
            return tx, False

    def list_transactions(
        self, limit: int = 100, status: str | None = None
    ) -> list[EdgeTransaction]:
        with self.db.edge_session() as session:
            stmt = (
                select(EdgeTransaction)
                .order_by(EdgeTransaction.sequence_number.desc())
                .limit(limit)
            )
            if status:
                stmt = (
                    select(EdgeTransaction)
                    .where(EdgeTransaction.status == status)
                    .order_by(EdgeTransaction.sequence_number.desc())
                    .limit(limit)
                )
            return list(session.execute(stmt).scalars().all())

    def get_queue_items(self, statuses: list[str] | None = None) -> list[EdgeSyncQueueItem]:
        with self.db.edge_session() as session:
            stmt = select(EdgeSyncQueueItem).order_by(EdgeSyncQueueItem.sequence_number.asc())
            if statuses:
                stmt = stmt.where(EdgeSyncQueueItem.queue_status.in_(statuses))
            return list(session.execute(stmt).scalars().all())

    def list_event_logs(self, limit: int = 100) -> list[EdgeEventLog]:
        with self.db.edge_session() as session:
            stmt = select(EdgeEventLog).order_by(EdgeEventLog.id.desc()).limit(limit)
            return list(session.execute(stmt).scalars().all())

    def get_status_summary(self) -> dict[str, Any]:
        with self.db.edge_session() as session:
            total = session.execute(select(func.count(EdgeTransaction.id))).scalar() or 0
            offline_accepted = (
                session.execute(
                    select(func.count(EdgeTransaction.id)).where(
                        EdgeTransaction.accepted_offline.is_(True)
                    )
                ).scalar()
                or 0
            )
            synced = (
                session.execute(
                    select(func.count(EdgeTransaction.id)).where(
                        EdgeTransaction.status.in_(
                            [
                                TransactionStatus.SYNCED_CLOUD.value,
                                TransactionStatus.CONFLICT_RESOLVED.value,
                            ]
                        )
                    )
                ).scalar()
                or 0
            )
            pending_queue = (
                session.execute(
                    select(func.count(EdgeSyncQueueItem.id)).where(
                        EdgeSyncQueueItem.queue_status.in_(
                            [SyncQueueStatus.PENDING.value, SyncQueueStatus.RETRY_WAIT.value]
                        )
                    )
                ).scalar()
                or 0
            )
            dlq_count = (
                session.execute(
                    select(func.count(EdgeSyncQueueItem.id)).where(
                        EdgeSyncQueueItem.queue_status.in_(
                            [SyncQueueStatus.FAILED_ISOLATED.value, SyncQueueStatus.DLQ.value]
                        )
                    )
                ).scalar()
                or 0
            )
            conflicts = (
                session.execute(
                    select(func.count(EdgeTransaction.id)).where(
                        EdgeTransaction.status == TransactionStatus.CONFLICT_DETECTED.value
                    )
                ).scalar()
                or 0
            )

        return {
            "facility_id": self.settings.facility_id,
            "edge_node_id": self.settings.edge_node_id,
            "edge_db_healthy": self.db.ping_edge(),
            "cloud_reachable": self.fault_controller.is_cloud_reachable(),
            "operational_mode": (
                "ONLINE_SYNCED"
                if self.fault_controller.is_cloud_reachable()
                and self.fault_controller.is_primary_db_available()
                else "OFFLINE_EDGE_CONTINUITY"
            ),
            "total_transactions": int(total),
            "offline_accepted_transactions": int(offline_accepted),
            "synced_transactions": int(synced),
            "pending_sync_queue": int(pending_queue),
            "failed_or_dlq_count": int(dlq_count),
            "unresolved_conflicts": int(conflicts),
        }
