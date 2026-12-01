# Changelog

All notable changes to CONTINUITY-X are documented in this file.

## [1.0.0] - 2026-12-01 — Operational Continuity Core

### Added
- **Module A (Edge Continuity Engine)**: Local-first SQLite WAL transaction store, persistent outbox sync queue, monotonic causal sequencing, and offline acceptance mode.
- **Module B & F (Synchronization & Transaction Integrity)**: Batch/incremental synchronization, idempotency ledger, duplicate replay suppression, tamper/checksum mismatch isolation, checkpointing, exponential backoff, DLQ isolation, and explicit conflict resolution (`server_wins_unless_emergency_override`, `latest_timestamp_wins`, `manual_escalation`).
- **Module C & H (Failure Detection & Observability)**: 8-probe dependency health monitoring with transient-vs-persistent failure streak classification and telemetry history.
- **Module D, E & Section 5 (Failover, Disaster Recovery & Intelligent Recovery)**: Rule-based recovery decision engine with EMA latency/failure trend scoring, secondary readiness validation, human-approval failover gates, rollback verification, Fernet-encrypted + SHA-256 verified backups, standby restoration, and measured RTO/RPO auditing.
- **Module I (Security Engine)**: API key authentication, role-based access control (`clinician`, `operator`, `auditor`, `admin`), PBKDF2-HMAC-SHA256 encryption helpers, and Terraform static security scanner.
- **Terraform Infrastructure**: 9 modular AWS Terraform modules (`networking`, `security`, `iam`, `storage`, `messaging`, `database`, `compute`, `monitoring`, `disaster-recovery`), 3 environment configurations (`dev`, `staging`, `production`), and S3 KMS/TLS policy templates.
- **Failure Simulation Lab & Benchmarks**: 8 reproducible failure scenarios (`SCEN-01` .. `SCEN-08`) and automated isolated benchmark runner.
- **Dashboard**: 12-page enterprise Streamlit + Plotly Operational Continuity Command Center.
