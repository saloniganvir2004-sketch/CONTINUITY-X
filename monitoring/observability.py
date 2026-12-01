"""Module H: Cloud & Local Observability Service."""

import json
from typing import Any, Dict, List
from sqlalchemy import func, select

from backend.config import Settings
from backend.database import DatabaseManager
from backend.models import (
    BackupManifest,
    EdgeSyncQueueItem,
    EdgeTransaction,
    FailoverEvent,
    HealthSnapshot,
    RecoveryAudit,
    SyncQueueStatus,
    TransactionStatus,
)
from cloud.aws_adapter import CloudAdapter


class ObservabilityService:
    """Aggregates operational telemetry from local stores and optionally pushes to CloudWatch."""

    def __init__(
        self,
        settings: Settings,
        db: DatabaseManager,
        cloud_adapter: CloudAdapter,
    ) -> None:
        self.settings = settings
        self.db = db
        self.cloud_adapter = cloud_adapter

    def get_metrics_summary(self) -> Dict[str, Any]:
        with self.db.edge_session() as edge_sess:
            total_tx = int(edge_sess.execute(select(func.count(EdgeTransaction.id))).scalar() or 0)
            failed_tx = int(
                edge_sess.execute(
                    select(func.count(EdgeTransaction.id)).where(
                        EdgeTransaction.status.in_(
                            [TransactionStatus.FAILED_ISOLATED.value, TransactionStatus.DLQ.value]
                        )
                    )
                ).scalar()
                or 0
            )
            queue_depth = int(
                edge_sess.execute(
                    select(func.count(EdgeSyncQueueItem.id)).where(
                        EdgeSyncQueueItem.queue_status.in_(
                            [SyncQueueStatus.PENDING.value, SyncQueueStatus.RETRY_WAIT.value]
                        )
                    )
                ).scalar()
                or 0
            )

        with self.db.primary_session() as cloud_sess:
            snapshots = list(
                cloud_sess.execute(
                    select(HealthSnapshot).order_by(HealthSnapshot.id.desc()).limit(100)
                )
                .scalars()
                .all()
            )
            failover_count = int(
                cloud_sess.execute(select(func.count(FailoverEvent.id))).scalar() or 0
            )
            backup_count = int(
                cloud_sess.execute(select(func.count(BackupManifest.id))).scalar() or 0
            )
            verified_backups = int(
                cloud_sess.execute(
                    select(func.count(BackupManifest.id)).where(BackupManifest.verified.is_(True))
                ).scalar()
                or 0
            )
            recoveries = list(
                cloud_sess.execute(
                    select(RecoveryAudit).order_by(RecoveryAudit.id.desc()).limit(25)
                )
                .scalars()
                .all()
            )

        healthy_snaps = sum(1 for s in snapshots if s.overall_status == "HEALTHY")
        availability_pct = (
            round((healthy_snaps / len(snapshots)) * 100.0, 2) if snapshots else 100.0
        )
        avg_latency = (
            round(sum(s.api_latency_ms for s in snapshots) / len(snapshots), 2)
            if snapshots
            else 0.0
        )
        latest_sync_lag = snapshots[0].sync_lag_seconds if snapshots else 0.0
        avg_recovery_duration = (
            round(sum(r.measured_rto_seconds for r in recoveries) / len(recoveries), 3)
            if recoveries
            else 0.0
        )

        # Push metrics to CloudWatch only when configured in AWS mode
        cw_emitted = self.cloud_adapter.emit_metric("SyncQueueDepth", float(queue_depth))

        return {
            "availability_pct": availability_pct,
            "avg_api_latency_ms": avg_latency,
            "queue_depth": queue_depth,
            "sync_lag_seconds": latest_sync_lag,
            "total_transactions": total_tx,
            "failed_transactions": failed_tx,
            "backup_count": backup_count,
            "verified_backups": verified_backups,
            "failover_events": failover_count,
            "avg_recovery_duration_seconds": avg_recovery_duration,
            "cloudwatch_emitted": cw_emitted,
            "snapshot_count": len(snapshots),
        }

    def get_health_history(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self.db.primary_session() as cloud_sess:
            rows = list(
                cloud_sess.execute(
                    select(HealthSnapshot).order_by(HealthSnapshot.id.desc()).limit(limit)
                )
                .scalars()
                .all()
            )
        return [
            {
                "id": r.id,
                "overall_status": r.overall_status,
                "api_latency_ms": r.api_latency_ms,
                "queue_depth": r.queue_depth,
                "sync_lag_seconds": r.sync_lag_seconds,
                "transient_failures": r.transient_failures,
                "persistent_failures": r.persistent_failures,
                "recorded_at": r.recorded_at.isoformat() if r.recorded_at else None,
                "components": json.loads(r.components_json),
            }
            for r in reversed(rows)
        ]
