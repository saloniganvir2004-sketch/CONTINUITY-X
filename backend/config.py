"""Configuration management for CONTINUITY-X using Pydantic Settings."""

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Application settings loaded from environment or .env without hardcoded secrets."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Environment & Facility Identity
    cx_env: Literal["local", "dev", "staging", "production"] = Field(
        default="local", alias="CX_ENV"
    )
    facility_id: str = Field(default="clinic-tokyo-01", alias="CX_FACILITY_ID")
    facility_name: str = Field(
        default="Sakura Regional Diagnostic Center", alias="CX_FACILITY_NAME"
    )
    edge_node_id: str = Field(default="edge-local-01", alias="CX_EDGE_NODE_ID")

    # API Server
    api_host: str = Field(default="127.0.0.1", alias="CX_API_HOST")
    api_port: int = Field(default=8001, alias="CX_API_PORT")
    api_key: str = Field(default="cx-local-dev-token-change-in-prod", alias="CX_API_KEY")

    # Storage & Database URLs
    edge_db_url: str = Field(
        default=f"sqlite:///{BASE_DIR / 'data' / 'edge_continuity.db'}",
        alias="CX_EDGE_DB_URL",
    )
    primary_db_url: str = Field(
        default=f"sqlite:///{BASE_DIR / 'data' / 'cloud_primary.db'}",
        alias="CX_PRIMARY_DB_URL",
    )
    standby_db_url: str = Field(
        default=f"sqlite:///{BASE_DIR / 'data' / 'cloud_standby.db'}",
        alias="CX_STANDBY_DB_URL",
    )
    backup_dir: Path = Field(default=BASE_DIR / "backups", alias="CX_BACKUP_DIR")
    local_cloud_storage_dir: Path = Field(
        default=BASE_DIR / "data" / "simulated_s3", alias="CX_LOCAL_CLOUD_STORAGE_DIR"
    )
    local_queue_dir: Path = Field(
        default=BASE_DIR / "data" / "simulated_sqs", alias="CX_LOCAL_QUEUE_DIR"
    )

    # Synchronization & Continuity Policies
    sync_interval_seconds: float = Field(default=5.0, alias="CX_SYNC_INTERVAL_SECONDS")
    sync_batch_size: int = Field(default=25, alias="CX_SYNC_BATCH_SIZE")
    sync_max_retries: int = Field(default=5, alias="CX_SYNC_MAX_RETRIES")
    conflict_policy: Literal[
        "server_wins_unless_emergency_override",
        "latest_timestamp_wins",
        "manual_escalation",
    ] = Field(default="server_wins_unless_emergency_override", alias="CX_CONFLICT_POLICY")

    # Failure Detection & Recovery Targets
    heartbeat_interval_seconds: float = Field(default=3.0, alias="CX_HEARTBEAT_INTERVAL_SECONDS")
    failure_threshold: int = Field(default=3, alias="CX_FAILURE_THRESHOLD")
    recovery_threshold: int = Field(default=2, alias="CX_RECOVERY_THRESHOLD")
    latency_threshold_ms: float = Field(default=400.0, alias="CX_LATENCY_THRESHOLD_MS")
    backlog_threshold: int = Field(default=50, alias="CX_BACKLOG_THRESHOLD")
    target_rto_seconds: float = Field(default=30.0, alias="CX_TARGET_RTO_SECONDS")
    target_rpo_seconds: float = Field(default=5.0, alias="CX_TARGET_RPO_SECONDS")

    # Security & Encryption
    encryption_passphrase: str = Field(
        default="local-dev-ephemeral-key-material", alias="CX_ENCRYPTION_PASSPHRASE"
    )

    # Cloud Mode
    cloud_mode: Literal["local_emulated", "aws"] = Field(
        default="local_emulated", alias="CX_CLOUD_MODE"
    )
    aws_region: str = Field(default="ap-northeast-1", alias="AWS_REGION")
    s3_backup_bucket: str = Field(default="", alias="CX_S3_BACKUP_BUCKET")
    sqs_queue_url: str = Field(default="", alias="CX_SQS_QUEUE_URL")
    dynamodb_idempotency_table: str = Field(default="", alias="CX_DYNAMODB_IDEMPOTENCY_TABLE")
    kms_key_id: str = Field(default="", alias="CX_KMS_KEY_ID")

    def ensure_directories(self) -> None:
        """Create required local runtime directories."""
        (BASE_DIR / "data").mkdir(parents=True, exist_ok=True)
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        self.local_cloud_storage_dir.mkdir(parents=True, exist_ok=True)
        self.local_queue_dir.mkdir(parents=True, exist_ok=True)


def get_settings() -> Settings:
    """Return initialized settings with directories ensured."""
    settings = Settings()
    settings.ensure_directories()
    return settings
