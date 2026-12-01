# Security Architecture & Controls

## Application Security (`security/`)

1. **Authentication & RBAC (`security/auth.py`)**:
   - Constant-time API key verification (`secrets.compare_digest`) via `X-API-Key` header.
   - Four roles (`clinician`, `operator`, `auditor`, `admin`) with granular permission sets (`create_transaction`, `sync`, `fault_inject`, `failover`, `backup`, `restore`, `security_scan`).
   - Unauthorized attempts (`401`) and RBAC denials (`403`) are logged to `edge_event_logs`.
2. **Encryption at Rest (`security/crypto.py`)**:
   - PBKDF2-HMAC-SHA256 (100,000 iterations) key derivation + authenticated Fernet encryption for backup bundles.
   - SHA-256 canonical payload checksums prevent undetected tampering or idempotency key collisions.
3. **Input Validation**:
   - Strict Pydantic v2 schemas enforce types, bounded numeric ranges, and enumerated entity types/priorities.
4. **Synthetic Data Policy**:
   - All demonstration records, tests, and failure experiments use synthetic `SYN-*` / `DEMO-*` identifiers. No real patient PII/PHI is stored.

## Infrastructure Security (`terraform/` & `security/scanner.py`)

- **KMS Encryption**: Customer-managed KMS key with `enable_key_rotation = true` encrypts S3, SQS, DynamoDB, CloudWatch Logs, Secrets Manager, and RDS.
- **Network Isolation**: RDS placed in private subnets (`publicly_accessible = false`), DB security group accepts PostgreSQL traffic solely from the application security group, and the VPC default security group drops all ingress/egress.
- **Compute Hardening**: EC2 instances enforce IMDSv2 (`http_tokens = "required"`), disable public IP auto-assignment, and encrypt root EBS volumes.
- **Static IaC Scanning**: `security/scanner.py` evaluates Terraform HCL against `CX-TF-001`..`CX-TF-006` and integrates with Checkov when installed.
