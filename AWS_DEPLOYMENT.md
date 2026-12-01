# AWS Deployment Runbook

> **Status Notice:** CONTINUITY-X v1.0 runs locally with zero AWS credentials (`CX_CLOUD_MODE=local_emulated`). Terraform modules are ready for AWS provisioning when explicitly authorized by an operator.

## Pre-Deployment Cost & Security Checklist

1. Confirm AWS CLI identity (`aws sts get-caller-identity`) targets the intended sandbox or non-production account.
2. Review `terraform/environments/dev/terraform.tfvars.example`:
   - `enable_nat_gateway = false` (avoids ~\$32/month NAT Gateway charge)
   - `enable_ec2_compute = false` (serverless Lambda + DynamoDB pay-per-request only)
   - `enable_rds = false` (enable only when PostgreSQL primary is required)
   - `enable_cross_region_dr = false` (enable in staging/production)
3. Configure an AWS Budgets alert in the AWS Billing Console before applying.

## Step-by-Step Deployment

```bash
cd terraform
cp environments/dev/terraform.tfvars.example environments/dev/terraform.tfvars
terraform init -backend=false
terraform validate
terraform plan -var-file=environments/dev/terraform.tfvars -out=dev.tfplan
```

Review `dev.tfplan` carefully, then apply only after explicit approval:

```bash
terraform apply dev.tfplan
terraform output
```

## Connecting Application Runtime to Provisioned AWS Resources

Update `.env` (copied from `.env.example`, never committed):

```ini
CX_CLOUD_MODE=aws
AWS_REGION=ap-northeast-1
CX_S3_BACKUP_BUCKET=<output backup_bucket_name>
CX_SQS_QUEUE_URL=<output sync_queue_url>
CX_DYNAMODB_IDEMPOTENCY_TABLE=<output idempotency_table_name>
CX_KMS_KEY_ID=<output kms_key_arn>
```

## Cleanup / Destruction

```bash
cd terraform
terraform destroy -var-file=environments/dev/terraform.tfvars
```
