variable "name_prefix" {
  type = string
}

variable "enable_ec2_compute" {
  type    = bool
  default = false
}

variable "ec2_instance_type" {
  type    = string
  default = "t4g.micro"
}

variable "public_subnet_id" {
  type = string
}

variable "app_security_group_id" {
  type = string
}

variable "ec2_instance_profile" {
  type = string
}

variable "lambda_role_arn" {
  type = string
}

variable "sqs_queue_arn" {
  type = string
}

variable "sqs_queue_url" {
  type = string
}

variable "sqs_dlq_arn" {
  type = string
}

variable "kms_key_arn" {
  type = string
}

variable "backup_bucket_name" {
  type = string
}

variable "idempotency_table_name" {
  type = string
}

data "archive_file" "sync_lambda" {
  type        = "zip"
  source_file = "${path.module}/lambda_sync.py"
  output_path = "${path.module}/lambda_sync.zip"
}

resource "aws_lambda_function" "sync_processor" {
  #checkov:skip=CKV_AWS_117:Cost-conscious serverless deployment avoids NAT Gateway charges in dev; Lambda accesses AWS APIs via IAM+TLS.
  #checkov:skip=CKV_AWS_272:Local archive deployment in v1.0; AWS Signer code-signing configured in production CI/CD pipeline.
  function_name                  = "${var.name_prefix}-sync-processor"
  role                           = var.lambda_role_arn
  handler                        = "lambda_sync.handler"
  runtime                        = "python3.12"
  architectures                  = ["arm64"]
  filename                       = data.archive_file.sync_lambda.output_path
  source_code_hash               = data.archive_file.sync_lambda.output_base64sha256
  timeout                        = 30
  memory_size                    = 256
  reserved_concurrent_executions = 5
  kms_key_arn                    = var.kms_key_arn

  dead_letter_config {
    target_arn = var.sqs_dlq_arn
  }

  tracing_config {
    mode = "Active"
  }

  environment {
    variables = {
      IDEMPOTENCY_TABLE = var.idempotency_table_name
      BACKUP_BUCKET     = var.backup_bucket_name
    }
  }
}

resource "aws_lambda_event_source_mapping" "sqs_trigger" {
  event_source_arn = var.sqs_queue_arn
  function_name    = aws_lambda_function.sync_processor.arn
  batch_size       = 10
}

data "aws_ami" "al2023_arm64" {
  count       = var.enable_ec2_compute ? 1 : 0
  most_recent = true
  owners      = ["amazon"]

  filter {
    name   = "name"
    values = ["al2023-ami-2023.*-arm64"]
  }
}

resource "aws_instance" "app_node" {
  count                       = var.enable_ec2_compute ? 1 : 0
  ami                         = data.aws_ami.al2023_arm64[0].id
  instance_type               = var.ec2_instance_type
  subnet_id                   = var.public_subnet_id
  vpc_security_group_ids      = [var.app_security_group_id]
  iam_instance_profile        = var.ec2_instance_profile
  associate_public_ip_address = false

  metadata_options {
    http_endpoint = "enabled"
    http_tokens   = "required"
  }

  root_block_device {
    encrypted   = true
    volume_type = "gp3"
    volume_size = 20
  }

  tags = {
    Name = "${var.name_prefix}-edge-gateway"
  }
}

output "sync_processor_lambda_name" {
  value = aws_lambda_function.sync_processor.function_name
}

output "ec2_instance_id" {
  value = var.enable_ec2_compute ? aws_instance.app_node[0].id : null
}
