# CONTINUITY-X Benchmark & Chaos Verification Results

**Execution Environment:** Apple Silicon (arm64) / macOS, Python 3.12.15, SQLite WAL local continuity stores (`benchmarks/runner.py`, output saved to `benchmarks/latest_benchmark.json`).
**Timestamp (UTC):** `2026-12-01T07:45:51.807200+00:00`

## 1. Baseline Normal-Operation Performance (50 Transactions)

| Metric | Observed Measurement |
|---|---|
| Transactions Submitted | 50 |
| Edge Ingest Duration | 0.0204 s |
| Edge Ingest Throughput | **2,451.74 tx/s** |
| Cloud Sync Duration | 0.0416 s |
| Cloud Sync Throughput | **1,201.98 tx/s** |

## 2. Failure Simulation Reliability Summary (8 Scenarios)

| Metric | Observed Measurement |
|---|---|
| Scenarios Executed | 8 |
| Scenarios Passed | 8 / 8 (**100.0%**) |
| Recovery Success Rate | **100.0%** |
| Mean Time to Detect (MTTD) | **0.0045 s** |
| Mean Time to Recover (MTTR / RTO) | **0.0147 s** |
| Mean RPO | **0.0 s** |
| Total Transactions Affected | 136 |
| Total Transactions Recovered | 136 (**100.0%**) |
| Total Transactions Lost | **0** |
| Data Consistency Rate | **100.0%** |
| Duplicate Prevention Rate | **100.0%** |

> **Note on Health Snapshot Availability (`11.76%`):** During the isolated chaos benchmark, 15 of 17 persisted `HealthSnapshot` rows were intentionally recorded *inside* active fault-injection windows while probing failures (`CX_FAILURE_THRESHOLD = 3`), and 2 were recorded during healthy baseline/post-recovery windows. Edge local transaction acceptance remained available throughout all 8 outage scenarios (**0 lost transactions**).

## 3. Per-Scenario Breakdown

| Scenario | Name | MTTD (s) | RTO (s) | RPO (s) | Affected | Recovered | Duplicates Suppressed | Lost | Consistency | Outcome |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| `SCEN-01` | Internet Outage & Autonomous Edge Continuity | 0.0013 | 0.0095 | 0.0 | 10 | 10 | 0 | 0 | Verified | PASSED |
| `SCEN-02` | Primary Database Failure & Controlled Failover | 0.0013 | 0.0080 | 0.0 | 8 | 8 | 0 | 0 | Verified | PASSED |
| `SCEN-03` | Duplicate Transaction Replay & Idempotency | 0.0055 | 0.0034 | 0.0 | 5 | 5 | 5 | 0 | Verified | PASSED |
| `SCEN-04` | Synchronization Interruption & Checkpoint Resumption | 0.0050 | 0.0052 | 0.0 | 8 | 8 | 0 | 0 | Verified | PASSED |
| `SCEN-05` | Cloud Storage (S3) Failure & Local Vault Resilience | 0.0013 | 0.0500 | 0.0 | 1 | 1 | 0 | 0 | Verified | PASSED |
| `SCEN-06` | Primary API Failure & Edge Gateway Continuity | 0.0013 | 0.0054 | 0.0 | 5 | 5 | 0 | 0 | Verified | PASSED |
| `SCEN-07` | Backup Restoration & Data Consistency Validation | 0.0190 | 0.0299 | 0.0 | 93 | 93 | 0 | 0 | Verified | PASSED |
| `SCEN-08` | Message Queue (SQS) Failure & Event Persistence | 0.0013 | 0.0060 | 0.0 | 6 | 6 | 0 | 0 | Verified | PASSED |

## 4. Reproduce Results

```bash
PYTHONPATH=. .venv/bin/python benchmarks/runner.py
```
