"""Module C: Failure Detection Engine.

Monitors Edge DB, Primary API, Primary DB, Cloud Storage (S3), Message Queue (SQS),
Network Connectivity, Latency thresholds, and Sync Backlog depth.
Distinguishes transient glitches from persistent outages using consecutive failure streaks.
"""

import json
import logging
import shutil
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

from sqlalchemy import func, select

from backend.config import Settings
from backend.database import DatabaseManager
from backend.fault_state import FaultController
from backend.models import (
    EdgeSyncQueueItem,
    HealthSnapshot,
    SyncQueueStatus,
)


@dataclass
class ComponentProbe:
    component: str
    status: str  # HEALTHY | DEGRADED_TRANSIENT | FAILED_PERSISTENT
    healthy: bool
    latency_ms: float
    consecutive_failures: int
    consecutive_successes: int
    detail: str
    checked_at: str


class FailureDetectionEngine:
    """Configurable health probe & transient-vs-persistent failure classifier."""

    COMPONENTS: ClassVar[list[str]] = [
        "edge_local_db",
        "network_connectivity",
        "primary_api",
        "primary_cloud_db",
        "cloud_storage_s3",
        "message_queue_sqs",
        "sync_backlog",
        "local_resources",
    ]

    def __init__(
        self,
        settings: Settings,
        db: DatabaseManager,
        fault_controller: FaultController,
    ) -> None:
        self.settings = settings
        self.db = db
        self.fault_controller = fault_controller
        self._failure_streaks: dict[str, int] = {c: 0 for c in self.COMPONENTS}
        self._success_streaks: dict[str, int] = {c: 0 for c in self.COMPONENTS}
        self._first_failure_at: dict[str, datetime | None] = {c: None for c in self.COMPONENTS}

    def _classify(
        self, component: str, healthy: bool, latency_ms: float, detail: str
    ) -> ComponentProbe:
        now = datetime.now(UTC)
        if healthy:
            self._failure_streaks[component] = 0
            self._success_streaks[component] += 1
            self._first_failure_at[component] = None
            status = "HEALTHY"
            if latency_ms > self.settings.latency_threshold_ms:
                status = "DEGRADED_TRANSIENT"
        else:
            self._success_streaks[component] = 0
            self._failure_streaks[component] += 1
            if self._first_failure_at[component] is None:
                self._first_failure_at[component] = now
            if self._failure_streaks[component] >= self.settings.failure_threshold:
                status = "FAILED_PERSISTENT"
            else:
                status = "DEGRADED_TRANSIENT"

        return ComponentProbe(
            component=component,
            status=status,
            healthy=healthy,
            latency_ms=round(latency_ms, 2),
            consecutive_failures=self._failure_streaks[component],
            consecutive_successes=self._success_streaks[component],
            detail=detail,
            checked_at=now.isoformat(),
        )

    def run_health_check(self, persist: bool = True) -> dict[str, Any]:
        """Run all dependency probes and return current infrastructure health report."""
        faults = self.fault_controller.get_state()
        probes: list[ComponentProbe] = []
        base_latency = 4.0 + faults.injected_latency_ms

        # 1. Edge local DB
        t0 = time.perf_counter()
        edge_ok = self.db.ping_edge()
        probes.append(
            self._classify(
                "edge_local_db",
                edge_ok,
                (time.perf_counter() - t0) * 1000.0,
                "SQLite WAL store operational" if edge_ok else "Edge DB ping failed",
            )
        )

        # 2. Network / Region connectivity
        net_ok = self.fault_controller.is_cloud_reachable()
        probes.append(
            self._classify(
                "network_connectivity",
                net_ok,
                base_latency if net_ok else 0.0,
                "Cloud uplink reachable"
                if net_ok
                else (
                    "Region unavailable" if faults.region_unavailable else "Internet outage active"
                ),
            )
        )

        # 3. Primary API
        api_ok = self.fault_controller.is_primary_api_available()
        probes.append(
            self._classify(
                "primary_api",
                api_ok,
                base_latency + 6.0 if api_ok else 0.0,
                "Primary API responding" if api_ok else "Primary API unresponsive",
            )
        )

        # 4. Primary Cloud DB
        t1 = time.perf_counter()
        db_ping = (
            self.db.ping_primary() if self.fault_controller.is_primary_db_available() else False
        )
        probes.append(
            self._classify(
                "primary_cloud_db",
                db_ping,
                ((time.perf_counter() - t1) * 1000.0 + faults.injected_latency_ms)
                if db_ping
                else 0.0,
                "Primary DB connected" if db_ping else "Primary DB unavailable",
            )
        )

        # 5. Cloud Storage (S3 / simulated S3)
        s3_ok = (
            self.fault_controller.is_storage_available()
            and self.settings.local_cloud_storage_dir.exists()
        )
        probes.append(
            self._classify(
                "cloud_storage_s3",
                s3_ok,
                base_latency + 3.0 if s3_ok else 0.0,
                "Backup storage reachable" if s3_ok else "Cloud storage (S3) unavailable",
            )
        )

        # 6. Message Queue (SQS / simulated SQS)
        sqs_ok = (
            self.fault_controller.is_queue_available() and self.settings.local_queue_dir.exists()
        )
        probes.append(
            self._classify(
                "message_queue_sqs",
                sqs_ok,
                base_latency + 2.0 if sqs_ok else 0.0,
                "Message queue accepting events" if sqs_ok else "Message queue (SQS) unavailable",
            )
        )

        # 7. Sync Backlog & Lag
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
            oldest_pending = edge_sess.execute(
                select(func.min(EdgeSyncQueueItem.created_at)).where(
                    EdgeSyncQueueItem.queue_status.in_(
                        [SyncQueueStatus.PENDING.value, SyncQueueStatus.RETRY_WAIT.value]
                    )
                )
            ).scalar()

        sync_lag = 0.0
        if oldest_pending is not None:
            dt = oldest_pending if oldest_pending.tzinfo else oldest_pending.replace(tzinfo=UTC)
            sync_lag = max(0.0, (datetime.now(UTC) - dt).total_seconds())

        backlog_ok = pending_count < self.settings.backlog_threshold
        probes.append(
            self._classify(
                "sync_backlog",
                backlog_ok,
                base_latency,
                f"Pending queue depth={pending_count} (threshold={self.settings.backlog_threshold})",
            )
        )

        # 8. Local disk resource check
        usage = shutil.disk_usage(Path(self.settings.backup_dir))
        free_pct = (usage.free / max(usage.total, 1)) * 100.0
        disk_ok = free_pct > 5.0
        probes.append(
            self._classify(
                "local_resources",
                disk_ok,
                1.0,
                f"Disk free: {free_pct:.1f}% ({usage.free // (1024**3)} GB available)",
            )
        )

        transient_count = sum(1 for p in probes if p.status == "DEGRADED_TRANSIENT")
        persistent_count = sum(1 for p in probes if p.status == "FAILED_PERSISTENT")
        avg_api_latency = next((p.latency_ms for p in probes if p.component == "primary_api"), 0.0)

        if persistent_count > 0:
            overall = "CRITICAL_DEGRADED" if edge_ok else "OUTAGE"
        elif transient_count > 0:
            overall = "TRANSIENT_WARNING"
        else:
            overall = "HEALTHY"

        if persist and self.db.ping_primary():
            try:
                with self.db.primary_session() as cloud_sess:
                    cloud_sess.add(
                        HealthSnapshot(
                            overall_status=overall,
                            components_json=json.dumps([asdict(p) for p in probes]),
                            api_latency_ms=avg_api_latency,
                            queue_depth=pending_count,
                            sync_lag_seconds=round(sync_lag, 2),
                            transient_failures=transient_count,
                            persistent_failures=persistent_count,
                        )
                    )
            except Exception as exc:  # noqa: BLE001
                logger.debug("Optional operation failed: %s", exc)

        return {
            "overall_status": overall,
            "edge_operational": edge_ok,
            "cloud_reachable": net_ok,
            "failure_threshold": self.settings.failure_threshold,
            "transient_failures": transient_count,
            "persistent_failures": persistent_count,
            "queue_depth": pending_count,
            "sync_lag_seconds": round(sync_lag, 2),
            "api_latency_ms": round(avg_api_latency, 2),
            "components": [asdict(p) for p in probes],
            "checked_at": datetime.now(UTC).isoformat(),
        }

    def run_consecutive_probes(self, count: int) -> dict[str, Any]:
        """Run N probes in sequence to evaluate transient-to-persistent escalation."""
        last_report: dict[str, Any] = {}
        for _ in range(max(1, count)):
            last_report = self.run_health_check(persist=True)
        return last_report


logger = logging.getLogger(__name__)
