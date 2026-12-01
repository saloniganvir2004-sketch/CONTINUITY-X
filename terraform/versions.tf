terraform {
  required_version = ">= 1.6.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.70"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.6"
    }
  }

  # Remote state configuration (uncomment and supply backend.hcl per environment).
  # See TERRAFORM_GUIDE.md for encrypted S3 + DynamoDB state locking bootstrap.
  # backend "s3" {
  #   encrypt        = true
  #   dynamodb_table = "continuity-x-tf-locks"
  # }
}
