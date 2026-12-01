"""Data access client connecting Dashboard to local ContinuityContainer (or live FastAPI if configured)."""

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config import BASE_DIR
from backend.container import ContinuityContainer
from backend.models import (
    EntityType,
    FailoverRequest,
    PriorityLevel,
    TransactionCreateRequest,
)
from benchmarks.runner import run_benchmarks
from simulations.scenarios import SCENARIO_CATALOG, FailureSimulationLab


class DashboardBackend:
    """Direct real-data backend adapter backed by SQLite WAL stores and CONTINUITY-X engines."""

    def __init__(self) -> None:
        self.container = ContinuityContainer()
        self.lab = FailureSimulationLab(self.container)

    def get_system_overview(self) -> Dict[str, Any]:
        health = self.container.detector.run_health_check(persist=True)
        consistency = self.container.integrity.verify_consistency()
        decision = self.container.intelligent.evaluate(health, consistency)
        return {
            "facility_id": self.container.settings.facility_id,
            "facility_name": self.container.settings.facility_name,
            "failover_state": self.container.failover.current_state,
            "edge_summary": self.container.edge.get_status_summary(),
            "health": health,
            "consistency": consistency,
            "observability": self.container.observability.get_metrics_summary(),
            "intelligent_recovery": decision.to_dict(),
            "fault_state": self.container.fault_controller.get_state().to_dict(),
            "aws_configuration": self.container.cloud_adapter.get_aws_configuration_status(),
        }

    def create_transaction(
        self,
        entity_type: str,
        entity_id: str,
        payload: Dict[str, Any],
        priority: str = "normal",
        emergency_override: bool = False,
        idempotency_key: Optional[str] = None,
        version: int = 1,
    ) -> Dict[str, Any]:
        req = TransactionCreateRequest(
            entity_type=EntityType(entity_type),
            entity_id=entity_id,
            payload=payload,
            priority=PriorityLevel(priority),
            emergency_override=emergency_override,
            idempotency_key=idempotency_key or None,
            version=version,
        )
        tx, is_dup = self.container.edge.accept_transaction(req)
        return {
            "transaction_id": tx.transaction_id,
            "idempotency_key": tx.idempotency_key,
            "sequence_number": tx.sequence_number,
            "status": tx.status,
            "accepted_offline": tx.accepted_offline,
            "duplicate_suppressed": is_dup,
        }

    def list_transactions(self, limit: int = 100) -> List[Dict[str, Any]]:
        rows = self.container.edge.list_transactions(limit=limit)
        return [
            {
                "seq": r.sequence_number,
                "transaction_id": r.transaction_id,
                "entity_type": r.entity_type,
                "entity_id": r.entity_id,
                "version": r.version,
                "priority": r.priority,
                "emergency_override": r.emergency_override,
                "status": r.status,
                "accepted_offline": r.accepted_offline,
                "idempotency_key": r.idempotency_key,
                "created_at": r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "",
                "synced_at": r.synced_at.strftime("%Y-%m-%d %H:%M:%S") if r.synced_at else "-",
            }
            for r in rows
        ]

    def list_edge_events(self, limit: int = 60) -> List[Dict[str, Any]]:
        logs = self.container.edge.list_event_logs(limit=limit)
        return [
            {
                "event_id": l.event_id,
                "event_type": l.event_type,
                "severity": l.severity,
                "actor": l.actor,
                "message": l.message,
                "created_at": l.created_at.strftime("%Y-%m-%d %H:%M:%S") if l.created_at else "",
            }
            for l in logs
        ]

    def run_sync(self) -> Dict[str, Any]:
        return self.container.sync.sync_pending(bypass_retry_backoff=True).model_dump()

    def list_conflicts(self) -> List[Dict[str, Any]]:
        return [
            {
                "conflict_id": c.conflict_id,
                "entity_id": c.entity_id,
                "policy_applied": c.policy_applied,
                "resolution": c.resolution,
                "incoming_v": c.incoming_version,
                "existing_v": c.existing_version,
                "resolved": c.resolved,
                "notes": c.notes,
            }
            for c in self.container.sync.list_conflicts()
        ]

    def list_checkpoints(self) -> List[Dict[str, Any]]:
        return [
            {
                "checkpoint_id": cp.checkpoint_id,
                "last_synced_seq": cp.last_synced_seq,
                "batch_size": cp.batch_size,
                "synced": cp.synced_count,
                "dedup": cp.duplicate_count,
                "conflicts": cp.conflict_count,
                "status": cp.status,
                "created_at": cp.created_at.strftime("%Y-%m-%d %H:%M:%S") if cp.created_at else "",
            }
            for cp in self.container.sync.list_checkpoints()
        ]

    def inject_faults(self, **kwargs) -> Dict[str, Any]:
        return self.container.fault_controller.inject(**kwargs).to_dict()

    def reset_faults(self) -> Dict[str, Any]:
        return self.container.fault_controller.reset_all().to_dict()

    def run_probes(self, count: int = 1) -> Dict[str, Any]:
        return self.container.detector.run_consecutive_probes(count)

    def failover_transition(self, target_mode: str, reason: str, approved: bool, approver: str) -> Dict[str, Any]:
        health = self.container.detector.run_health_check(persist=True)
        return self.container.failover.execute_transition(
            FailoverRequest(
                target_mode=target_mode,
                reason=reason,
                human_approved=approved,
                approved_by=approver or None,
            ),
            health,
        )

    def list_failover_history(self) -> List[Dict[str, Any]]:
        return [
            {
                "event_id": f.event_id,
                "action": f.action,
                "from": f.from_state,
                "to": f.to_state,
                "secondary_verified": f.secondary_verified,
                "human_approved": f.human_approved,
                "approved_by": f.approved_by or "-",
                "duration_ms": f.duration_ms,
                "reason": f.trigger_reason,
                "created_at": f.created_at.strftime("%Y-%m-%d %H:%M:%S") if f.created_at else "",
            }
            for f in self.container.failover.list_history()
        ]

    def create_backup(self, encrypt: bool = True) -> Dict[str, Any]:
        return self.container.dr.create_backup(encrypt=encrypt)

    def list_backups(self) -> List[Dict[str, Any]]:
        return [
            {
                "backup_id": b.backup_id,
                "storage": b.storage_location,
                "encrypted": b.encrypted,
                "records": b.record_count,
                "size_bytes": b.size_bytes,
                "verified": b.verified,
                "sha256": b.checksum_sha256[:16] + "...",
                "created_at": b.created_at.strftime("%Y-%m-%d %H:%M:%S") if b.created_at else "",
            }
            for b in self.container.dr.list_backups()
        ]

    def verify_backup(self, backup_id: str) -> Dict[str, Any]:
        return self.container.dr.verify_backup_integrity(backup_id)

    def restore_backup(self, backup_id: str, verify_only: bool = False) -> Dict[str, Any]:
        return self.container.dr.restore_backup(backup_id, verify_only=verify_only)

    def list_recovery_audits(self) -> List[Dict[str, Any]]:
        return [
            {
                "recovery_id": a.recovery_id,
                "backup_id": a.backup_id,
                "type": a.recovery_type,
                "rto_s": a.measured_rto_seconds,
                "target_rto_s": a.target_rto_seconds,
                "rpo_s": a.measured_rpo_seconds,
                "target_rpo_s": a.target_rpo_seconds,
                "rto_met": a.rto_met,
                "rpo_met": a.rpo_met,
                "consistent": a.consistency_verified,
                "outcome": a.outcome,
            }
            for a in self.container.dr.list_recovery_audits()
        ]

    def scan_terraform(self) -> Dict[str, Any]:
        return self.container.tf_scanner.scan()

    def list_terraform_files(self) -> List[Dict[str, Any]]:
        tf_dir = BASE_DIR / "terraform"
        files = []
        for path in sorted(tf_dir.rglob("*.tf")):
            files.append(
                {
                    "path": str(path.relative_to(tf_dir)),
                    "lines": len(path.read_text(encoding="utf-8").splitlines()),
                    "bytes": path.stat().st_size,
                    "content": path.read_text(encoding="utf-8"),
                }
            )
        return files

    def run_simulation(self, scenario_id: str) -> Dict[str, Any]:
        return self.lab.run_scenario(scenario_id)

    def run_all_simulations(self) -> List[Dict[str, Any]]:
        return self.lab.run_all()

    def list_simulations(self) -> List[Dict[str, Any]]:
        return self.lab.list_runs()

    def run_benchmark_suite(self) -> Dict[str, Any]:
        return run_benchmarks()

    def load_latest_benchmark(self) -> Optional[Dict[str, Any]]:
        p = BASE_DIR / "benchmarks" / "latest_benchmark.json"
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
        return None
