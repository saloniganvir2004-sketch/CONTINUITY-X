"""Module D: Failover Orchestration Engine.

Implements controlled, verified failover with secondary readiness checks,
eligibility validation, human approval gates for high-risk transitions,
event history, and rollback support.
"""

import logging
import time
import uuid
from typing import Any

from sqlalchemy import select

from backend.config import Settings
from backend.database import DatabaseManager
from backend.fault_state import FaultController
from backend.models import FailoverEvent, FailoverRequest

VALID_STATES = {
    "PRIMARY_ACTIVE",
    "DEGRADED_EDGE_AUTONOMOUS",
    "FAILOVER_STANDBY_ACTIVE",
}


class FailoverBlockedError(RuntimeError):
    """Raised when failover violates safety checks or requires human approval."""


class FailoverOrchestrationEngine:
    """Manages safe state transitions across Primary, Edge Autonomous, and Standby modes."""

    def __init__(
        self,
        settings: Settings,
        db: DatabaseManager,
        fault_controller: FaultController,
    ) -> None:
        self.settings = settings
        self.db = db
        self.fault_controller = fault_controller
        self._current_state = "PRIMARY_ACTIVE"

    @property
    def current_state(self) -> str:
        return self._current_state

    def check_secondary_readiness(self) -> dict[str, Any]:
        """Validate standby DB and edge continuity node BEFORE allowing failover."""
        edge_ok = self.db.ping_edge()
        standby_ok = self.db.ping_standby()
        return {
            "edge_node_ready": edge_ok,
            "standby_db_ready": standby_ok,
            "eligible_for_edge_mode": edge_ok,
            "eligible_for_standby_failover": edge_ok and standby_ok,
        }

    def execute_transition(
        self, req: FailoverRequest, health_report: dict[str, Any]
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        target = req.target_mode
        if target not in VALID_STATES:
            raise FailoverBlockedError(f"Unsupported failover target state: {target}")

        from_state = self._current_state
        readiness = self.check_secondary_readiness()

        # Verify secondary before switching
        if target == "DEGRADED_EDGE_AUTONOMOUS" and not readiness["eligible_for_edge_mode"]:
            raise FailoverBlockedError("Edge continuity node is not healthy; cannot fail over.")

        if target == "FAILOVER_STANDBY_ACTIVE":
            if not readiness["eligible_for_standby_failover"]:
                raise FailoverBlockedError(
                    "Secondary standby database failed readiness check; failover aborted."
                )
            if not req.human_approved:
                raise FailoverBlockedError(
                    "Human approval is mandatory before promoting standby database (FAILOVER_STANDBY_ACTIVE)."
                )

        if (
            target == "PRIMARY_ACTIVE"
            and from_state != "PRIMARY_ACTIVE"
            and not (
                self.fault_controller.is_cloud_reachable()
                and self.fault_controller.is_primary_db_available()
                and self.db.ping_primary()
            )
        ):
            raise FailoverBlockedError(
                "Rollback to PRIMARY_ACTIVE blocked: primary database or cloud connectivity still unhealthy."
            )

        self._current_state = target
        duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        event_id = f"fo-{uuid.uuid4().hex[:12]}"

        action = (
            "ROLLBACK_TO_PRIMARY"
            if target == "PRIMARY_ACTIVE" and from_state != "PRIMARY_ACTIVE"
            else f"TRANSITION_TO_{target}"
        )

        # Persist failover audit in standby/primary so history survives primary outage
        event = FailoverEvent(
            event_id=event_id,
            action=action,
            from_state=from_state,
            to_state=target,
            trigger_reason=req.reason,
            secondary_verified=readiness["eligible_for_standby_failover"]
            if target == "FAILOVER_STANDBY_ACTIVE"
            else readiness["eligible_for_edge_mode"],
            human_approved=req.human_approved,
            approved_by=req.approved_by,
            status="EXECUTED",
            duration_ms=duration_ms,
        )

        # Write to standby always; mirror to primary if reachable
        with self.db.standby_session() as st_sess:
            st_sess.add(event)
        if self.db.ping_primary() and self.fault_controller.is_primary_db_available():
            try:
                with self.db.primary_session() as pr_sess:
                    pr_sess.add(
                        FailoverEvent(
                            event_id=event_id,
                            action=action,
                            from_state=from_state,
                            to_state=target,
                            trigger_reason=req.reason,
                            secondary_verified=event.secondary_verified,
                            human_approved=req.human_approved,
                            approved_by=req.approved_by,
                            status="EXECUTED",
                            duration_ms=duration_ms,
                        )
                    )
            except Exception as exc:  # noqa: BLE001
                logger.debug("Optional operation failed: %s", exc)

        return {
            "event_id": event_id,
            "action": action,
            "from_state": from_state,
            "to_state": target,
            "secondary_verified": event.secondary_verified,
            "human_approved": req.human_approved,
            "duration_ms": duration_ms,
            "readiness": readiness,
            "overall_health_at_transition": health_report.get("overall_status"),
        }

    def list_history(self, limit: int = 30) -> list[FailoverEvent]:
        with self.db.standby_session() as st_sess:
            return list(
                st_sess.execute(
                    select(FailoverEvent).order_by(FailoverEvent.id.desc()).limit(limit)
                )
                .scalars()
                .all()
            )


logger = logging.getLogger(__name__)
