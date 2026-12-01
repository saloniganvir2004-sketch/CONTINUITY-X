"""Reproducible Reliability & Performance Benchmark Runner for CONTINUITY-X."""

import json
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from backend.config import BASE_DIR, Settings
from backend.container import ContinuityContainer
from backend.models import EntityType, TransactionCreateRequest
from simulations.scenarios import FailureSimulationLab


def run_benchmarks(output_json: Path | None = None) -> Dict[str, Any]:
    """Execute baseline throughput benchmark + all 8 failure simulations in an isolated sandbox."""
    with tempfile.TemporaryDirectory(prefix="cx_bench_") as tmp:
        tmp_dir = Path(tmp)
        settings = Settings(
            CX_ENV="local",
            CX_EDGE_DB_URL=f"sqlite:///{tmp_dir / 'edge.db'}",
            CX_PRIMARY_DB_URL=f"sqlite:///{tmp_dir / 'primary.db'}",
            CX_STANDBY_DB_URL=f"sqlite:///{tmp_dir / 'standby.db'}",
            CX_BACKUP_DIR=tmp_dir / "backups",
            CX_LOCAL_CLOUD_STORAGE_DIR=tmp_dir / "sim_s3",
            CX_LOCAL_QUEUE_DIR=tmp_dir / "sim_sqs",
            CX_FAILURE_THRESHOLD=3,
        )
        container = ContinuityContainer(settings=settings)
        try:
            # 1. Baseline Normal Operation Benchmark (50 sequential transactions + batch sync)
            baseline_count = 50
            t0 = time.perf_counter()
            for i in range(baseline_count):
                container.edge.accept_transaction(
                    TransactionCreateRequest(
                        entity_type=EntityType.PATIENT_INTAKE,
                        entity_id=f"BASE-{i:04d}",
                        payload={"synthetic": True, "batch": "baseline", "idx": i},
                    )
                )
            ingest_elapsed = time.perf_counter() - t0

            t1 = time.perf_counter()
            baseline_sync = container.sync.sync_pending(batch_size=100, bypass_retry_backoff=True)
            sync_elapsed = time.perf_counter() - t1
            container.detector.run_health_check(persist=True)

            baseline_ingest_tps = round(baseline_count / max(ingest_elapsed, 1e-6), 2)
            baseline_sync_tps = round(baseline_sync.synced / max(sync_elapsed, 1e-6), 2)

            # 2. Failure Simulation Suite (SCEN-01 .. SCEN-08)
            lab = FailureSimulationLab(container)
            scenario_results: List[Dict[str, Any]] = lab.run_all()
            container.detector.run_health_check(persist=True)

            passed_runs = sum(1 for r in scenario_results if r["outcome"] == "PASSED")
            total_affected = sum(r["transactions_affected"] for r in scenario_results)
            total_recovered = sum(r["transactions_recovered"] for r in scenario_results)
            total_lost = sum(r["lost_transactions"] for r in scenario_results)
            consistent_runs = sum(1 for r in scenario_results if r["consistency_verified"])

            mttd_avg = round(
                sum(r["mttd_seconds"] for r in scenario_results) / len(scenario_results), 4
            )
            mttr_avg = round(
                sum(r["rto_seconds"] for r in scenario_results) / len(scenario_results), 4
            )
            rpo_avg = round(
                sum(r["rpo_seconds"] for r in scenario_results) / len(scenario_results), 4
            )

            # Duplicate prevention rate from SCEN-03
            dup_scen = next((r for r in scenario_results if r["scenario_id"] == "SCEN-03"), None)
            dup_prevention_pct = 100.0 if (dup_scen and dup_scen["outcome"] == "PASSED") else 0.0

            obs = container.observability.get_metrics_summary()

            report = {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "platform": "Apple Silicon / macOS Python 3.12 local execution",
                "baseline": {
                    "transactions_submitted": baseline_count,
                    "ingest_duration_seconds": round(ingest_elapsed, 4),
                    "ingest_throughput_tx_per_sec": baseline_ingest_tps,
                    "sync_duration_seconds": round(sync_elapsed, 4),
                    "sync_throughput_tx_per_sec": baseline_sync_tps,
                },
                "reliability_summary": {
                    "scenarios_executed": len(scenario_results),
                    "scenarios_passed": passed_runs,
                    "recovery_success_rate_pct": round(
                        (passed_runs / len(scenario_results)) * 100.0, 2
                    ),
                    "mean_time_to_detect_seconds": mttd_avg,
                    "mean_time_to_recover_seconds": mttr_avg,
                    "mean_rpo_seconds": rpo_avg,
                    "total_transactions_affected": total_affected,
                    "total_transactions_recovered": total_recovered,
                    "total_transactions_lost": total_lost,
                    "transaction_recovery_rate_pct": round(
                        (total_recovered / max(total_affected, 1)) * 100.0, 2
                    ),
                    "data_consistency_rate_pct": round(
                        (consistent_runs / len(scenario_results)) * 100.0, 2
                    ),
                    "duplicate_prevention_rate_pct": dup_prevention_pct,
                    "measured_availability_pct": obs["availability_pct"],
                },
                "scenarios": scenario_results,
            }

            target_path = output_json or (BASE_DIR / "benchmarks" / "latest_benchmark.json")
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
            return report
        finally:
            container.close()


if __name__ == "__main__":
    result = run_benchmarks()
    print(json.dumps(result["reliability_summary"], indent=2))
