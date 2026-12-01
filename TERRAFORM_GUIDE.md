# CONTINUITY-X Terraform Infrastructure Guide

## Directory Layout

```text
terraform/
├── main.tf
├── versions.tf
├── providers.tf
├── variables.tf
├── outputs.tf
├── README.md
├── policies/
│   └── s3-enforce-kms-tls.json
├── environments/
│   ├── dev/terraform.tfvars.example
│   ├── staging/terraform.tfvars.example
│   └── production/
│       ├── terraform.tfvars.example
│       └── backend.hcl.example
└── modules/
    ├── networking/
    ├── security/
    ├── iam/
    ├── storage/
    ├── messaging/
    ├── database/
    ├── compute/
    ├── monitoring/
    └── disaster-recovery/
```

## Module Responsibilities

| Module | Resources Managed | Cost & Security Notes |
|---|---|---|
| `networking` | VPC, 2 Public Subnets, 2 Private Subnets, IGW, Route Tables, locked-down Default SG | `enable_nat_gateway = false` by default to prevent NAT hourly costs in dev |
| `security` | Customer-Managed KMS Key (`enable_key_rotation = true`), Secrets Manager secrets, App & DB SGs | Restrictive SG ingress; DB SG accepts TCP 5432 only from App SG |
| `iam` | Least-privilege roles for Sync Lambda, EC2 App Node, and S3 Replication | Scoped ARNs; no wildcard `*` administrative policies |
| `storage` | Versioned S3 backup bucket, KMS SSE, Public Access Block, lifecycle rules | Blocks all public ACLs/policies; transitions non-current versions to `STANDARD_IA` |
| `messaging` | KMS-encrypted SQS Sync Queue + DLQ (`maxReceiveCount = 5`), EventBridge bus | Guarantees failed events isolate into DLQ |
| `database` | DynamoDB Idempotency Ledger (`PAY_PER_REQUEST`, PITR, KMS) + optional RDS PostgreSQL | `enable_rds = false` by default; RDS uses `manage_master_user_password = true` |
| `compute` | ARM64 Python 3.12 Lambda (`lambda_sync.py`) + optional Graviton `t4g.micro` EC2 | IMDSv2 enforced (`http_tokens = "required"`), encrypted `gp3` EBS |
| `monitoring` | CloudWatch DLQ/Lambda Alarms, encrypted Log Group, KMS-encrypted SNS Topic | Immediate alerting on DLQ messages or persistent Lambda errors |
| `disaster-recovery` | Cross-region S3 vault in `ap-southeast-1` (`aws.dr_secondary` provider alias) | Opt-in via `enable_cross_region_dr = true` |

## Remote State Architecture

Production deployments use encrypted S3 state with DynamoDB state locking (`terraform/environments/production/backend.hcl.example`):

1. Provision a bootstrap S3 bucket (versioning + KMS encryption + Public Access Block) and DynamoDB table (`LockID` string hash key).
2. Copy `backend.hcl.example` to `backend.hcl` (git-ignored) and fill in your account bucket name.
3. Uncomment the `backend "s3"` block in `terraform/versions.tf` and run:

```bash
cd terraform
terraform init -backend-config=environments/production/backend.hcl
```

## Standard Terraform Commands

```bash
cd terraform
terraform fmt -check -recursive
terraform init -backend=false
terraform validate
terraform plan -var-file=environments/dev/terraform.tfvars.example
```

## Teardown (Cost Safety)

```bash
cd terraform
terraform destroy -var-file=environments/dev/terraform.tfvars.example
```

Never commit `*.tfstate`, `*.tfstate.*`, `.terraform/`, or populated `*.tfvars` files containing environment secrets.
