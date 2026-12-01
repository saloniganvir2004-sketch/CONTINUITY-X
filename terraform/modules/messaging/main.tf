variable "name_prefix" {
  type = string
}

variable "kms_key_arn" {
  type = string
}

resource "aws_sqs_queue" "sync_dlq" {
  name                      = "${var.name_prefix}-sync-dlq"
  message_retention_seconds = 1209600
  kms_master_key_id         = var.kms_key_arn
}

resource "aws_sqs_queue" "sync_queue" {
  name                       = "${var.name_prefix}-sync-queue"
  visibility_timeout_seconds = 60
  message_retention_seconds  = 345600
  kms_master_key_id          = var.kms_key_arn

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.sync_dlq.arn
    maxReceiveCount     = 5
  })
}

resource "aws_cloudwatch_event_bus" "continuity" {
  name = "${var.name_prefix}-events"
}

output "sync_queue_url" {
  value = aws_sqs_queue.sync_queue.url
}

output "sync_queue_arn" {
  value = aws_sqs_queue.sync_queue.arn
}

output "sync_queue_name" {
  value = aws_sqs_queue.sync_queue.name
}

output "sync_dlq_url" {
  value = aws_sqs_queue.sync_dlq.url
}

output "sync_dlq_arn" {
  value = aws_sqs_queue.sync_dlq.arn
}

output "sync_dlq_name" {
  value = aws_sqs_queue.sync_dlq.name
}
