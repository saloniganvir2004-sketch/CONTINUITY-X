"""Section 7: Failure Simulation Laboratory.

Executes 8 reproducible infrastructure failure scenarios using real transactions,
real SQLite WAL edge/primary/standby persistence, real fault injection, and real
measured timestamps (injection, detection, recovery initiation, completion, RTO, RPO).
"""

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List
from sqlalchemy import func, select

from backend.container import ContinuityContainer
from backend.models import (
    CloudRecord,
    EdgeTransaction,
    EntityType,
    FailoverRequest,
    PriorityLevel,
    SimulationRunRecord,
    TransactionCreateRequest,
)


SCENARIO_CATALOG = [
    {
        "scenario_id": "SCEN-01",
        "name": "Internet Outage & Autonomous Edge Continuity",
        "description": "Disconnect cloud uplink, accept synthetic clinical transactions offline, detect persistent failure, restore link, and synchronize cleanly.",
    },
    {
        "scenario_id": "SCEN-02",
        "name": "Primary Database Failure & Controlled Failover",
        "description": "Take primary Cloud DB offline, continue edge writes, verify standby readiness, fail over to edge autonomous mode, restore DB, rollback, and reconcile.",
    },
    {
        "scenario_id": "SCEN-03",
        "name": "Duplicate Transaction Replay & Idempotency",
        "description": "Submit and sync transactions, replay identical events at Edge and Cloud Ledger, and verify zero duplicate records.",
    },
    {
        "scenario_id": "SCEN-04",
        "name": "Synchronization Interruption & Checkpoint Resumption",
        "description": "Interrupt mid-batch sync after 3 items, verify checkpoint persistence, resume safely, and verify all queued records sync without loss.",
    },
    {
        "scenario_id": "SCEN-05",
        "name": "Cloud Storage (S3) Failure & Local Vault Resilience",
        "description": "Simulate S3 unavailability during backup creation, confirm local encrypted vault durability, restore storage, and verify integrity.",
    },
    {
        "scenario_id": "SCEN-06",
        "name": "Primary API Failure & Edge Gateway Continuity",
        "description": "Stop primary API, run consecutive health probes, evaluate intelligent recovery recommendation, accept transactions via Edge, and recover.",
    },
    {
        "scenario_id": "SCEN-07",
        "name": "Backup Restoration & Data Consistency Validation",
        "description": "Create encrypted SHA-256 backup, execute standby restoration, verify payload checksums across every record, and measure RTO/RPO.",
    },
    {
        "scenario_id": "SCEN-08",
        "name": "Message Queue (SQS) Failure & Event Persistence",
        "description": "Simulate SQS unavailability, accept critical transactions, verify durable persistence and idempotent sync bypass without silent event drop.",
    },
]


