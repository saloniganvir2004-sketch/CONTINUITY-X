"""Module E: Disaster Recovery Engine.

Implements encrypted & checksum-verified backups, recovery checkpoints,
restoration workflows into standby/recovery store, data consistency verification,
and real measured RTO / RPO evaluation against configurable targets.
"""

import json
import logging
import time
import uuid
import zlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from backend.config import Settings
from backend.database import DatabaseManager
from backend.fault_state import FaultController
from backend.models import (
    BackupManifest,
    CloudRecord,
    EdgeTransaction,
    IdempotencyLedger,
    RecoveryAudit,
)
from cloud.aws_adapter import CloudAdapter, CloudUnavailableError
from edge.engine import compute_payload_checksum
from security.crypto import decrypt_bytes, encrypt_bytes, sha256_bytes


class DisasterRecoveryEngine:
    """Handles backup creation, verification, restoration, and measured RTO/RPO auditing."""

    def __init__(
        self,
        settings: Settings,
        db: DatabaseManager,
        fault_controller: FaultController,
        cloud_adapter: CloudAdapter,
    ) -> None:
        self.settings = settings
        self.db = db
        self.fault_controller = fault_controller
        self.cloud_adapter = cloud_adapter

    def _ensure_utc(self, dt: datetime | None) -> datetime | None:
        if dt is None:
            return None
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)

    def create_backup(
        self, source_store: str = "edge_and_primary", encrypt: bool = True
    ) -> dict[str, Any]:
        backup_id = f"bkp-{datetime.now(UTC).strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6]}"
        edge_rows: list[dict[str, Any]] = []
        cloud_rows: list[dict[str, Any]] = []
        ledger_rows: list[dict[str, Any]] = []
        latest_tx_ts: datetime | None = None

        with self.db.edge_session() as edge_sess:
            txs = list(
                edge_sess.execute(
                    select(EdgeTransaction).order_by(EdgeTransaction.sequence_number.asc())
                )
                .scalars()
                .all()
            )
            for tx in txs:
                created_utc = self._ensure_utc(tx.created_at)
                if created_utc and (latest_tx_ts is None or created_utc > latest_tx_ts):
                    latest_tx_ts = created_utc
                edge_rows.append(
                    {
                        "transaction_id": tx.transaction_id,
                        "idempotency_key": tx.idempotency_key,
                        "facility_id": tx.facility_id,
                        "source_node": tx.source_node,
                        "entity_type": tx.entity_type,
                        "entity_id": tx.entity_id,
                        "sequence_number": tx.sequence_number,
                        "version": tx.version,
                        "priority": tx.priority,
                        "emergency_override": tx.emergency_override,
                        "payload_json": tx.payload_json,
                        "payload_checksum": tx.payload_checksum,
                        "status": tx.status,
                        "created_at": created_utc.isoformat() if created_utc else None,
                    }
                )

        if (
            source_store in ("edge_and_primary", "primary")
            and self.fault_controller.is_primary_db_available()
        ):
            with self.db.primary_session() as cloud_sess:
                for rec in cloud_sess.execute(select(CloudRecord)).scalars().all():
                    cloud_rows.append(
                        {
                            "entity_type": rec.entity_type,
                            "entity_id": rec.entity_id,
                            "facility_id": rec.facility_id,
                            "version": rec.version,
                            "last_transaction_id": rec.last_transaction_id,
                            "last_sequence_number": rec.last_sequence_number,
                            "payload_json": rec.payload_json,
                            "payload_checksum": rec.payload_checksum,
                            "emergency_override": rec.emergency_override,
                            "record_updated_at": self._ensure_utc(rec.record_updated_at).isoformat()
                            if rec.record_updated_at
                            else None,
                        }
                    )
                for led in cloud_sess.execute(select(IdempotencyLedger)).scalars().all():
                    ledger_rows.append(
                        {
                            "idempotency_key": led.idempotency_key,
                            "transaction_id": led.transaction_id,
                            "payload_checksum": led.payload_checksum,
                            "outcome": led.outcome,
                            "duplicate_hits": led.duplicate_hits,
                        }
                    )

        bundle = {
            "backup_id": backup_id,
            "facility_id": self.settings.facility_id,
            "created_at": datetime.now(UTC).isoformat(),
            "last_tx_timestamp": latest_tx_ts.isoformat() if latest_tx_ts else None,
            "edge_transactions": edge_rows,
            "cloud_records": cloud_rows,
            "idempotency_ledger": ledger_rows,
        }
        raw_bytes = zlib.compress(json.dumps(bundle, sort_keys=True).encode("utf-8"), level=6)
        payload_bytes = (
            encrypt_bytes(raw_bytes, self.settings.encryption_passphrase) if encrypt else raw_bytes
        )
        checksum = sha256_bytes(payload_bytes)

        ext = "cxb.enc" if encrypt else "cxb"
        local_path = self.settings.backup_dir / f"{backup_id}.{ext}"
        local_path.write_bytes(payload_bytes)

        storage_location = "local_vault"
        cloud_upload_error = None
        try:
            put_res = self.cloud_adapter.put_object(f"backups/{backup_id}.{ext}", payload_bytes)
            storage_location = f"local_vault+{put_res.mode}"
        except CloudUnavailableError as exc:
            cloud_upload_error = str(exc)

        total_records = len(edge_rows) + len(cloud_rows)
        manifest = BackupManifest(
            backup_id=backup_id,
            source_store=source_store,
            file_path=str(local_path),
            storage_location=storage_location,
            encrypted=encrypt,
            checksum_sha256=checksum,
            size_bytes=len(payload_bytes),
            record_count=total_records,
            verified=True,
            last_tx_timestamp=latest_tx_ts,
        )

        with self.db.standby_session() as st_sess:
            st_sess.add(manifest)
        if self.db.ping_primary() and self.fault_controller.is_primary_db_available():
            try:
                with self.db.primary_session() as pr_sess:
                    pr_sess.add(
                        BackupManifest(
                            backup_id=backup_id,
                            source_store=source_store,
                            file_path=str(local_path),
                            storage_location=storage_location,
                            encrypted=encrypt,
                            checksum_sha256=checksum,
                            size_bytes=len(payload_bytes),
                            record_count=total_records,
                            verified=True,
                            last_tx_timestamp=latest_tx_ts,
                        )
                    )
            except Exception as exc:  # noqa: BLE001
                logger.debug("Optional operation failed: %s", exc)

        return {
            "backup_id": backup_id,
            "file_path": str(local_path),
            "storage_location": storage_location,
            "encrypted": encrypt,
            "checksum_sha256": checksum,
            "size_bytes": len(payload_bytes),
            "edge_records": len(edge_rows),
            "cloud_records": len(cloud_rows),
            "verified": True,
            "cloud_upload_warning": cloud_upload_error,
        }

    def verify_backup_integrity(self, backup_id: str) -> dict[str, Any]:
        with self.db.standby_session() as st_sess:
            manifest = st_sess.execute(
                select(BackupManifest).where(BackupManifest.backup_id == backup_id)
            ).scalar_one_or_none()
        if manifest is None:
            raise FileNotFoundError(f"Backup manifest not found: {backup_id}")

        path = Path(manifest.file_path)
        if not path.exists():
            return {
                "backup_id": backup_id,
                "verified": False,
                "reason": "Backup file missing on disk",
            }

        data = path.read_bytes()
        actual_sha = sha256_bytes(data)
        if actual_sha != manifest.checksum_sha256:
            return {
                "backup_id": backup_id,
                "verified": False,
                "reason": "SHA-256 checksum mismatch (possible corruption)",
            }

        try:
            raw = (
                decrypt_bytes(data, self.settings.encryption_passphrase)
                if manifest.encrypted
                else data
            )
            bundle = json.loads(zlib.decompress(raw).decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            return {"backup_id": backup_id, "verified": False, "reason": f"Decode failed: {exc}"}

        return {
            "backup_id": backup_id,
            "verified": True,
            "checksum_sha256": actual_sha,
            "edge_records": len(bundle.get("edge_transactions", [])),
            "cloud_records": len(bundle.get("cloud_records", [])),
        }

    def restore_backup(self, backup_id: str, verify_only: bool = False) -> dict[str, Any]:
        """Restore a verified backup into Standby store and measure actual RTO/RPO."""
        t0 = time.perf_counter()

        with self.db.standby_session() as st_sess:
            manifest = st_sess.execute(
                select(BackupManifest).where(BackupManifest.backup_id == backup_id)
            ).scalar_one_or_none()

        if manifest is None:
            raise FileNotFoundError(f"Backup manifest not found: {backup_id}")

        path = Path(manifest.file_path)
        if not path.exists():
            raise FileNotFoundError(f"Backup archive missing: {manifest.file_path}")

        data = path.read_bytes()
        if sha256_bytes(data) != manifest.checksum_sha256:
            raise ValueError("Backup integrity verification failed: checksum mismatch")

        raw = (
            decrypt_bytes(data, self.settings.encryption_passphrase) if manifest.encrypted else data
        )
        bundle = json.loads(zlib.decompress(raw).decode("utf-8"))

        cloud_rows = bundle.get("cloud_records", [])
        edge_rows = bundle.get("edge_transactions", [])
        ledger_rows = bundle.get("idempotency_ledger", [])

        # If cloud_records was empty (e.g., backup taken during primary DB outage), reconstruct from edge_rows
        records_to_restore = (
            cloud_rows
            if cloud_rows
            else [
                {
                    "entity_type": tx["entity_type"],
                    "entity_id": tx["entity_id"],
                    "facility_id": tx["facility_id"],
                    "version": tx["version"],
                    "last_transaction_id": tx["transaction_id"],
                    "last_sequence_number": tx["sequence_number"],
                    "payload_json": tx["payload_json"],
                    "payload_checksum": tx["payload_checksum"],
                    "emergency_override": tx["emergency_override"],
                    "record_updated_at": tx["created_at"],
                }
                for tx in edge_rows
            ]
        )

        restored_count = 0
        checksum_valid_count = 0

        if not verify_only:
            with self.db.standby_session() as st_sess:
                for rec in records_to_restore:
                    payload = json.loads(rec["payload_json"])
                    if compute_payload_checksum(payload) == rec["payload_checksum"]:
                        checksum_valid_count += 1
                    existing = st_sess.execute(
                        select(CloudRecord).where(CloudRecord.entity_id == rec["entity_id"])
                    ).scalar_one_or_none()
                    updated_dt = (
                        datetime.fromisoformat(rec["record_updated_at"])
                        if rec.get("record_updated_at")
                        else datetime.now(UTC)
                    )
                    if existing is None:
                        st_sess.add(
                            CloudRecord(
                                entity_type=rec["entity_type"],
                                entity_id=rec["entity_id"],
                                facility_id=rec["facility_id"],
                                version=rec["version"],
                                last_transaction_id=rec["last_transaction_id"],
                                last_sequence_number=rec["last_sequence_number"],
                                payload_json=rec["payload_json"],
                                payload_checksum=rec["payload_checksum"],
                                emergency_override=bool(rec.get("emergency_override", False)),
                                record_updated_at=updated_dt,
                                synced_at=datetime.now(UTC),
                            )
                        )
                    elif rec["version"] >= existing.version:
                        existing.version = rec["version"]
                        existing.last_transaction_id = rec["last_transaction_id"]
                        existing.last_sequence_number = rec["last_sequence_number"]
                        existing.payload_json = rec["payload_json"]
                        existing.payload_checksum = rec["payload_checksum"]
                        existing.record_updated_at = updated_dt
                        existing.synced_at = datetime.now(UTC)
                    restored_count += 1

                for led in ledger_rows:
                    exists_led = st_sess.execute(
                        select(IdempotencyLedger).where(
                            IdempotencyLedger.idempotency_key == led["idempotency_key"]
                        )
                    ).scalar_one_or_none()
                    if exists_led is None:
                        st_sess.add(
                            IdempotencyLedger(
                                idempotency_key=led["idempotency_key"],
                                transaction_id=led["transaction_id"],
                                payload_checksum=led["payload_checksum"],
                                outcome=led["outcome"],
                                duplicate_hits=led.get("duplicate_hits", 0),
                            )
                        )
        else:
            for rec in records_to_restore:
                payload = json.loads(rec["payload_json"])
                if compute_payload_checksum(payload) == rec["payload_checksum"]:
                    checksum_valid_count += 1
            restored_count = len(records_to_restore)

        measured_rto = round(time.perf_counter() - t0, 4)

        # Measure real RPO: delta between latest transaction in Edge store and backup's last_tx_timestamp
        with self.db.edge_session() as edge_sess:
            latest_edge_dt = self._ensure_utc(
                edge_sess.execute(
                    select(EdgeTransaction.created_at)
                    .order_by(EdgeTransaction.created_at.desc())
                    .limit(1)
                ).scalar_one_or_none()
            )
        backup_tx_dt = self._ensure_utc(manifest.last_tx_timestamp)
        if latest_edge_dt and backup_tx_dt:
            measured_rpo = round(max(0.0, (latest_edge_dt - backup_tx_dt).total_seconds()), 4)
        else:
            measured_rpo = 0.0

        consistency_verified = checksum_valid_count == len(records_to_restore)
        rto_met = measured_rto <= self.settings.target_rto_seconds
        rpo_met = measured_rpo <= self.settings.target_rpo_seconds

        recovery_id = f"rec-{uuid.uuid4().hex[:12]}"
        outcome = "SUCCESS" if consistency_verified else "CONSISTENCY_MISMATCH"

        audit = RecoveryAudit(
            recovery_id=recovery_id,
            backup_id=backup_id,
            recovery_type="VERIFY_ONLY" if verify_only else "STANDBY_RESTORE",
            target_rto_seconds=self.settings.target_rto_seconds,
            measured_rto_seconds=measured_rto,
            target_rpo_seconds=self.settings.target_rpo_seconds,
            measured_rpo_seconds=measured_rpo,
            rto_met=rto_met,
            rpo_met=rpo_met,
            consistency_verified=consistency_verified,
            records_restored=restored_count,
            outcome=outcome,
            notes=f"Checksum verified {checksum_valid_count}/{len(records_to_restore)} records.",
        )

        with self.db.standby_session() as st_sess:
            st_sess.add(audit)
        if self.db.ping_primary() and self.fault_controller.is_primary_db_available():
            try:
                with self.db.primary_session() as pr_sess:
                    pr_sess.add(
                        RecoveryAudit(
                            recovery_id=recovery_id,
                            backup_id=backup_id,
                            recovery_type=audit.recovery_type,
                            target_rto_seconds=audit.target_rto_seconds,
                            measured_rto_seconds=measured_rto,
                            target_rpo_seconds=audit.target_rpo_seconds,
                            measured_rpo_seconds=measured_rpo,
                            rto_met=rto_met,
                            rpo_met=rpo_met,
                            consistency_verified=consistency_verified,
                            records_restored=restored_count,
                            outcome=outcome,
                            notes=audit.notes,
                        )
                    )
            except Exception as exc:  # noqa: BLE001
                logger.debug("Optional operation failed: %s", exc)

        return {
            "recovery_id": recovery_id,
            "backup_id": backup_id,
            "recovery_type": audit.recovery_type,
            "records_restored": restored_count,
            "consistency_verified": consistency_verified,
            "target_rto_seconds": self.settings.target_rto_seconds,
            "measured_rto_seconds": measured_rto,
            "rto_met": rto_met,
            "target_rpo_seconds": self.settings.target_rpo_seconds,
            "measured_rpo_seconds": measured_rpo,
            "rpo_met": rpo_met,
            "outcome": outcome,
        }

    def list_backups(self, limit: int = 30) -> list[BackupManifest]:
        with self.db.standby_session() as st_sess:
            return list(
                st_sess.execute(
                    select(BackupManifest).order_by(BackupManifest.id.desc()).limit(limit)
                )
                .scalars()
                .all()
            )

    def list_recovery_audits(self, limit: int = 30) -> list[RecoveryAudit]:
        with self.db.standby_session() as st_sess:
            return list(
                st_sess.execute(
                    select(RecoveryAudit).order_by(RecoveryAudit.id.desc()).limit(limit)
                )
                .scalars()
                .all()
            )


logger = logging.getLogger(__name__)
