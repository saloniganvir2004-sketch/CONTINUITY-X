variable "project_name" {
  description = "Project identifier used in resource naming."
  type        = string
  default     = "continuity-x"
}

variable "environment" {
  description = "Deployment environment (dev, staging, production)."
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "staging", "production"], var.environment)
    error_message = "Environment must be one of: dev, staging, production."
  }
}

variable "aws_region" {
  description = "Primary AWS region."
  type        = string
  default     = "ap-northeast-1"
}

variable "dr_secondary_region" {
  description = "Secondary AWS region for cross-region backup replication and DR."
  type        = string
  default     = "ap-southeast-1"
}

variable "vpc_cidr" {
  description = "CIDR block for the primary VPC."
  type        = string
  default     = "10.20.0.0/16"
}

variable "enable_nat_gateway" {
  description = "Enable NAT Gateway for private subnets. Keep false in dev to avoid hourly charges."
  type        = bool
  default     = false
}

variable "enable_ec2_compute" {
  description = "Provision EC2 application host. Disable when running serverless-only or local-first."
  type        = bool
  default     = false
}

variable "ec2_instance_type" {
  description = "EC2 instance type (Free Tier / ARM64 Graviton cost-efficient default)."
  type        = string
  default     = "t4g.micro"
}

variable "enable_rds" {
  description = "Provision Amazon RDS PostgreSQL primary instance."
  type        = bool
  default     = false
}

variable "rds_instance_class" {
  description = "RDS PostgreSQL instance class."
  type        = string
  default     = "db.t4g.micro"
}

variable "db_name" {
  description = "Logical database name for RDS PostgreSQL."
  type        = string
  default     = "continuity_x"
}

variable "db_username" {
  description = "Master username for RDS PostgreSQL (password managed via Secrets Manager)."
  type        = string
  default     = "cx_admin"
  sensitive   = true
}

variable "allowed_cidr_blocks" {
  description = "Trusted CIDR blocks allowed to access application HTTPS endpoints."
  type        = list(string)
  default     = ["10.20.0.0/16"]
}

variable "alarm_email" {
  description = "Optional email address for CloudWatch SNS alerts."
  type        = string
  default     = ""
}

variable "enable_cross_region_dr" {
  description = "Enable secondary-region S3 disaster recovery vault."
  type        = bool
  default     = false
}
