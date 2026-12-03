# CONTINUITY-X

**Autonomous Cloud Operational Continuity, Intelligent Failover & Disaster Recovery Infrastructure**

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688.svg)](https://fastapi.tiangolo.com/)
[![Terraform](https://img.shields.io/badge/Terraform-IaC-7B42BC.svg)](https://www.terraform.io/)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)

---

## 1. Real-World Problem

Critical edge-facing organizations—such as regional healthcare clinics and diagnostic centers—depend on cloud databases, APIs, message queues, and object storage. When internet connectivity drops, a primary database fails, an API stalls, or synchronization is interrupted mid-flight, conventional cloud-dependent applications either halt operations, silently drop records, create duplicate transactions upon reconnection, or corrupt state with stale overwrites.

## 2. Motivation

Standard monitoring dashboards only report that a system is down. CONTINUITY-X is built to **keep operations running safely during infrastructure failures**, verify secondary infrastructure before failover, enforce idempotent reconciliation when connectivity returns, and measure real Recovery Time Objective (RTO) and Recovery Point Objective (RPO) values from actual restoration workflows.

## 3. Proposed Solution

CONTINUITY-X implements a local-first, fault-tolerant operational continuity platform modeled around a synthetic regional healthcare facility (**Sakura Regional Diagnostic Center**, `clinic-tokyo-01`). All clinical intake, diagnostic orders, lab results, prescription dispatches, and critical alerts use synthetic demonstration data (`SYN-*`) and persist immediately to a crash-safe SQLite Write-Ahead Log (WAL) edge store before checkpointed, idempotent synchronization to the Cloud Primary plane.

## 4. Architecture Diagram

```mermaid
flowchart TB
    Ops["Facility Operations / REST Clients"] --> Gateway["FastAPI API + RBAC (backend/api.py)"]
    Gateway --> Edge["Module A: Edge Continuity Engine"]
    Edge --> EdgeDB[("SQLite WAL Edge Store")]
    Edge --> Outbox[("Persistent Sync Outbox")]

    Outbox --> Sync["Module B & F: Sync + Transaction Integrity"]
    Sync --> PrimaryDB[("Cloud Primary DB / RDS PostgreSQL")]
    Sync --> Adapter["Cloud Adapter (Local Emulated / AWS boto3)"]
    Adapter --> S3["S3 Backup Storage"]
    Adapter --> SQS["SQS + DLQ"]

    Detector["Module C: Failure Detection Engine"] --> Intelligent["Intelligent Recovery Engine"]
    Intelligent --> Failover["Module D: Failover Orchestrator"]
    Failover --> StandbyDB[("Standby Recovery DB")]
    DR["Module E: Disaster Recovery Engine"] --> Vault["Encrypted SHA-256 Backup Vault"]
    DR --> StandbyDB
    Obs["Module H: Observability"] --> Dashboard["12-Page Streamlit Command Center"]
```

## 5. System Components

| Module | Package / File | Core Responsibilities |
|---|---|---|
| **A — Edge Continuity Engine** | `edge/engine.py` | Offline-first transaction acceptance, SHA-256 payload hashing, monotonic sequencing, persistent sync outbox, audit log |
| **B — Cloud Synchronization** | `synchronization/engine.py` | Checkpointed batch/incremental sync, exponential backoff, DLQ isolation, explicit conflict policies |
| **C — Failure Detection** | `monitoring/detector.py` | 8 dependency probes, transient vs. persistent classification (`CX_FAILURE_THRESHOLD`), backlog & latency monitoring |
| **D — Failover Orchestration** | `recovery/failover.py` | Secondary readiness validation, human-approval gates, state tracking, safe rollback verification |
| **E — Disaster Recovery** | `recovery/disaster_recovery.py` | Compressed & Fernet-encrypted backups, SHA-256 verification, standby restoration, measured RTO & RPO |
| **F — Transaction Integrity** | `synchronization/integrity.py` | Idempotency ledger, replay duplicate suppression, key-collision mismatch protection, cross-store verification |
| **G — Cloud Infrastructure** | `terraform/` | 9 reusable Terraform modules + `dev`, `staging`, `production` configs + remote-state guidance |
| **H — Cloud Observability** | `monitoring/observability.py` | Availability, API latency, queue depth, sync lag, recovery duration, optional CloudWatch metric emission |
| **I — Security Engine** | `security/` | Constant-time API key auth, 4-role RBAC, PBKDF2-HMAC-SHA256 encryption, Terraform static security scanner |
| **Intelligent Recovery** | `recovery/intelligent_engine.py` | Rule-based multi-factor recovery decision matrix + EMA latency/failure trend risk scoring |
| **Simulation & Benchmarks** | `simulations/`, `benchmarks/` | 8 reproducible chaos scenarios (`SCEN-01`..`SCEN-08`) and isolated throughput/reliability benchmarking |
| **Command Center** | `dashboard/app.py` | 12-page enterprise Streamlit + Plotly UI backed by real database telemetry |

## 6. Terraform Architecture

`terraform/` is organized into 9 modular components (`networking`, `security`, `iam`, `storage`, `messaging`, `database`, `compute`, `monitoring`, `disaster-recovery`) with environment presets in `environments/{dev,staging,production}/` and bucket policy templates in `policies/`. Development defaults disable NAT Gateways (`enable_nat_gateway = false`), EC2 (`enable_ec2_compute = false`), and RDS (`enable_rds = false`) to avoid unintended cloud charges.

See [TERRAFORM_GUIDE.md](TERRAFORM_GUIDE.md) for full details.

## 7. AWS Services

- **VPC, Subnets, IGW, Security Groups** (`modules/networking`, `modules/security`)
- **IAM Least-Privilege Roles** (`modules/iam`)
- **KMS & Secrets Manager** (`modules/security`)
- **Amazon S3 + Cross-Region DR Vault** (`modules/storage`, `modules/disaster-recovery`)
- **Amazon SQS + DLQ & EventBridge** (`modules/messaging`)
- **Amazon DynamoDB (Idempotency Ledger) & Optional RDS PostgreSQL** (`modules/database`)
- **AWS Lambda (ARM64 Python 3.12) & Optional EC2 Graviton** (`modules/compute`)
- **Amazon CloudWatch Alarms, Log Groups & SNS** (`modules/monitoring`)

> **Honesty & Deployment Status:** Local execution (`CX_CLOUD_MODE=local_emulated`) uses local SQLite WAL databases and local simulated S3/SQS directories with zero AWS credentials. AWS resources are defined in Terraform and are **not** provisioned unless you explicitly run `terraform apply`.

## 8. Failure Scenarios

1. `SCEN-01` — Internet Outage & Autonomous Edge Continuity
2. `SCEN-02` — Primary Database Failure & Controlled Failover
3. `SCEN-03` — Duplicate Transaction Replay & Idempotency
4. `SCEN-04` — Synchronization Interruption & Checkpoint Resumption
5. `SCEN-05` — Cloud Storage (S3) Failure & Local Vault Resilience
6. `SCEN-06` — Primary API Failure & Edge Gateway Continuity
7. `SCEN-07` — Backup Restoration & Data Consistency Validation
8. `SCEN-08` — Message Queue (SQS) Failure & Event Persistence

See [EXPERIMENTS.md](EXPERIMENTS.md) for experiment protocols.

## 9. Recovery Mechanisms

- **Transient Glitches**: Held in `DEGRADED_TRANSIENT` until consecutive probes reach `CX_FAILURE_THRESHOLD`.
- **Conflict Resolution**: Configurable (`server_wins_unless_emergency_override` default); never blindly overwrites newer cloud records with older edge data.
- **Controlled Failover**: Validates standby readiness first and blocks `FAILOVER_STANDBY_ACTIVE` without `human_approved=True`.
- **Backup Restoration**: Verifies SHA-256 checksums, decrypts Fernet bundles, validates restored record payload hashes, and measures actual RTO/RPO against `CX_TARGET_RTO_SECONDS` and `CX_TARGET_RPO_SECONDS`.

## 10. Installation

```bash
git clone https://github.com/saloniganvir2004-sketch/CONTINUITY-X
cd CONTINUITY-X
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
cp .env.example .env
```

Verified on **macOS Apple Silicon (arm64)** with **Python 3.12.15**.

## 11. Local Execution

Start both the FastAPI backend (`127.0.0.1:8000`) and Streamlit Command Center (`127.0.0.1:8501`):

```bash
./scripts/run_local.sh
```

Or launch individually:

```bash
# Terminal 1: FastAPI backend
.venv/bin/uvicorn backend.main:app --host 127.0.0.1 --port 8000

# Terminal 2: Streamlit 12-page dashboard
.venv/bin/streamlit run dashboard/app.py --server.port 8501
```

Docker Compose execution:

```bash
docker compose up --build
```

## 12. AWS Deployment

See [AWS_DEPLOYMENT.md](AWS_DEPLOYMENT.md) for cost-conscious pre-deployment checklists, variable setup, and teardown commands.

## 13. Terraform Commands

```bash
./scripts/validate_terraform.sh
```

Manual steps inside `terraform/`:

```bash
cd terraform
terraform fmt -check -recursive
terraform init -backend=false
terraform validate
terraform plan -var-file=environments/dev/terraform.tfvars.example
```

## 14. Testing Instructions

```bash
.venv/bin/pytest -v tests
PYTHONPATH=. .venv/bin/python benchmarks/runner.py
```

## 15. Benchmark Results

See [BENCHMARK_RESULTS.md](BENCHMARK_RESULTS.md) and `benchmarks/latest_benchmark.json` for reproducible measurements from the isolated benchmark suite.

## 16. Dashboard Modules (12 Pages)

1. Operational Command Center
2. Infrastructure Health
3. Edge Continuity Monitor
4. Transaction Synchronization
5. Failure Detection
6. Failover Control
7. Disaster Recovery Center
8. Backup & Restore Management
9. Terraform Infrastructure Explorer
10. Security & IAM Observatory
11. Failure Simulation Laboratory
12. Performance & Reliability Analytics

## 17. Limitations

- **v1.0 Local Cloud Emulation**: Default runtime emulates S3 (`data/simulated_s3/`) and SQS (`data/simulated_sqs/`) locally so the platform runs without AWS credentials or billing. Live AWS resource integration (`CX_CLOUD_MODE=aws`) requires provisioning via Terraform.
- **SQLite Concurrency**: Local edge/primary SQLite stores use WAL mode for high single-node reliability; multi-writer production workloads should configure `CX_PRIMARY_DB_URL` to Amazon RDS PostgreSQL.
- **Deterministic Recovery Intelligence**: v1.0 uses explainable rule evaluation plus EMA latency/error-rate scoring; supervised ML failure forecasting is deferred to v3.0.

## 18. Future Roadmap

- **v2.0 — Live AWS Cloud Plane**: End-to-end integration tests against provisioned AWS S3, SQS, Lambda, DynamoDB, RDS PostgreSQL, and CloudWatch.
- **v3.0 — Multi-Region Resilience**: Automated cross-region failover orchestration, active-active conflict CRDT extensions, and telemetry-trained ML failure prediction.
