# Disaster Recovery & Failover Policy

## Recovery Objectives (Configurable)

- `CX_TARGET_RTO_SECONDS` (default: `30.0` seconds)
- `CX_TARGET_RPO_SECONDS` (default: `5.0` seconds)

CONTINUITY-X never reports RTO or RPO targets as met unless an actual restore/verification workflow executes and measures elapsed time (`measured_rto_seconds`) and data lag (`measured_rpo_seconds`) against the backup manifest timestamp.

## Failure Escalation & Safety Rules

1. **Transient vs. Persistent Classification**: A single failed health probe is classified as `DEGRADED_TRANSIENT`. Failover recommendations trigger only after `CX_FAILURE_THRESHOLD` (default `3`) consecutive failed probes.
2. **Secondary Readiness Validation**: `FailoverOrchestrationEngine` probes `edge_local_db` and `cloud_standby.db` before permitting any transition.
3. **Human-Approval Gate**: Promoting `FAILOVER_STANDBY_ACTIVE` raises `FailoverBlockedError` unless `human_approved=True` is explicitly provided by an authorized operator.
4. **Rollback Guardrail**: Returning to `PRIMARY_ACTIVE` is blocked until `cloud_primary.db` and network connectivity pass live health checks.

## Backup & Restore Pipeline (`recovery/disaster_recovery.py`)

1. **Snapshot Bundle**: Exports Edge transactions, Cloud records, and Idempotency ledger entries along with `last_tx_timestamp`.
2. **Compression & Encryption**: Compresses with `zlib` and encrypts with Fernet (PBKDF2-HMAC-SHA256 derived key from `CX_ENCRYPTION_PASSPHRASE`).
3. **Integrity Hashing**: Computes SHA-256 digest stored in `BackupManifest`.
4. **Dual Durability**: Stores locally under `backups/` and uploads to `simulated_s3/` (or AWS S3 when `CX_CLOUD_MODE=aws`). If S3 is unreachable, local vault durability succeeds with a recorded warning.
5. **Verified Restoration**: Decrypts, decompresses, validates SHA-256 archive and per-record payload checksums, restores into `cloud_standby.db`, and persists a `RecoveryAudit` record.
