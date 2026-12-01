variable "name_prefix" {
  type = string
}

variable "enable_rds" {
  type    = bool
  default = false
}

variable "rds_instance_class" {
  type    = string
  default = "db.t4g.micro"
}

variable "db_name" {
  type    = string
  default = "continuity_x"
}

variable "db_username" {
  type      = string
  sensitive = true
}

variable "private_subnet_ids" {
  type = list(string)
}

variable "db_security_group_id" {
  type = string
}

variable "kms_key_arn" {
  type = string
}

variable "secret_arn" {
  type = string
}

resource "aws_dynamodb_table" "idempotency" {
  name         = "${var.name_prefix}-idempotency-ledger"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "idempotency_key"

  attribute {
    name = "idempotency_key"
    type = "S"
  }

  ttl {
    attribute_name = "expires_at"
    enabled        = true
  }

  point_in_time_recovery {
    enabled = true
  }

  server_side_encryption {
    enabled     = true
    kms_key_arn = var.kms_key_arn
  }
}

resource "aws_db_subnet_group" "main" {
  count      = var.enable_rds ? 1 : 0
  name       = "${var.name_prefix}-db-subnet-group"
  subnet_ids = var.private_subnet_ids
}

resource "aws_db_instance" "primary" {
  count                         = var.enable_rds ? 1 : 0
  identifier                    = "${var.name_prefix}-postgres"
  engine                        = "postgres"
  engine_version                = "16.4"
  instance_class                = var.rds_instance_class
  allocated_storage             = 20
  max_allocated_storage         = 50
  db_name                       = var.db_name
  username                      = var.db_username
  manage_master_user_password   = true
  master_user_secret_kms_key_id = var.kms_key_arn
  db_subnet_group_name          = aws_db_subnet_group.main[0].name
  vpc_security_group_ids        = [var.db_security_group_id]
  storage_encrypted             = true
  kms_key_id                    = var.kms_key_arn
  publicly_accessible           = false
  backup_retention_period       = 7
  skip_final_snapshot           = true
  deletion_protection           = false
}

output "idempotency_table_name" {
  value = aws_dynamodb_table.idempotency.name
}

output "idempotency_table_arn" {
  value = aws_dynamodb_table.idempotency.arn
}

output "rds_endpoint" {
  value = var.enable_rds ? aws_db_instance.primary[0].endpoint : null
}
