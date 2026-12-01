# CONTINUITY-X System Architecture

## Overview

CONTINUITY-X is structured as an edge-first, fault-tolerant operational continuity platform built around strict isolation between the **Edge Continuity Plane** and the **Cloud Synchronization & Recovery Plane**.

```mermaid
flowchart LR
    Clinic["Clinical / Edge Operations"] --> API["FastAPI Gateway + RBAC (backend/api.py)"]
    API --> Edge["Module A: Edge Continuity Engine (edge/engine.py)"]
    Edge --> EdgeDB[("SQLite WAL Edge Store\nedge_continuity.db")]
    Edge --> Outbox["Persistent Sync Outbox\n(edge_sync_queue)"]

    Outbox --> Sync["Module B & F: Sync + Integrity Engine\n(synchronization/engine.py, integrity.py)"]
    Sync --> CloudDB[("Cloud Primary DB\ncloud_primary.db / RDS PostgreSQL")]
    Sync --> CloudAdapter["Cloud Adapter\n(cloud/aws_adapter.py)"]
    CloudAdapter --> S3["Simulated S3 / AWS S3"]
    CloudAdapter --> SQS["Simulated SQS / AWS SQS"]

    Detector["Module C: Failure Detection Engine\n(monitoring/detector.py)"] --> Intelligent["Intelligent Recovery Engine\n(recovery/intelligent_engine.py)"]
    Intelligent --> Failover["Module D: Failover Orchestrator\n(recovery/failover.py)"]
    Failover --> StandbyDB[("Standby DB\ncloud_standby.db")]
    DR["Module E: Disaster Recovery Engine\n(recovery/disaster_recovery.py)"] --> Vault["Encrypted Backup Vault\n(.cxb.enc + SHA-256)"]
    DR --> StandbyDB
```

## Architectural Planes

### 1. Edge Continuity Plane (`edge/`, `backend/database.py`)
- Operates continuously on `edge_continuity.db` configured with SQLite Write-Ahead Logging (`PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;`).
- Every transaction receives:
  - A globally unique `transaction_id` (`tx-<hex>`)
  - A canonical SHA-256 `payload_checksum`
  - A monotonically increasing facility `sequence_number`
  - An enforced `idempotency_key`
- When cloud connectivity or the primary database is unavailable, `accepted_offline=True` is recorded and the transaction is durably enqueued in `edge_sync_queue`.

### 2. Synchronization & Transaction Integrity Plane (`synchronization/`)
- `TransactionIntegrityEngine` (`synchronization/integrity.py`) maintains an `IdempotencyLedger` in the Cloud Primary store. Replays with matching checksums increment `duplicate_hits` without creating duplicate `CloudRecord` rows; mismatched checksums on an existing key raise `IdempotencyPayloadMismatchError` or are isolated as `FAILED_ISOLATED`.
- `CloudSynchronizationEngine` (`synchronization/engine.py`) drains `PENDING` and `RETRY_WAIT` items in causal `sequence_number` order, writes `SyncCheckpoint` records, applies exponential backoff (`2^retry_count`, capped at 60s) up to `CX_SYNC_MAX_RETRIES`, moves exhausted items to `DLQ`, and evaluates version/timestamp conflicts via explicit policies (`server_wins_unless_emergency_override`, `latest_timestamp_wins`, `manual_escalation`).

### 3. Detection, Intelligent Recovery, Failover & DR (`monitoring/`, `recovery/`)
- `FailureDetectionEngine` (`monitoring/detector.py`) probes 8 dependencies (`edge_local_db`, `network_connectivity`, `primary_api`, `primary_cloud_db`, `cloud_storage_s3`, `message_queue_sqs`, `sync_backlog`, `local_resources`) and classifies `DEGRADED_TRANSIENT` vs `FAILED_PERSISTENT` using `CX_FAILURE_THRESHOLD` consecutive failures.
- `IntelligentRecoveryEngine` (`recovery/intelligent_engine.py`) combines deterministic rule evaluation with a statistical EMA/failure-ratio anomaly score from recent `HealthSnapshot` records.
- `FailoverOrchestrationEngine` (`recovery/failover.py`) validates standby/edge readiness before transitioning between `PRIMARY_ACTIVE`, `DEGRADED_EDGE_AUTONOMOUS`, and `FAILOVER_STANDBY_ACTIVE`, enforcing `human_approved=True` before promoting standby and verifying primary recovery before rollback.
- `DisasterRecoveryEngine` (`recovery/disaster_recovery.py`) compresses (`zlib`), encrypts (Fernet PBKDF2-HMAC-SHA256), and SHA-256-signs snapshots, uploads to S3/local emulated storage, restores into `cloud_standby.db`, verifies record checksums, and measures actual elapsed RTO and RPO.

## Versioning Roadmap
- **v1.0 (Implemented)**: Local-first edge continuity, dual-SQLite + standby isolation, idempotent checkpointed sync, 8-probe detection, rule-based intelligent recovery, controlled failover with human approval, encrypted backup/restore with measured RTO/RPO, 12-page Streamlit dashboard, 8-scenario simulation lab, and validated AWS Terraform modules.
- **v2.0 (Planned AWS Live Plane)**: Live AWS deployment via Terraform (`enable_rds`, S3, SQS, Lambda, DynamoDB, CloudWatch).
- **v3.0 (Planned Multi-Region Resilience)**: Multi-region active-active failover orchestration and ML-assisted failure forecasting trained on historical operational telemetry.
