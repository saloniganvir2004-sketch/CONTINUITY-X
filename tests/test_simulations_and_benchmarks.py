"""End-to-end tests for all 8 Failure Simulation Scenarios and Benchmark Suite."""

from pathlib import Path

from benchmarks.runner import run_benchmarks
from simulations.scenarios import SCENARIO_CATALOG, FailureSimulationLab


def test_all_eight_failure_simulation_scenarios_pass(container):
    lab = FailureSimulationLab(container)
    results = lab.run_all()
    assert len(results) == len(SCENARIO_CATALOG) == 8

    for r in results:
        assert r["outcome"] == "PASSED", f"Scenario {r['scenario_id']} failed: {r}"
        assert r["lost_transactions"] == 0
        assert r["consistency_verified"] is True


def test_benchmark_runner_produces_reproducible_metrics(tmp_path: Path):
    out_file = tmp_path / "bench.json"
    report = run_benchmarks(output_json=out_file)
    assert out_file.exists()
    rel = report["reliability_summary"]
    assert rel["scenarios_executed"] == 8
    assert rel["scenarios_passed"] == 8
    assert rel["recovery_success_rate_pct"] == 100.0
    assert rel["total_transactions_lost"] == 0
    assert rel["duplicate_prevention_rate_pct"] == 100.0
    assert report["baseline"]["sync_throughput_tx_per_sec"] > 0
