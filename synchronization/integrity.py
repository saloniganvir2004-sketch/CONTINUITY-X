"""Module F: Transaction Integrity Engine.

Enforces globally unique IDs, idempotent writes, replay protection,
causal sequence ordering, and cross-store consistency verification.
"""

import json
import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.database import DatabaseManager
from backend.models import (
    CloudRecord,
    EdgeTransaction,
    IdempotencyLedger,
    TransactionStatus,
)
from edge.engine import compute_payload_checksum


class TransactionIntegrityEngine:
    """Validates idempotency, replay safety, ordering, and edge-to-cloud consistency."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def verify_edge_checksum(self, tx: EdgeTransaction) -> bool:
        """Verify stored transaction payload matches its SHA-256 checksum."""
        try:
            payload = json.loads(tx.payload_json)
            return compute_payload_checksum(payload) == tx.payload_checksum
        except (ValueError, TypeError):
            return False

    def check_or_record_idempotency(
        self,
        cloud_session: Session,
        tx: EdgeTransaction,
    ) -> tuple[str, IdempotencyLedger | None]:
        """Evaluate idempotency ledger in Cloud Primary.

        Returns one of:
        - ('NEW', None)
        - ('DUPLICATE_REPLAY', ledger_entry)
        - ('CHECKSUM_MISMATCH', ledger_entry)
        """
        existing = cloud_session.execute(
            select(IdempotencyLedger).where(IdempotencyLedger.idempotency_key == tx.idempotency_key)
        ).scalar_one_or_none()

        now = datetime.now(UTC)
        if existing is None:
            ledger = IdempotencyLedger(
                idempotency_key=tx.idempotency_key,
                transaction_id=tx.transaction_id,
                payload_checksum=tx.payload_checksum,
                outcome="ACCEPTED",
                duplicate_hits=0,
                first_seen_at=now,
                last_seen_at=now,
            )
            cloud_session.add(ledger)
            return "NEW", ledger

        existing.duplicate_hits += 1
        existing.last_seen_at = now
        if existing.payload_checksum != tx.payload_checksum:
            return "CHECKSUM_MISMATCH", existing
        return "DUPLICATE_REPLAY", existing

    def verify_consistency(self) -> dict[str, Any]:
        """Compare synced Edge transactions against Cloud Primary records and ledger."""
        with self.db.edge_session() as edge_sess:
            edge_synced = list(
                edge_sess.execute(
                    select(EdgeTransaction).where(
                        EdgeTransaction.status.in_(
                            [
                                TransactionStatus.SYNCED_CLOUD.value,
                                TransactionStatus.CONFLICT_RESOLVED.value,
                            ]
                        )
                    )
                )
                .scalars()
                .all()
            )
            total_edge = edge_sess.execute(select(func.count(EdgeTransaction.id))).scalar() or 0
            checksum_valid = sum(1 for tx in edge_synced if self.verify_edge_checksum(tx))

        with self.db.primary_session() as cloud_sess:
            cloud_records = list(cloud_sess.execute(select(CloudRecord)).scalars().all())
            ledger_entries = list(cloud_sess.execute(select(IdempotencyLedger)).scalars().all())
            ledger_keys = {entry.idempotency_key for entry in ledger_entries}
            duplicate_suppressed = sum(entry.duplicate_hits for entry in ledger_entries)

        missing_in_ledger = [
            tx.transaction_id for tx in edge_synced if tx.idempotency_key not in ledger_keys
        ]
        cloud_checksum_valid = 0
        for rec in cloud_records:
            try:
                if compute_payload_checksum(json.loads(rec.payload_json)) == rec.payload_checksum:
                    cloud_checksum_valid += 1
            except Exception as exc:  # noqa: BLE001
                logger.debug("Optional operation failed: %s", exc)

        consistent = (
            len(missing_in_ledger) == 0
            and checksum_valid == len(edge_synced)
            and cloud_checksum_valid == len(cloud_records)
        )

        return {
            "consistent": consistent,
            "total_edge_transactions": int(total_edge),
            "edge_synced_count": len(edge_synced),
            "edge_checksum_valid_count": checksum_valid,
            "cloud_record_count": len(cloud_records),
            "cloud_checksum_valid_count": cloud_checksum_valid,
            "idempotency_ledger_entries": len(ledger_entries),
            "duplicate_replays_suppressed": int(duplicate_suppressed),
            "missing_in_cloud_ledger": missing_in_ledger,
        }


logger = logging.getLogger(__name__)
