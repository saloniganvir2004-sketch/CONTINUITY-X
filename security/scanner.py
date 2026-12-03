"""Module I: Terraform Security & Compliance Scanner (Native Policy Engine + Checkov integration)."""

import json
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass
class SecurityFinding:
    rule_id: str
    severity: str
    file_path: str
    description: str
    status: str  # PASS | FAIL


class TerraformSecurityScanner:
    """Scans Terraform HCL files for AWS security best practices and invokes Checkov if installed."""

    def __init__(self, terraform_dir: Path) -> None:
        self.terraform_dir = terraform_dir

    def scan(self) -> dict[str, Any]:
        tf_files = sorted(self.terraform_dir.rglob("*.tf"))
        findings: list[SecurityFinding] = []
        full_corpus: dict[str, str] = {}

        for tf_file in tf_files:
            rel = str(tf_file.relative_to(self.terraform_dir))
            content = tf_file.read_text(encoding="utf-8")
            full_corpus[rel] = content

            # Rule CX-TF-001: No hardcoded AWS access keys
            has_key = bool(re.search(r"AKIA[0-9A-Z]{16}", content))
            findings.append(
                SecurityFinding(
                    rule_id="CX-TF-001",
                    severity="CRITICAL",
                    file_path=rel,
                    description="No hardcoded AWS access keys (AKIA...) in Terraform configuration",
                    status="FAIL" if has_key else "PASS",
                )
            )

            # Rule CX-TF-002: Security groups must not expose SSH/DB ports to 0.0.0.0/0
            open_ssh_db = bool(
                re.search(r"(from_port\s*=\s*(22|5432|3306)).*0\.0\.0\.0/0", content, re.DOTALL)
            )
            findings.append(
                SecurityFinding(
                    rule_id="CX-TF-002",
                    severity="HIGH",
                    file_path=rel,
                    description="Restrict SSH/Database ingress from 0.0.0.0/0",
                    status="FAIL" if open_ssh_db else "PASS",
                )
            )

            # Rule CX-TF-003: S3 buckets must have public access block or encryption
            if 'resource "aws_s3_bucket"' in content:
                has_pab = "aws_s3_bucket_public_access_block" in content
                has_enc = "aws_s3_bucket_server_side_encryption_configuration" in content
                findings.append(
                    SecurityFinding(
                        rule_id="CX-TF-003",
                        severity="HIGH",
                        file_path=rel,
                        description="S3 buckets enforce Public Access Block and server-side encryption",
                        status="PASS" if (has_pab and has_enc) else "FAIL",
                    )
                )

            # Rule CX-TF-004: KMS keys must enable automatic rotation
            if 'resource "aws_kms_key"' in content:
                has_rot = bool(re.search(r"enable_key_rotation\s*=\s*true", content))
                findings.append(
                    SecurityFinding(
                        rule_id="CX-TF-004",
                        severity="MEDIUM",
                        file_path=rel,
                        description="AWS KMS keys enable annual key rotation",
                        status="PASS" if has_rot else "FAIL",
                    )
                )

            # Rule CX-TF-005: RDS instances must have storage_encrypted = true & publicly_accessible = false
            if 'resource "aws_db_instance"' in content:
                enc_ok = bool(re.search(r"storage_encrypted\s*=\s*true", content))
                priv_ok = bool(re.search(r"publicly_accessible\s*=\s*false", content))
                findings.append(
                    SecurityFinding(
                        rule_id="CX-TF-005",
                        severity="HIGH",
                        file_path=rel,
                        description="RDS PostgreSQL enforces encrypted storage and non-public access",
                        status="PASS" if (enc_ok and priv_ok) else "FAIL",
                    )
                )

            # Rule CX-TF-006: SQS queues must enable encryption
            if 'resource "aws_sqs_queue"' in content:
                sqs_enc = "kms_master_key_id" in content or "sqs_managed_sse_enabled" in content
                findings.append(
                    SecurityFinding(
                        rule_id="CX-TF-006",
                        severity="MEDIUM",
                        file_path=rel,
                        description="SQS queues enforce server-side encryption",
                        status="PASS" if sqs_enc else "FAIL",
                    )
                )

        passed = sum(1 for f in findings if f.status == "PASS")
        failed = sum(1 for f in findings if f.status == "FAIL")

        checkov_info: dict[str, Any] = {"installed": False, "executed": False}
        checkov_bin = shutil.which("checkov")
        if checkov_bin and tf_files:
            checkov_info["installed"] = True
            try:
                proc = subprocess.run(
                    [checkov_bin, "-d", str(self.terraform_dir), "-o", "json", "--quiet"],
                    capture_output=True,
                    check=False,
                    text=True,
                    timeout=60,
                )
                checkov_info["executed"] = True
                checkov_info["exit_code"] = proc.returncode
                if proc.stdout.strip():
                    parsed = json.loads(proc.stdout)
                    summary = parsed.get("summary", {}) if isinstance(parsed, dict) else {}
                    checkov_info["summary"] = summary
            except Exception as exc:  # noqa: BLE001
                checkov_info["error"] = str(exc)

        return {
            "terraform_files_scanned": len(tf_files),
            "rules_evaluated": len(findings),
            "passed": passed,
            "failed": failed,
            "pass_rate_pct": round((passed / len(findings)) * 100.0, 2) if findings else 100.0,
            "checkov": checkov_info,
            "findings": [asdict(f) for f in findings],
        }
