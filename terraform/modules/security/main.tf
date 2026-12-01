variable "name_prefix" {
  type = string
}

variable "vpc_id" {
  type = string
}

variable "vpc_cidr" {
  type = string
}

variable "allowed_cidrs" {
  type = list(string)
}

data "aws_caller_identity" "current" {}

resource "aws_kms_key" "continuity" {
  description             = "Customer-managed KMS key for ${var.name_prefix} encryption at rest"
  deletion_window_in_days = 14
  enable_key_rotation     = true

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "EnableRootPermissions"
        Effect = "Allow"
        Principal = {
          AWS = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:root"
        }
        Action   = "kms:*"
        Resource = "*"
      },
      {
        Sid    = "AllowCloudWatchLogsUse"
        Effect = "Allow"
        Principal = {
          Service = "logs.amazonaws.com"
        }
        Action = [
          "kms:Encrypt*",
          "kms:Decrypt*",
          "kms:ReEncrypt*",
          "kms:GenerateDataKey*",
          "kms:Describe*"
        ]
        Resource = "*"
      }
    ]
  })
}

resource "aws_kms_alias" "continuity" {
  name          = "alias/${var.name_prefix}-cmk"
  target_key_id = aws_kms_key.continuity.key_id
}

resource "aws_secretsmanager_secret" "api_token" {
  name                    = "${var.name_prefix}/api-auth-token"
  description             = "API authentication secret for CONTINUITY-X edge-to-cloud gateway"
  kms_key_id              = aws_kms_key.continuity.arn
  recovery_window_in_days = 7
}

resource "aws_secretsmanager_secret" "db_credentials" {
  name                    = "${var.name_prefix}/db-credentials"
  description             = "Managed database credentials secret reference"
  kms_key_id              = aws_kms_key.continuity.arn
  recovery_window_in_days = 7
}

resource "aws_security_group" "app" {
  name        = "${var.name_prefix}-app-sg"
  description = "Restrictive ingress for CONTINUITY-X application nodes"
  vpc_id      = var.vpc_id

  ingress {
    description = "TLS HTTPS from trusted CIDR ranges"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = var.allowed_cidrs
  }

  egress {
    description = "HTTPS outbound to AWS APIs and dependencies"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    description = "PostgreSQL traffic to private database subnet"
    from_port   = 5432
    to_port     = 5432
    protocol    = "tcp"
    cidr_blocks = [var.vpc_cidr]
  }
}

resource "aws_security_group" "db" {
  name        = "${var.name_prefix}-db-sg"
  description = "Restrictive database access from application security group only"
  vpc_id      = var.vpc_id

  ingress {
    description     = "PostgreSQL from application security group"
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.app.id]
  }
}

output "kms_key_arn" {
  value = aws_kms_key.continuity.arn
}

output "app_security_group_id" {
  value = aws_security_group.app.id
}

output "db_security_group_id" {
  value = aws_security_group.db.id
}

output "db_credentials_secret_arn" {
  value = aws_secretsmanager_secret.db_credentials.arn
}
