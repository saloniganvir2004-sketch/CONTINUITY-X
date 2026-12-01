# Failure Simulation Experiments (`simulations/scenarios.py`)

All 8 reproducible failure scenarios execute against real SQLite WAL stores (`edge_continuity.db`, `cloud_primary.db`, `cloud_standby.db`) and controllable fault flags in `backend/fault_state.py`.

## Scenario Catalog

| ID | Scenario | Fault Injected | Continuity & Verification Mechanism |
|---|---|---|---|
| `SCEN-01` | Internet Outage & Autonomous Edge Continuity | `internet_outage=True` | Accepts 10 synthetic clinical transactions locally while cloud unreachable; runs 3 consecutive health probes; restores connectivity; synchronizes queue; verifies 10/10 recovered and checksum consistency. |
| `SCEN-02` | Primary Database Failure & Controlled Failover | `primary_db_down=True` | Detects persistent DB failure; evaluates `IntelligentRecoveryEngine`; transitions to `DEGRADED_EDGE_AUTONOMOUS`; accepts 8 transactions; restores DB; verifies rollback guardrails & reconciles. |
| `SCEN-03` | Duplicate Transaction Replay & Idempotency | Replay attack simulation | Submits and syncs 5 transactions; replays identical requests at Edge and through Cloud `IdempotencyLedger`; verifies 5/5 suppressed and exact count of 5 `CloudRecord` rows. |
| `SCEN-04` | Synchronization Interruption & Checkpoint Resumption | `interrupt_sync_after_n=3` | Queues 8 offline transactions; halts batch after 3 synced; records `INTERRUPTED` `SyncCheckpoint`; clears breakpoint; resumes safely and reconciles remaining 5. |
| `SCEN-05` | Cloud Storage (S3) Failure & Local Vault Resilience | `cloud_storage_down=True` | Creates encrypted backup during S3 outage; confirms local vault write succeeds with `cloud_upload_warning`; restores storage and verifies archive SHA-256 integrity. |
| `SCEN-06` | Primary API Failure & Edge Gateway Continuity | `primary_api_down=True` | Runs 3 probes; confirms `DEGRADE_TO_EDGE_AND_RESTART_API` recommendation; accepts 5 transactions via Edge; restores API and syncs cleanly. |
| `SCEN-07` | Backup Restoration & Data Consistency Validation | Standby restoration test | Creates Fernet-encrypted + SHA-256 backup; restores into `cloud_standby.db`; validates per-record payload checksums and measured RTO/RPO against targets. |
| `SCEN-08` | Message Queue (SQS) Failure & Event Persistence | `message_queue_down=True` | Accepts 6 transactions during SQS outage; verifies durable persistence and direct DB idempotent sync without silent transaction drop. |

## Executing Experiments

```bash
# Run full simulation suite & benchmarks
PYTHONPATH=. .venv/bin/python benchmarks/runner.py

# Or via API (when uvicorn is running)
curl -X POST http://127.0.0.1:8000/api/v1/simulations/run-all
```
