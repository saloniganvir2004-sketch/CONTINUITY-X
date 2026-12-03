"""Cloud service adapters supporting local emulation (zero AWS deps) and real AWS via boto3."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from backend.config import Settings
from backend.fault_state import FaultController


class CloudUnavailableError(RuntimeError):
    """Raised when a cloud dependency is unavailable due to fault injection or real failure."""


@dataclass
class StoragePutResult:
    location: str
    bucket_or_dir: str
    key: str
    size_bytes: int
    mode: str


class CloudAdapter:
    """Unified cloud infrastructure adapter for S3, SQS, and CloudWatch."""

    def __init__(self, settings: Settings, fault_controller: FaultController) -> None:
        self.settings = settings
        self.fault_controller = fault_controller
        self._s3 = None
        self._sqs = None
        self._cw = None

        if self.settings.cloud_mode == "aws":
            self._s3 = boto3.client("s3", region_name=self.settings.aws_region)
            self._sqs = boto3.client("sqs", region_name=self.settings.aws_region)
            self._cw = boto3.client("cloudwatch", region_name=self.settings.aws_region)

    def put_object(self, key: str, data: bytes) -> StoragePutResult:
        """Upload backup or artifact to simulated S3 or real S3."""
        if not self.fault_controller.is_storage_available():
            raise CloudUnavailableError("Cloud object storage (S3) is unreachable")

        if self.settings.cloud_mode == "aws" and self.settings.s3_backup_bucket and self._s3:
            try:
                extra: dict[str, Any] = {"ServerSideEncryption": "aws:kms"}
                if self.settings.kms_key_id:
                    extra["SSEKMSKeyId"] = self.settings.kms_key_id
                self._s3.put_object(
                    Bucket=self.settings.s3_backup_bucket,
                    Key=key,
                    Body=data,
                    **extra,
                )
                return StoragePutResult(
                    location=f"s3://{self.settings.s3_backup_bucket}/{key}",
                    bucket_or_dir=self.settings.s3_backup_bucket,
                    key=key,
                    size_bytes=len(data),
                    mode="aws",
                )
            except (BotoCoreError, ClientError) as exc:
                raise CloudUnavailableError(f"S3 upload failed: {exc}") from exc

        target_path = self.settings.local_cloud_storage_dir / key
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_bytes(data)
        return StoragePutResult(
            location=str(target_path),
            bucket_or_dir=str(self.settings.local_cloud_storage_dir),
            key=key,
            size_bytes=len(data),
            mode="local_emulated",
        )

    def get_object(self, key: str) -> bytes:
        if not self.fault_controller.is_storage_available():
            raise CloudUnavailableError("Cloud object storage (S3) is unreachable")

        if self.settings.cloud_mode == "aws" and self.settings.s3_backup_bucket and self._s3:
            try:
                resp = self._s3.get_object(Bucket=self.settings.s3_backup_bucket, Key=key)
                return resp["Body"].read()
            except (BotoCoreError, ClientError) as exc:
                raise CloudUnavailableError(f"S3 download failed: {exc}") from exc

        target_path = self.settings.local_cloud_storage_dir / key
        if not target_path.exists():
            raise FileNotFoundError(f"Simulated S3 object not found: {key}")
        return target_path.read_bytes()

    def publish_queue_event(self, message_id: str, payload: dict[str, Any]) -> str:
        """Publish synchronization or recovery event to SQS or local simulated queue."""
        if not self.fault_controller.is_queue_available():
            raise CloudUnavailableError("Message queue (SQS) is unavailable")

        if self.settings.cloud_mode == "aws" and self.settings.sqs_queue_url and self._sqs:
            try:
                resp = self._sqs.send_message(
                    QueueUrl=self.settings.sqs_queue_url,
                    MessageBody=json.dumps(payload, sort_keys=True),
                    MessageDeduplicationId=message_id
                    if self.settings.sqs_queue_url.endswith(".fifo")
                    else None,
                )
                return resp.get("MessageId", message_id)
            except (BotoCoreError, ClientError) as exc:
                raise CloudUnavailableError(f"SQS send_message failed: {exc}") from exc

        q_file = self.settings.local_queue_dir / f"{message_id}.json"
        q_file.write_text(
            json.dumps(
                {
                    "message_id": message_id,
                    "published_at": datetime.now(UTC).isoformat(),
                    "payload": payload,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        return message_id

    def count_queued_cloud_messages(self) -> int:
        if not self.fault_controller.is_queue_available():
            return -1
        if self.settings.cloud_mode == "aws" and self.settings.sqs_queue_url and self._sqs:
            try:
                resp = self._sqs.get_queue_attributes(
                    QueueUrl=self.settings.sqs_queue_url,
                    AttributeNames=["ApproximateNumberOfMessages"],
                )
                return int(resp["Attributes"].get("ApproximateNumberOfMessages", 0))
            except (BotoCoreError, ClientError):
                return -1
        return len(list(self.settings.local_queue_dir.glob("*.json")))

    def emit_metric(self, metric_name: str, value: float, unit: str = "Count") -> bool:
        """Emit CloudWatch metric when in AWS mode; returns True if emitted to AWS."""
        if (
            self.settings.cloud_mode == "aws"
            and self._cw
            and self.fault_controller.is_cloud_reachable()
        ):
            try:
                self._cw.put_metric_data(
                    Namespace="CONTINUITY-X",
                    MetricData=[
                        {
                            "MetricName": metric_name,
                            "Value": float(value),
                            "Unit": unit,
                            "Dimensions": [
                                {"Name": "FacilityId", "Value": self.settings.facility_id},
                                {"Name": "Environment", "Value": self.settings.cx_env},
                            ],
                        }
                    ],
                )
                return True
            except (BotoCoreError, ClientError):
                return False
        return False

    def get_aws_configuration_status(self) -> dict[str, Any]:
        """Report honest configuration status without fabricating live AWS resources."""
        return {
            "cloud_mode": self.settings.cloud_mode,
            "aws_region": self.settings.aws_region,
            "s3_backup_bucket_configured": bool(self.settings.s3_backup_bucket),
            "sqs_queue_configured": bool(self.settings.sqs_queue_url),
            "dynamodb_idempotency_configured": bool(self.settings.dynamodb_idempotency_table),
            "kms_key_configured": bool(self.settings.kms_key_id),
            "local_simulated_s3_objects": len(
                list(self.settings.local_cloud_storage_dir.rglob("*"))
            )
            if self.settings.local_cloud_storage_dir.exists()
            else 0,
            "local_simulated_sqs_messages": len(list(self.settings.local_queue_dir.glob("*.json")))
            if self.settings.local_queue_dir.exists()
            else 0,
        }
