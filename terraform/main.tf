locals {
  name_prefix = "${var.project_name}-${var.environment}"

  common_tags = {
    Project     = "CONTINUITY-X"
    Environment = var.environment
    ManagedBy   = "Terraform"
    Workload    = "operational-continuity"
  }
}

module "security" {
  source        = "./modules/security"
  name_prefix   = local.name_prefix
  vpc_id        = module.networking.vpc_id
  vpc_cidr      = var.vpc_cidr
  allowed_cidrs = var.allowed_cidr_blocks
}

module "networking" {
  source             = "./modules/networking"
  name_prefix        = local.name_prefix
  vpc_cidr           = var.vpc_cidr
  enable_nat_gateway = var.enable_nat_gateway
}

module "storage" {
  source      = "./modules/storage"
  name_prefix = local.name_prefix
  kms_key_arn = module.security.kms_key_arn
}

module "messaging" {
  source      = "./modules/messaging"
  name_prefix = local.name_prefix
  kms_key_arn = module.security.kms_key_arn
}

module "iam" {
  source             = "./modules/iam"
  name_prefix        = local.name_prefix
  backup_bucket_arn  = module.storage.backup_bucket_arn
  sqs_queue_arn      = module.messaging.sync_queue_arn
  sqs_dlq_arn        = module.messaging.sync_dlq_arn
  kms_key_arn        = module.security.kms_key_arn
  db_secret_arn      = module.security.db_credentials_secret_arn
  dynamodb_table_arn = module.database.idempotency_table_arn
}

module "database" {
  source               = "./modules/database"
  name_prefix          = local.name_prefix
  enable_rds           = var.enable_rds
  rds_instance_class   = var.rds_instance_class
  db_name              = var.db_name
  db_username          = var.db_username
  private_subnet_ids   = module.networking.private_subnet_ids
  db_security_group_id = module.security.db_security_group_id
  kms_key_arn          = module.security.kms_key_arn
  secret_arn           = module.security.db_credentials_secret_arn
}

module "compute" {
  source                 = "./modules/compute"
  name_prefix            = local.name_prefix
  enable_ec2_compute     = var.enable_ec2_compute
  ec2_instance_type      = var.ec2_instance_type
  public_subnet_id       = module.networking.public_subnet_ids[0]
  app_security_group_id  = module.security.app_security_group_id
  ec2_instance_profile   = module.iam.ec2_instance_profile_name
  lambda_role_arn        = module.iam.lambda_role_arn
  sqs_queue_arn          = module.messaging.sync_queue_arn
  sqs_queue_url          = module.messaging.sync_queue_url
  sqs_dlq_arn            = module.messaging.sync_dlq_arn
  kms_key_arn            = module.security.kms_key_arn
  backup_bucket_name     = module.storage.backup_bucket_name
  idempotency_table_name = module.database.idempotency_table_name
}

module "monitoring" {
  source         = "./modules/monitoring"
  name_prefix    = local.name_prefix
  sqs_queue_name = module.messaging.sync_queue_name
  sqs_dlq_name   = module.messaging.sync_dlq_name
  lambda_name    = module.compute.sync_processor_lambda_name
  alarm_email    = var.alarm_email
  kms_key_arn    = module.security.kms_key_arn
}

module "disaster_recovery" {
  source                 = "./modules/disaster-recovery"
  providers              = { aws.dr_secondary = aws.dr_secondary }
  name_prefix            = local.name_prefix
  enable_cross_region_dr = var.enable_cross_region_dr
  primary_bucket_id      = module.storage.backup_bucket_name
  primary_bucket_arn     = module.storage.backup_bucket_arn
  replication_role_arn   = module.iam.replication_role_arn
}
