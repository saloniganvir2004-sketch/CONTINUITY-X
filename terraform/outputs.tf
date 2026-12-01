output "vpc_id" {
  description = "Primary VPC ID."
  value       = module.networking.vpc_id
}

output "backup_bucket_name" {
  description = "Encrypted S3 backup bucket name."
  value       = module.storage.backup_bucket_name
}

output "sync_queue_url" {
  description = "SQS synchronization queue URL."
  value       = module.messaging.sync_queue_url
}

output "sync_dlq_url" {
  description = "SQS dead-letter queue URL."
  value       = module.messaging.sync_dlq_url
}

output "idempotency_table_name" {
  description = "DynamoDB table storing idempotency keys."
  value       = module.database.idempotency_table_name
}

output "sync_processor_lambda_name" {
  description = "Lambda function name processing sync events."
  value       = module.compute.sync_processor_lambda_name
}

output "kms_key_arn" {
  description = "KMS customer-managed key ARN."
  value       = module.security.kms_key_arn
}

output "rds_endpoint" {
  description = "RDS PostgreSQL endpoint (null when enable_rds = false)."
  value       = module.database.rds_endpoint
}

output "dr_secondary_bucket_name" {
  description = "Secondary region DR vault bucket (null when enable_cross_region_dr = false)."
  value       = module.disaster_recovery.secondary_bucket_name
}
