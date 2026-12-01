terraform {
  required_providers {
    aws = {
      source                = "hashicorp/aws"
      configuration_aliases = [aws.dr_secondary]
    }
  }
}

variable "name_prefix" {
  type = string
}

variable "enable_cross_region_dr" {
  type    = bool
  default = false
}

variable "primary_bucket_id" {
  type = string
}

variable "primary_bucket_arn" {
  type = string
}

variable "replication_role_arn" {
  type = string
}

data "aws_caller_identity" "current" {}

resource "aws_s3_bucket" "dr_vault" {
  count         = var.enable_cross_region_dr ? 1 : 0
  provider      = aws.dr_secondary
  bucket        = "${var.name_prefix}-dr-vault-${data.aws_caller_identity.current.account_id}"
  force_destroy = false
}

resource "aws_s3_bucket_versioning" "dr_vault" {
  count    = var.enable_cross_region_dr ? 1 : 0
  provider = aws.dr_secondary
  bucket   = aws_s3_bucket.dr_vault[0].id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "dr_vault" {
  count    = var.enable_cross_region_dr ? 1 : 0
  provider = aws.dr_secondary
  bucket   = aws_s3_bucket.dr_vault[0].id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "dr_vault" {
  count                   = var.enable_cross_region_dr ? 1 : 0
  provider                = aws.dr_secondary
  bucket                  = aws_s3_bucket.dr_vault[0].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

output "secondary_bucket_name" {
  value = var.enable_cross_region_dr ? aws_s3_bucket.dr_vault[0].id : null
}
