"""FastAPI REST API for CONTINUITY-X Operational Continuity Platform."""

import asyncio
import json
import logging
from contextlib import asynccontextmanager, suppress
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, status

from backend.container import ContinuityContainer
from backend.models import (
    BackupCreateRequest,
    FailoverRequest,
    FaultInjectionRequest,
    RestoreRequest,
    TransactionCreateRequest,
    TransactionResponse,
)
from benchmarks.runner import run_benchmarks
from edge.engine import IdempotencyPayloadMismatchError
from recovery.failover import FailoverBlockedError
from security.auth import get_auth_headers
from simulations.scenarios import SCENARIO_CATALOG, FailureSimulationLab


def create_app(
    container: ContinuityContainer | None = None,
    enable_background_loops: bool = True,
) -> FastAPI:
    """Create configured FastAPI instance."""
    app_container = container or ContinuityContainer()

    async def _background_worker() -> None:
        while True:
            try:
                app_container.detector.run_health_check(persist=True)
                app_container.sync.sync_pending()
            except Exception as exc:  # noqa: BLE001
                logger.debug("Optional operation failed: %s", exc)
            await asyncio.sleep(app_container.settings.sync_interval_seconds)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        task = None
        if enable_background_loops:
            task = asyncio.create_task(_background_worker())
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            if container is None:
                app_container.close()

    app = FastAPI(
        title="CONTINUITY-X Operational Continuity Platform",
        version="1.0.0",
        description=(
            "Autonomous Cloud Operational Continuity, Intelligent Failover & "
            "Disaster Recovery Infrastructure"
        ),
        lifespan=lifespan,
    )
    app.state.container = app_container

    def require_perm(permission: str):
        def _dep(headers: dict[str, str | None] = Depends(get_auth_headers)):
            return app_container.security.verify_request(
                x_api_key=headers["x_api_key"],
                x_role=headers["x_role"],
                required_permission=permission,
            )

        return _dep

    @app.get("/health")
    def health_check() -> dict[str, Any]:
        health = app_container.detector.run_health_check(persist=False)
        return {
            "service": "CONTINUITY-X",
            "version": "1.0.0",
            "failover_state": app_container.failover.current_state,
            "health": health,
        }

    @app.get("/api/v1/status")
    def system_status(_=Depends(require_perm("read"))) -> dict[str, Any]:
        health = app_container.detector.run_health_check(persist=True)
        consistency = app_container.integrity.verify_consistency()
        decision = app_container.intelligent.evaluate(health, consistency)
        return {
            "facility_id": app_container.settings.facility_id,
            "facility_name": app_container.settings.facility_name,
            "failover_state": app_container.failover.current_state,
            "edge_summary": app_container.edge.get_status_summary(),
            "health": health,
            "consistency": consistency,
            "observability": app_container.observability.get_metrics_summary(),
            "intelligent_recovery": decision.to_dict(),
            "fault_state": app_container.fault_controller.get_state().to_dict(),
            "aws_configuration": app_container.cloud_adapter.get_aws_configuration_status(),
        }

    # --- MODULE A: Edge Continuity & Transactions ---
    @app.post(
        "/api/v1/transactions", response_model=dict[str, Any], status_code=status.HTTP_201_CREATED
    )
    def submit_transaction(
        req: TransactionCreateRequest,
        _=Depends(require_perm("create_transaction")),
    ) -> dict[str, Any]:
        try:
            tx, is_duplicate = app_container.edge.accept_transaction(req)
        except IdempotencyPayloadMismatchError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        return {
            "transaction": TransactionResponse.model_validate(tx).model_dump(),
            "duplicate_replay_suppressed": is_duplicate,
            "accepted_mode": "OFFLINE_EDGE_CONTINUITY" if tx.accepted_offline else "ONLINE_QUEUED",
        }

    @app.get("/api/v1/transactions")
    def list_transactions(
        limit: int = Query(default=100, ge=1, le=500),
        tx_status: str | None = Query(default=None),
        _=Depends(require_perm("read")),
    ) -> list[dict[str, Any]]:
        rows = app_container.edge.list_transactions(limit=limit, status=tx_status)
        out = []
        for r in rows:
            item = TransactionResponse.model_validate(r).model_dump()
            item["payload"] = json.loads(r.payload_json)
            out.append(item)
        return out

    @app.get("/api/v1/edge/events")
    def list_edge_events(
        limit: int = Query(default=100, ge=1, le=500),
        _=Depends(require_perm("read")),
    ) -> list[dict[str, Any]]:
        logs = app_container.edge.list_event_logs(limit=limit)
        return [
            {
                "event_id": l.event_id,
                "event_type": l.event_type,
                "severity": l.severity,
                "actor": l.actor,
                "message": l.message,
                "metadata": json.loads(l.metadata_json),
                "created_at": l.created_at.isoformat() if l.created_at else None,
            }
            for l in logs
        ]

    # --- MODULE B & F: Synchronization & Transaction Integrity ---
    @app.post("/api/v1/sync/run")
    def run_sync(
        batch_size: int | None = Query(default=None, ge=1, le=500),
        bypass_backoff: bool = Query(default=True),
        _=Depends(require_perm("sync")),
    ) -> dict[str, Any]:
        res = app_container.sync.sync_pending(
            batch_size=batch_size, bypass_retry_backoff=bypass_backoff
        )
        return res.model_dump()

    @app.post("/api/v1/sync/replay-check/{transaction_id}")
    def replay_check(
        transaction_id: str,
        _=Depends(require_perm("sync")),
    ) -> dict[str, Any]:
        try:
            return app_container.sync.replay_duplicate_check(transaction_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/sync/conflicts")
    def list_conflicts(_=Depends(require_perm("read"))) -> list[dict[str, Any]]:
        rows = app_container.sync.list_conflicts()
        return [
            {
                "conflict_id": c.conflict_id,
                "transaction_id": c.transaction_id,
                "entity_type": c.entity_type,
                "entity_id": c.entity_id,
                "policy_applied": c.policy_applied,
                "resolution": c.resolution,
                "incoming_version": c.incoming_version,
                "existing_version": c.existing_version,
                "resolved": c.resolved,
                "notes": c.notes,
                "created_at": c.created_at.isoformat() if c.created_at else None,
            }
            for c in rows
        ]

    @app.get("/api/v1/sync/checkpoints")
    def list_checkpoints(_=Depends(require_perm("read"))) -> list[dict[str, Any]]:
        rows = app_container.sync.list_checkpoints()
        return [
            {
                "checkpoint_id": c.checkpoint_id,
                "last_synced_seq": c.last_synced_seq,
                "batch_size": c.batch_size,
                "synced_count": c.synced_count,
                "duplicate_count": c.duplicate_count,
                "conflict_count": c.conflict_count,
                "status": c.status,
                "created_at": c.created_at.isoformat() if c.created_at else None,
            }
            for c in rows
        ]

    @app.get("/api/v1/integrity/verify")
    def verify_integrity(_=Depends(require_perm("read"))) -> dict[str, Any]:
        return app_container.integrity.verify_consistency()

    # --- MODULE C & H: Failure Detection & Observability ---
    @app.post("/api/v1/health/probe")
    def probe_health(
        probes: int = Query(default=1, ge=1, le=10),
        _=Depends(require_perm("read")),
    ) -> dict[str, Any]:
        return app_container.detector.run_consecutive_probes(probes)

    @app.get("/api/v1/observability/history")
    def observability_history(
        limit: int = Query(default=50, ge=1, le=200),
        _=Depends(require_perm("read")),
    ) -> list[dict[str, Any]]:
        return app_container.observability.get_health_history(limit=limit)

    # --- MODULE D & Section 5: Failover & Intelligent Recovery ---
    @app.get("/api/v1/recovery/evaluate")
    def evaluate_recovery(_=Depends(require_perm("read"))) -> dict[str, Any]:
        health = app_container.detector.run_health_check(persist=False)
        consistency = app_container.integrity.verify_consistency()
        return app_container.intelligent.evaluate(health, consistency).to_dict()

    @app.post("/api/v1/failover/transition")
    def execute_failover(
        req: FailoverRequest,
        _=Depends(require_perm("failover")),
    ) -> dict[str, Any]:
        health = app_container.detector.run_health_check(persist=True)
        try:
            return app_container.failover.execute_transition(req, health)
        except FailoverBlockedError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/api/v1/failover/history")
    def failover_history(_=Depends(require_perm("read"))) -> list[dict[str, Any]]:
        rows = app_container.failover.list_history()
        return [
            {
                "event_id": f.event_id,
                "action": f.action,
                "from_state": f.from_state,
                "to_state": f.to_state,
                "trigger_reason": f.trigger_reason,
                "secondary_verified": f.secondary_verified,
                "human_approved": f.human_approved,
                "approved_by": f.approved_by,
                "status": f.status,
                "duration_ms": f.duration_ms,
                "created_at": f.created_at.isoformat() if f.created_at else None,
            }
            for f in rows
        ]

    # --- MODULE E: Disaster Recovery (Backup & Restore) ---
    @app.post("/api/v1/dr/backups")
    def create_backup(
        req: BackupCreateRequest,
        _=Depends(require_perm("backup")),
    ) -> dict[str, Any]:
        return app_container.dr.create_backup(source_store=req.source_store, encrypt=req.encrypt)

    @app.get("/api/v1/dr/backups")
    def list_backups(_=Depends(require_perm("read"))) -> list[dict[str, Any]]:
        rows = app_container.dr.list_backups()
        return [
            {
                "backup_id": b.backup_id,
                "source_store": b.source_store,
                "storage_location": b.storage_location,
                "encrypted": b.encrypted,
                "checksum_sha256": b.checksum_sha256,
                "size_bytes": b.size_bytes,
                "record_count": b.record_count,
                "verified": b.verified,
                "created_at": b.created_at.isoformat() if b.created_at else None,
            }
            for b in rows
        ]

    @app.post("/api/v1/dr/backups/{backup_id}/verify")
    def verify_backup(
        backup_id: str,
        _=Depends(require_perm("verify_backup")),
    ) -> dict[str, Any]:
        try:
            return app_container.dr.verify_backup_integrity(backup_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/v1/dr/restore")
    def restore_backup(
        req: RestoreRequest,
        _=Depends(require_perm("restore")),
    ) -> dict[str, Any]:
        try:
            return app_container.dr.restore_backup(req.backup_id, verify_only=req.verify_only)
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/v1/dr/audits")
    def list_dr_audits(_=Depends(require_perm("read"))) -> list[dict[str, Any]]:
        rows = app_container.dr.list_recovery_audits()
        return [
            {
                "recovery_id": a.recovery_id,
                "backup_id": a.backup_id,
                "recovery_type": a.recovery_type,
                "target_rto_seconds": a.target_rto_seconds,
                "measured_rto_seconds": a.measured_rto_seconds,
                "target_rpo_seconds": a.target_rpo_seconds,
                "measured_rpo_seconds": a.measured_rpo_seconds,
                "rto_met": a.rto_met,
                "rpo_met": a.rpo_met,
                "consistency_verified": a.consistency_verified,
                "records_restored": a.records_restored,
                "outcome": a.outcome,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in rows
        ]

    # --- MODULE I: Security Scanning ---
    @app.get("/api/v1/security/terraform-scan")
    def scan_terraform(_=Depends(require_perm("security_scan"))) -> dict[str, Any]:
        return app_container.tf_scanner.scan()

    # --- Fault Injection Control ---
    @app.post("/api/v1/faults/inject")
    def inject_fault(
        req: FaultInjectionRequest,
        _=Depends(require_perm("fault_inject")),
    ) -> dict[str, Any]:
        state = app_container.fault_controller.inject(**req.model_dump(exclude_none=True))
        return state.to_dict()

    @app.post("/api/v1/faults/reset")
    def reset_faults(_=Depends(require_perm("fault_inject"))) -> dict[str, Any]:
        return app_container.fault_controller.reset_all().to_dict()

    @app.get("/api/v1/faults/state")
    def get_faults(_=Depends(require_perm("read"))) -> dict[str, Any]:
        return app_container.fault_controller.get_state().to_dict()

    # --- Failure Simulation Laboratory & Benchmarks ---
    @app.get("/api/v1/simulations/catalog")
    def simulation_catalog(_=Depends(require_perm("read"))) -> list[dict[str, str]]:
        return SCENARIO_CATALOG

    @app.post("/api/v1/simulations/run/{scenario_id}")
    def run_simulation(
        scenario_id: str,
        _=Depends(require_perm("fault_inject")),
    ) -> dict[str, Any]:
        lab = FailureSimulationLab(app_container)
        try:
            return lab.run_scenario(scenario_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/v1/simulations/run-all")
    def run_all_simulations(_=Depends(require_perm("fault_inject"))) -> list[dict[str, Any]]:
        lab = FailureSimulationLab(app_container)
        return lab.run_all()

    @app.get("/api/v1/simulations/history")
    def simulation_history(
        limit: int = Query(default=50, ge=1, le=200),
        _=Depends(require_perm("read")),
    ) -> list[dict[str, Any]]:
        lab = FailureSimulationLab(app_container)
        return lab.list_runs(limit=limit)

    @app.post("/api/v1/benchmarks/run")
    def trigger_benchmarks(_=Depends(require_perm("fault_inject"))) -> dict[str, Any]:
        return run_benchmarks()

    return app


logger = logging.getLogger(__name__)
