# CONTINUITY-X Terraform Infrastructure

Modular Infrastructure as Code for deploying the CONTINUITY-X AWS cloud continuity plane.

> **Important:** Terraform files in this directory define reproducible AWS infrastructure templates. Resources are **not** provisioned until you explicitly initialize and apply with AWS credentials.

## Modules

- `modules/networking`: VPC, public/private subnets across 2 AZs, Internet Gateway, optional NAT Gateway (`enable_nat_gateway = false` by default to avoid NAT hourly charges), and locked-down default SG.
- `modules/security`: Customer-managed KMS key with annual rotation, Secrets Manager secrets, and least-privilege App/DB Security Groups.
- `modules/iam`: Least-privilege IAM roles for Sync Lambda, EC2 App Node, and S3 DR replication.
- `modules/storage`: Versioned, KMS-encrypted S3 backup bucket with Public Access Block and lifecycle transitions.
- `modules/messaging`: KMS-encrypted SQS Sync Queue + Dead-Letter Queue (`maxReceiveCount = 5`) + EventBridge event bus.
- `modules/database`: Pay-per-request DynamoDB idempotency ledger (PITR + KMS) and optional RDS PostgreSQL (`enable_rds = false` by default) with Secrets Manager-managed master password.
- `modules/compute`: ARM64 Python 3.12 Sync Processor Lambda (`lambda_sync.py`) triggered by SQS, plus optional Graviton `t4g.micro` EC2 node with IMDSv2 enforced.
- `modules/monitoring`: CloudWatch alarms for DLQ depth and Lambda errors, encrypted log group, and SNS alerts topic.
- `modules/disaster-recovery`: Cross-region S3 DR vault in secondary region (`ap-southeast-1` default).

## Standard Workflow

```bash
cd terraform
terraform fmt -check -recursive
terraform init -backend=false
terraform validate
terraform plan -var-file=environments/dev/terraform.tfvars.example
```

To deploy (requires AWS credentials and explicit user approval):

```bash
terraform init -backend-config=environments/production/backend.hcl
terraform apply -var-file=environments/production/terraform.tfvars
```

To inspect outputs and tear down:

```bash
terraform output
terraform destroy -var-file=environments/dev/terraform.tfvars
```