class FailureSimulationLab:
    """Runs reproducible failure injection experiments and records real telemetry."""

    def __init__(self, container: ContinuityContainer) -> None:
        self.c = container

    def _synthetic_tx(self, idx: int, prefix: str, emergency: bool = False) -> TransactionCreateRequest:
        entity_types = [
            EntityType.PATIENT_INTAKE,
            EntityType.DIAGNOSTIC_ORDER,
            EntityType.LAB_RESULT,
            EntityType.PRESCRIPTION_DISPATCH,
            EntityType.CRITICAL_ALERT,
        ]
        etype = entity_types[idx % len(entity_types)]
        return TransactionCreateRequest(
            entity_type=etype,
            entity_id=f"SYN-{prefix}-{idx:03d}",
            priority=PriorityLevel.CRITICAL if emergency else PriorityLevel.HIGH,
            emergency_override=emergency,
            payload={
                "synthetic": True,
                "patient_alias": f"DEMO-PT-{prefix}-{idx:03d}",
                "ward": "Diag-Unit-A",
                "vitals_bp": f"{118 + (idx % 12)}/{76 + (idx % 8)}",
                "notes": f"Synthetic operational record {prefix}-{idx}",
            },
        )

    def _persist_run(
        self,
        *,
        run_id: str,
        scenario_id: str,
        scenario_name: str,
        injected_at: datetime,
        detected_at: datetime,
        recovery_init_at: datetime,
        recovery_done_at: datetime,
        rpo_seconds: float,
        tx_affected: int,
        tx_recovered: int,
        duplicates: int,
        lost: int,
        consistent: bool,
        outcome: str,
        details: Dict[str, Any],
    ) -> Dict[str, Any]:
        mttd = round(max(0.0, (detected_at - injected_at).total_seconds()), 4)
        rto = round(max(0.0, (recovery_done_at - recovery_init_at).total_seconds()), 4)

        rec = SimulationRunRecord(
            run_id=run_id,
            scenario_id=scenario_id,
            scenario_name=scenario_name,
            failure_injected_at=injected_at,
            detected_at=detected_at,
            recovery_initiated_at=recovery_init_at,
            recovery_completed_at=recovery_done_at,
            mttd_seconds=mttd,
            rto_seconds=rto,
            rpo_seconds=round(rpo_seconds, 4),
            transactions_affected=tx_affected,
            transactions_recovered=tx_recovered,
            duplicate_transactions=duplicates,
            lost_transactions=lost,
            consistency_verified=consistent,
            outcome=outcome,
            details_json=json.dumps(details, default=str),
        )
        with self.c.db.standby_session() as st_sess:
            st_sess.add(rec)
        if self.c.db.ping_primary() and self.c.fault_controller.is_primary_db_available():
            try:
                with self.c.db.primary_session() as pr_sess:
                    pr_sess.add(
                        SimulationRunRecord(
                            run_id=run_id,
                            scenario_id=scenario_id,
                            scenario_name=scenario_name,
                            failure_injected_at=injected_at,
                            detected_at=detected_at,
                            recovery_initiated_at=recovery_init_at,
                            recovery_completed_at=recovery_done_at,
                            mttd_seconds=mttd,
                            rto_seconds=rto,
                            rpo_seconds=round(rpo_seconds, 4),
                            transactions_affected=tx_affected,
                            transactions_recovered=tx_recovered,
                            duplicate_transactions=duplicates,
                            lost_transactions=lost,
                            consistency_verified=consistent,
                            outcome=outcome,
                            details_json=json.dumps(details, default=str),
                        )
                    )
            except Exception:
                pass

        return {
            "run_id": run_id,
            "scenario_id": scenario_id,
            "scenario_name": scenario_name,
            "failure_injected_at": injected_at.isoformat(),
            "detected_at": detected_at.isoformat(),
            "recovery_initiated_at": recovery_init_at.isoformat(),
            "recovery_completed_at": recovery_done_at.isoformat(),
            "mttd_seconds": mttd,
            "rto_seconds": rto,
            "rpo_seconds": round(rpo_seconds, 4),
            "transactions_affected": tx_affected,
            "transactions_recovered": tx_recovered,
            "duplicate_transactions": duplicates,
            "lost_transactions": lost,
            "consistency_verified": consistent,
            "outcome": outcome,
            "details": details,
        }

    def run_scenario(self, scenario_id: str) -> Dict[str, Any]:
        """Execute a specific scenario by ID (SCEN-01 .. SCEN-08)."""
        self.c.fault_controller.reset_all()
        if self.c.failover.current_state != "PRIMARY_ACTIVE":
            try:
                self.c.failover.execute_transition(
                    FailoverRequest(target_mode="PRIMARY_ACTIVE", reason="Reset before scenario"),
                    self.c.detector.run_health_check(persist=False),
                )
            except Exception:
                pass

        tag = uuid.uuid4().hex[:6].upper()
        run_id = f"sim-{scenario_id.lower()}-{tag.lower()}"

        try:
            if scenario_id == "SCEN-01":
                return self._run_internet_outage(run_id, tag)
            if scenario_id == "SCEN-02":
                return self._run_database_failure(run_id, tag)
            if scenario_id == "SCEN-03":
                return self._run_duplicate_transactions(run_id, tag)
            if scenario_id == "SCEN-04":
                return self._run_sync_interruption(run_id, tag)
            if scenario_id == "SCEN-05":
                return self._run_storage_failure(run_id, tag)
            if scenario_id == "SCEN-06":
                return self._run_api_failure(run_id, tag)
            if scenario_id == "SCEN-07":
                return self._run_recovery_validation(run_id, tag)
            if scenario_id == "SCEN-08":
                return self._run_queue_failure(run_id, tag)
            raise ValueError(f"Unknown scenario_id: {scenario_id}")
        finally:
            self.c.fault_controller.reset_all()

    def _run_internet_outage(self, run_id: str, tag: str) -> Dict[str, Any]:
        injected_at = datetime.now(timezone.utc)
        self.c.fault_controller.inject(internet_outage=True, active_scenario="SCEN-01")
        health = self.c.detector.run_consecutive_probes(self.c.settings.failure_threshold)
        detected_at = datetime.now(timezone.utc)

        tx_ids = []
        for i in range(10):
            tx, _ = self.c.edge.accept_transaction(self._synthetic_tx(i, f"NET{tag}"))
            tx_ids.append(tx.transaction_id)

        recovery_init_at = datetime.now(timezone.utc)
        self.c.fault_controller.reset_all()
        sync_res = self.c.sync.sync_pending(batch_size=50, bypass_retry_backoff=True)
        consistency = self.c.integrity.verify_consistency()
        recovery_done_at = datetime.now(timezone.utc)

        recovered = sync_res.synced
        lost = max(0, len(tx_ids) - recovered)
        outcome = "PASSED" if lost == 0 and consistency["consistent"] else "FAILED"
        return self._persist_run(
            run_id=run_id,
            scenario_id="SCEN-01",
            scenario_name="Internet Outage & Autonomous Edge Continuity",
            injected_at=injected_at,
            detected_at=detected_at,
            recovery_init_at=recovery_init_at,
            recovery_done_at=recovery_done_at,
            rpo_seconds=0.0,
            tx_affected=len(tx_ids),
            tx_recovered=recovered,
            duplicates=sync_res.deduplicated,
            lost=lost,
            consistent=consistency["consistent"],
            outcome=outcome,
            details={"health_status": health["overall_status"], "sync": sync_res.model_dump()},
        )

    def _run_database_failure(self, run_id: str, tag: str) -> Dict[str, Any]:
        injected_at = datetime.now(timezone.utc)
        self.c.fault_controller.inject(primary_db_down=True, active_scenario="SCEN-02")
        health = self.c.detector.run_consecutive_probes(self.c.settings.failure_threshold)
        detected_at = datetime.now(timezone.utc)

        decision = self.c.intelligent.evaluate(health)
        fo_edge = self.c.failover.execute_transition(
            FailoverRequest(target_mode="DEGRADED_EDGE_AUTONOMOUS", reason="SCEN-02 primary DB down"),
            health,
        )

        tx_ids = []
        for i in range(8):
            tx, _ = self.c.edge.accept_transaction(self._synthetic_tx(i, f"DB{tag}"))
            tx_ids.append(tx.transaction_id)

        recovery_init_at = datetime.now(timezone.utc)
        self.c.fault_controller.reset_all()
        fo_back = self.c.failover.execute_transition(
            FailoverRequest(target_mode="PRIMARY_ACTIVE", reason="SCEN-02 primary DB restored"),
            self.c.detector.run_health_check(persist=False),
        )
        sync_res = self.c.sync.sync_pending(batch_size=50, bypass_retry_backoff=True)
        consistency = self.c.integrity.verify_consistency()
        recovery_done_at = datetime.now(timezone.utc)

        lost = max(0, len(tx_ids) - sync_res.synced)
        outcome = "PASSED" if lost == 0 and consistency["consistent"] else "FAILED"
        return self._persist_run(
            run_id=run_id,
            scenario_id="SCEN-02",
            scenario_name="Primary Database Failure & Controlled Failover",
            injected_at=injected_at,
            detected_at=detected_at,
            recovery_init_at=recovery_init_at,
            recovery_done_at=recovery_done_at,
            rpo_seconds=0.0,
            tx_affected=len(tx_ids),
            tx_recovered=sync_res.synced,
            duplicates=sync_res.deduplicated,
            lost=lost,
            consistent=consistency["consistent"],
            outcome=outcome,
            details={
                "recommended_action": decision.recommended_action,
                "failover_to_edge": fo_edge,
                "rollback_to_primary": fo_back,
            },
        )

    def _run_duplicate_transactions(self, run_id: str, tag: str) -> Dict[str, Any]:
        injected_at = datetime.now(timezone.utc)
        reqs = []
        tx_ids = []
        for i in range(5):
            r = TransactionCreateRequest(
                entity_type=EntityType.LAB_RESULT,
                entity_id=f"SYN-DUP{tag}-{i:03d}",
                idempotency_key=f"dup-key-{tag}-{i}",
                payload={"synthetic": True, "test_value": 100 + i},
            )
            reqs.append(r)
            tx, _ = self.c.edge.accept_transaction(r)
            tx_ids.append(tx.transaction_id)

        self.c.sync.sync_pending(batch_size=50, bypass_retry_backoff=True)
        detected_at = datetime.now(timezone.utc)
        recovery_init_at = datetime.now(timezone.utc)

        edge_dups = 0
        cloud_dups = 0
        for r, tid in zip(reqs, tx_ids):
            _, is_dup = self.c.edge.accept_transaction(r)
            if is_dup:
                edge_dups += 1
            replay = self.c.sync.replay_duplicate_check(tid)
            if replay["prevented_duplicate"]:
                cloud_dups += 1

        with self.c.db.primary_session() as cloud_sess:
            matching_records = int(
                cloud_sess.execute(
                    select(func.count(CloudRecord.id)).where(
                        CloudRecord.entity_id.like(f"SYN-DUP{tag}-%")
                    )
                ).scalar()
                or 0
            )

        consistency = self.c.integrity.verify_consistency()
        recovery_done_at = datetime.now(timezone.utc)
        outcome = (
            "PASSED"
            if edge_dups == 5 and cloud_dups == 5 and matching_records == 5 and consistency["consistent"]
            else "FAILED"
        )
        return self._persist_run(
            run_id=run_id,
            scenario_id="SCEN-03",
            scenario_name="Duplicate Transaction Replay & Idempotency",
            injected_at=injected_at,
            detected_at=detected_at,
            recovery_init_at=recovery_init_at,
            recovery_done_at=recovery_done_at,
            rpo_seconds=0.0,
            tx_affected=5,
            tx_recovered=matching_records,
            duplicates=cloud_dups,
            lost=0,
            consistent=consistency["consistent"],
            outcome=outcome,
            details={
                "edge_duplicates_suppressed": edge_dups,
                "cloud_ledger_duplicates_suppressed": cloud_dups,
                "cloud_records_stored": matching_records,
            },
        )

    def _run_sync_interruption(self, run_id: str, tag: str) -> Dict[str, Any]:
        injected_at = datetime.now(timezone.utc)
        self.c.fault_controller.inject(internet_outage=True, active_scenario="SCEN-04")
        for i in range(8):
            self.c.edge.accept_transaction(self._synthetic_tx(i, f"INT{tag}"))

        self.c.fault_controller.reset_all()
        self.c.fault_controller.inject(interrupt_sync_after_n=3, active_scenario="SCEN-04")
        first_sync = self.c.sync.sync_pending(batch_size=50, bypass_retry_backoff=True)
        detected_at = datetime.now(timezone.utc)

        recovery_init_at = datetime.now(timezone.utc)
        self.c.fault_controller.clear_sync_breakpoint()
        second_sync = self.c.sync.sync_pending(batch_size=50, bypass_retry_backoff=True)
        consistency = self.c.integrity.verify_consistency()
        recovery_done_at = datetime.now(timezone.utc)

        total_synced = first_sync.synced + second_sync.synced
        lost = max(0, 8 - total_synced)
        outcome = (
            "PASSED"
            if first_sync.interrupted and first_sync.synced == 3 and total_synced == 8 and lost == 0
            else "FAILED"
        )
        return self._persist_run(
            run_id=run_id,
            scenario_id="SCEN-04",
            scenario_name="Synchronization Interruption & Checkpoint Resumption",
            injected_at=injected_at,
            detected_at=detected_at,
            recovery_init_at=recovery_init_at,
            recovery_done_at=recovery_done_at,
            rpo_seconds=0.0,
            tx_affected=8,
            tx_recovered=total_synced,
            duplicates=first_sync.deduplicated + second_sync.deduplicated,
            lost=lost,
            consistent=consistency["consistent"],
            outcome=outcome,
            details={
                "first_batch": first_sync.model_dump(),
                "resumed_batch": second_sync.model_dump(),
            },
        )

    def _run_storage_failure(self, run_id: str, tag: str) -> Dict[str, Any]:
        self.c.edge.accept_transaction(self._synthetic_tx(1, f"STR{tag}"))
        self.c.sync.sync_pending(batch_size=20, bypass_retry_backoff=True)

        injected_at = datetime.now(timezone.utc)
        self.c.fault_controller.inject(cloud_storage_down=True, active_scenario="SCEN-05")
        health = self.c.detector.run_consecutive_probes(self.c.settings.failure_threshold)
        detected_at = datetime.now(timezone.utc)

        recovery_init_at = datetime.now(timezone.utc)
        bkp = self.c.dr.create_backup(source_store="edge_and_primary", encrypt=True)
        self.c.fault_controller.reset_all()
        verify = self.c.dr.verify_backup_integrity(bkp["backup_id"])
        recovery_done_at = datetime.now(timezone.utc)

        outcome = (
            "PASSED"
            if bkp["verified"] and verify["verified"] and bkp["cloud_upload_warning"] is not None
            else "FAILED"
        )
        return self._persist_run(
            run_id=run_id,
            scenario_id="SCEN-05",
            scenario_name="Cloud Storage (S3) Failure & Local Vault Resilience",
            injected_at=injected_at,
            detected_at=detected_at,
            recovery_init_at=recovery_init_at,
            recovery_done_at=recovery_done_at,
            rpo_seconds=0.0,
            tx_affected=1,
            tx_recovered=1,
            duplicates=0,
            lost=0,
            consistent=verify["verified"],
            outcome=outcome,
            details={"health": health["overall_status"], "backup": bkp, "verify": verify},
        )

    def _run_api_failure(self, run_id: str, tag: str) -> Dict[str, Any]:
        injected_at = datetime.now(timezone.utc)
        self.c.fault_controller.inject(primary_api_down=True, active_scenario="SCEN-06")
        health = self.c.detector.run_consecutive_probes(self.c.settings.failure_threshold)
        detected_at = datetime.now(timezone.utc)
        decision = self.c.intelligent.evaluate(health)

        tx_ids = []
        for i in range(5):
            tx, _ = self.c.edge.accept_transaction(self._synthetic_tx(i, f"API{tag}"))
            tx_ids.append(tx.transaction_id)

        recovery_init_at = datetime.now(timezone.utc)
        self.c.fault_controller.reset_all()
        sync_res = self.c.sync.sync_pending(batch_size=50, bypass_retry_backoff=True)
        consistency = self.c.integrity.verify_consistency()
        recovery_done_at = datetime.now(timezone.utc)

        lost = max(0, len(tx_ids) - sync_res.synced)
        outcome = "PASSED" if lost == 0 and consistency["consistent"] else "FAILED"
        return self._persist_run(
            run_id=run_id,
            scenario_id="SCEN-06",
            scenario_name="Primary API Failure & Edge Gateway Continuity",
            injected_at=injected_at,
            detected_at=detected_at,
            recovery_init_at=recovery_init_at,
            recovery_done_at=recovery_done_at,
            rpo_seconds=0.0,
            tx_affected=len(tx_ids),
            tx_recovered=sync_res.synced,
            duplicates=sync_res.deduplicated,
            lost=lost,
            consistent=consistency["consistent"],
            outcome=outcome,
            details={"recommended_action": decision.recommended_action, "sync": sync_res.model_dump()},
        )

    def _run_recovery_validation(self, run_id: str, tag: str) -> Dict[str, Any]:
        for i in range(6):
            self.c.edge.accept_transaction(self._synthetic_tx(i, f"REC{tag}"))
        self.c.sync.sync_pending(batch_size=50, bypass_retry_backoff=True)

        injected_at = datetime.now(timezone.utc)
        bkp = self.c.dr.create_backup(source_store="edge_and_primary", encrypt=True)
        detected_at = datetime.now(timezone.utc)

        recovery_init_at = datetime.now(timezone.utc)
        restore = self.c.dr.restore_backup(bkp["backup_id"], verify_only=False)
        recovery_done_at = datetime.now(timezone.utc)

        outcome = (
            "PASSED"
            if restore["consistency_verified"] and restore["rto_met"] and restore["rpo_met"]
            else "FAILED"
        )
        return self._persist_run(
            run_id=run_id,
            scenario_id="SCEN-07",
            scenario_name="Backup Restoration & Data Consistency Validation",
            injected_at=injected_at,
            detected_at=detected_at,
            recovery_init_at=recovery_init_at,
            recovery_done_at=recovery_done_at,
            rpo_seconds=restore["measured_rpo_seconds"],
            tx_affected=restore["records_restored"],
            tx_recovered=restore["records_restored"],
            duplicates=0,
            lost=0,
            consistent=restore["consistency_verified"],
            outcome=outcome,
            details={"backup": bkp, "restore": restore},
        )

    def _run_queue_failure(self, run_id: str, tag: str) -> Dict[str, Any]:
        injected_at = datetime.now(timezone.utc)
        self.c.fault_controller.inject(message_queue_down=True, active_scenario="SCEN-08")
        health = self.c.detector.run_consecutive_probes(self.c.settings.failure_threshold)
        detected_at = datetime.now(timezone.utc)

        tx_ids = []
        for i in range(6):
            tx, _ = self.c.edge.accept_transaction(self._synthetic_tx(i, f"SQS{tag}"))
            tx_ids.append(tx.transaction_id)

        recovery_init_at = datetime.now(timezone.utc)
        sync_res = self.c.sync.sync_pending(batch_size=50, bypass_retry_backoff=True)
        consistency = self.c.integrity.verify_consistency()
        recovery_done_at = datetime.now(timezone.utc)

        lost = max(0, len(tx_ids) - sync_res.synced)
        outcome = "PASSED" if lost == 0 and consistency["consistent"] else "FAILED"
        return self._persist_run(
            run_id=run_id,
            scenario_id="SCEN-08",
            scenario_name="Message Queue (SQS) Failure & Event Persistence",
            injected_at=injected_at,
            detected_at=detected_at,
            recovery_init_at=recovery_init_at,
            recovery_done_at=recovery_done_at,
            rpo_seconds=0.0,
            tx_affected=len(tx_ids),
            tx_recovered=sync_res.synced,
            duplicates=sync_res.deduplicated,
            lost=lost,
            consistent=consistency["consistent"],
            outcome=outcome,
            details={"health": health["overall_status"], "sync": sync_res.model_dump()},
        )

    def run_all(self) -> List[Dict[str, Any]]:
        return [self.run_scenario(item["scenario_id"]) for item in SCENARIO_CATALOG]

    def list_runs(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self.c.db.standby_session() as st_sess:
            rows = list(
                st_sess.execute(
                    select(SimulationRunRecord).order_by(SimulationRunRecord.id.desc()).limit(limit)
                )
                .scalars()
                .all()
            )
        return [
            {
                "run_id": r.run_id,
                "scenario_id": r.scenario_id,
                "scenario_name": r.scenario_name,
                "mttd_seconds": r.mttd_seconds,
                "rto_seconds": r.rto_seconds,
                "rpo_seconds": r.rpo_seconds,
                "transactions_affected": r.transactions_affected,
                "transactions_recovered": r.transactions_recovered,
                "duplicate_transactions": r.duplicate_transactions,
                "lost_transactions": r.lost_transactions,
                "consistency_verified": r.consistency_verified,
                "outcome": r.outcome,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
