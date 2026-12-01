# Contributing to CONTINUITY-X

Thank you for contributing to CONTINUITY-X.

## Engineering Standards

1. **Zero Secret Leakage**: Never commit `.env`, `.tfstate`, AWS credentials, private keys, or real patient data. Use synthetic data (`SYN-*`) exclusively in tests and demonstrations.
2. **Data Integrity First**: Any synchronization or recovery change must preserve idempotency ledger enforcement, SHA-256 payload checksum verification, and explicit conflict-resolution auditability.
3. **Reproducible Verification**: Every new failure mode or bug fix must include a corresponding `pytest` test case.
4. **Infrastructure Safety**: All Terraform changes must pass `terraform fmt -check -recursive`, `terraform validate`, and security policy checks (`security/scanner.py` / Checkov) before merging.

## Pull Request Workflow

```bash
python3.12 -m pytest -v tests
PYTHONPATH=. python3.12 benchmarks/runner.py
./scripts/validate_terraform.sh
```
