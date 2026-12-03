"""Section 5: Intelligent Recovery Engine.

Deterministic, rule-based operational recovery decision system with explainable
multi-factor scoring and a statistical failure-trend hook designed for future
ML-assisted failure prediction without superficial or fabricated AI claims.
"""

import logging
from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy import func, select

from backend.config import Settings
from backend.database import DatabaseManager
from backend.models import (
    BackupManifest,
    EdgeSyncQueueItem,
    HealthSnapshot,
    SyncQueueStatus,
)


@dataclass
class RecoveryEvaluation:
    failure_category: str
    service_criticality: str
    recommended_action: str
    recovery_eligible: bool
    requires_human_approval: bool
    data_loss_risk: str  # LOW | MEDIUM | HIGH
    recovery_cost_tier: str  # ZERO_LOCAL | LOW | MEDIUM | HIGH
    available_verified_backup_id: str | None
    pending_sync_count: int
    retry_exhausted_count: int
    reasoning: list[str]
    anomaly_trend_score: float  # Deterministic statistical trend score (0.0 - 1.0)
    prediction_method: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class IntelligentRecoveryEngine:
    """Evaluates dependency health, backups, consistency, and risk to recommend safe recovery actions."""

    def __init__(self, settings: Settings, db: DatabaseManager) -> None:
        self.settings = settings
        self.db = db

    def _compute_statistical_anomaly_score(self) -> float:
        """Compute deterministic anomaly risk from recent HealthSnapshot latency & failure trends."""
        if not self.db.ping_primary():
            return 1.0
        try:
            with self.db.primary_session() as cloud_sess:
                snaps = list(
                    cloud_sess.execute(
                        select(HealthSnapshot).order_by(HealthSnapshot.id.desc()).limit(10)
                    )
                    .scalars()
                    .all()
                )
        except (OSError, RuntimeError, ValueError, TypeError):
            return 0.5

        if not snaps:
            return 0.0

        latencies = [s.api_latency_ms for s in snaps]
        avg_lat = sum(latencies) / len(latencies)
        lat_ratio = min(avg_lat / max(self.settings.latency_threshold_ms, 1.0), 1.0)
        fail_ratio = sum(
            1 for s in snaps if s.persistent_failures > 0 or s.transient_failures > 0
        ) / len(snaps)
        return round(min(1.0, 0.4 * lat_ratio + 0.6 * fail_ratio), 3)

    def evaluate(
        self, health_report: dict[str, Any], consistency_report: dict[str, Any] | None = None
    ) -> RecoveryEvaluation:
        components = {c["component"]: c for c in health_report.get("components", [])}
        overall = health_report.get("overall_status", "HEALTHY")

        with self.db.edge_session() as edge_sess:
            pending_count = int(
                edge_sess.execute(
                    select(func.count(EdgeSyncQueueItem.id)).where(
                        EdgeSyncQueueItem.queue_status.in_(
                            [SyncQueueStatus.PENDING.value, SyncQueueStatus.RETRY_WAIT.value]
                        )
                    )
                ).scalar()
                or 0
            )
            dlq_count = int(
                edge_sess.execute(
                    select(func.count(EdgeSyncQueueItem.id)).where(
                        EdgeSyncQueueItem.queue_status.in_(
                            [SyncQueueStatus.FAILED_ISOLATED.value, SyncQueueStatus.DLQ.value]
                        )
                    )
                ).scalar()
                or 0
            )

        verified_backup_id: str | None = None
        if self.db.ping_primary():
            try:
                with self.db.primary_session() as cloud_sess:
                    latest_bkp = cloud_sess.execute(
                        select(BackupManifest)
                        .where(BackupManifest.verified.is_(True))
                        .order_by(BackupManifest.id.desc())
                        .limit(1)
                    ).scalar_one_or_none()
                    if latest_bkp:
                        verified_backup_id = latest_bkp.backup_id
            except Exception as exc:  # noqa: BLE001
                logger.debug("Optional operation failed: %s", exc)

        anomaly_score = self._compute_statistical_anomaly_score()
        reasoning: list[str] = []

        net = components.get("network_connectivity", {})
        db_comp = components.get("primary_cloud_db", {})
        api_comp = components.get("primary_api", {})
        s3_comp = components.get("cloud_storage_s3", {})
        sqs_comp = components.get("message_queue_sqs", {})

        is_consistent = (
            True if consistency_report is None else bool(consistency_report.get("consistent", True))
        )

        if overall == "HEALTHY":
            reasoning.append("All monitored infrastructure dependencies report HEALTHY.")
            if pending_count > 0:
                reasoning.append(
                    f"{pending_count} queued edge transactions eligible for immediate sync."
                )
                action = "SYNC_PENDING_QUEUE"
            else:
                action = "NO_ACTION_REQUIRED"
            return RecoveryEvaluation(
                failure_category="NONE",
                service_criticality="NORMAL",
                recommended_action=action,
                recovery_eligible=True,
                requires_human_approval=False,
                data_loss_risk="LOW",
                recovery_cost_tier="ZERO_LOCAL",
                available_verified_backup_id=verified_backup_id,
                pending_sync_count=pending_count,
                retry_exhausted_count=dlq_count,
                reasoning=reasoning,
                anomaly_trend_score=anomaly_score,
                prediction_method="deterministic_rules_with_ema_latency_risk",
            )

        if overall == "TRANSIENT_WARNING":
            reasoning.append(
                f"Degradation has not crossed persistent failure threshold ({self.settings.failure_threshold} consecutive probes)."
            )
            reasoning.append("Avoid premature failover to prevent split-brain or flapping.")
            return RecoveryEvaluation(
                failure_category="TRANSIENT_DEGRADATION",
                service_criticality="MEDIUM",
                recommended_action="HOLD_AND_MONITOR",
                recovery_eligible=False,
                requires_human_approval=False,
                data_loss_risk="LOW",
                recovery_cost_tier="ZERO_LOCAL",
                available_verified_backup_id=verified_backup_id,
                pending_sync_count=pending_count,
                retry_exhausted_count=dlq_count,
                reasoning=reasoning,
                anomaly_trend_score=anomaly_score,
                prediction_method="deterministic_rules_with_ema_latency_risk",
            )

        # Persistent failure paths
        if not net.get("healthy", True):
            reasoning.append("Persistent cloud connectivity or regional outage detected.")
            reasoning.append(
                "Edge local WAL storage remains operational; autonomous offline mode prevents data loss."
            )
            return RecoveryEvaluation(
                failure_category="NETWORK_OR_REGION_OUTAGE",
                service_criticality="CRITICAL",
                recommended_action="DEGRADE_TO_EDGE_AUTONOMOUS",
                recovery_eligible=True,
                requires_human_approval=False,
                data_loss_risk="LOW",
                recovery_cost_tier="ZERO_LOCAL",
                available_verified_backup_id=verified_backup_id,
                pending_sync_count=pending_count,
                retry_exhausted_count=dlq_count,
                reasoning=reasoning,
                anomaly_trend_score=anomaly_score,
                prediction_method="deterministic_rules_with_ema_latency_risk",
            )

        if not db_comp.get("healthy", True):
            reasoning.append("Primary Cloud DB persistently unavailable.")
            if not is_consistent:
                reasoning.append("Data consistency check failed; automated promotion blocked.")
                return RecoveryEvaluation(
                    failure_category="DATABASE_UNAVAILABLE_INCONSISTENT",
                    service_criticality="CRITICAL",
                    recommended_action="ESCALATE_TO_HUMAN_OPERATOR",
                    recovery_eligible=False,
                    requires_human_approval=True,
                    data_loss_risk="HIGH",
                    recovery_cost_tier="HIGH",
                    available_verified_backup_id=verified_backup_id,
                    pending_sync_count=pending_count,
                    retry_exhausted_count=dlq_count,
                    reasoning=reasoning,
                    anomaly_trend_score=anomaly_score,
                    prediction_method="deterministic_rules_with_ema_latency_risk",
                )

            data_loss_risk = "MEDIUM" if pending_count > 0 else "LOW"
            reasoning.append(
                f"Standby failover requires human approval because {pending_count} edge transactions are pending cloud flush."
                if pending_count > 0
                else "Zero pending edge transactions; standby failover eligible with operator sign-off."
            )
            return RecoveryEvaluation(
                failure_category="PRIMARY_DATABASE_FAILURE",
                service_criticality="CRITICAL",
                recommended_action="FAILOVER_TO_STANDBY_WITH_APPROVAL",
                recovery_eligible=True,
                requires_human_approval=True,
                data_loss_risk=data_loss_risk,
                recovery_cost_tier="MEDIUM",
                available_verified_backup_id=verified_backup_id,
                pending_sync_count=pending_count,
                retry_exhausted_count=dlq_count,
                reasoning=reasoning,
                anomaly_trend_score=anomaly_score,
                prediction_method="deterministic_rules_with_ema_latency_risk",
            )

        if not api_comp.get("healthy", True):
            reasoning.append(
                "Primary API service persistently unresponsive while DB/Edge remain intact."
            )
            reasoning.append(
                "Route clinical traffic through local Edge API and trigger standby API recovery."
            )
            return RecoveryEvaluation(
                failure_category="API_SERVICE_FAILURE",
                service_criticality="HIGH",
                recommended_action="DEGRADE_TO_EDGE_AND_RESTART_API",
                recovery_eligible=True,
                requires_human_approval=False,
                data_loss_risk="LOW",
                recovery_cost_tier="LOW",
                available_verified_backup_id=verified_backup_id,
                pending_sync_count=pending_count,
                retry_exhausted_count=dlq_count,
                reasoning=reasoning,
                anomaly_trend_score=anomaly_score,
                prediction_method="deterministic_rules_with_ema_latency_risk",
            )

        if not s3_comp.get("healthy", True) or not sqs_comp.get("healthy", True):
            reasoning.append(
                "Cloud storage or message queue unavailable; local backup vault and SQLite outbox preserve durability."
            )
            return RecoveryEvaluation(
                failure_category="STORAGE_OR_QUEUE_FAILURE",
                service_criticality="MEDIUM",
                recommended_action="BUFFER_LOCALLY_AND_RETRY",
                recovery_eligible=True,
                requires_human_approval=False,
                data_loss_risk="LOW",
                recovery_cost_tier="ZERO_LOCAL",
                available_verified_backup_id=verified_backup_id,
                pending_sync_count=pending_count,
                retry_exhausted_count=dlq_count,
                reasoning=reasoning,
                anomaly_trend_score=anomaly_score,
                prediction_method="deterministic_rules_with_ema_latency_risk",
            )

        reasoning.append("Unhandled persistent anomaly detected; escalate to SRE on-call.")
        return RecoveryEvaluation(
            failure_category="GENERAL_DEGRADATION",
            service_criticality="HIGH",
            recommended_action="ESCALATE_TO_HUMAN_OPERATOR",
            recovery_eligible=False,
            requires_human_approval=True,
            data_loss_risk="MEDIUM",
            recovery_cost_tier="MEDIUM",
            available_verified_backup_id=verified_backup_id,
            pending_sync_count=pending_count,
            retry_exhausted_count=dlq_count,
            reasoning=reasoning,
            anomaly_trend_score=anomaly_score,
            prediction_method="deterministic_rules_with_ema_latency_risk",
        )


logger = logging.getLogger(__name__)
