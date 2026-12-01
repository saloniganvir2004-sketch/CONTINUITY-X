"""SQLAlchemy ORM models and Pydantic schemas for CONTINUITY-X."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import CloudBase, EdgeBase


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class EntityType(str, Enum):
    PATIENT_INTAKE = "patient_intake"
    DIAGNOSTIC_ORDER = "diagnostic_order"
    LAB_RESULT = "lab_result"
    PRESCRIPTION_DISPATCH = "prescription_dispatch"
    CRITICAL_ALERT = "critical_alert"


class PriorityLevel(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    NORMAL = "normal"
    LOW = "low"


class TransactionStatus(str, Enum):
    ACCEPTED_LOCAL = "ACCEPTED_LOCAL"
    QUEUED_FOR_SYNC = "QUEUED_FOR_SYNC"
    SYNCING = "SYNCING"
    SYNCED_CLOUD = "SYNCED_CLOUD"
    CONFLICT_DETECTED = "CONFLICT_DETECTED"
    CONFLICT_RESOLVED = "CONFLICT_RESOLVED"
    FAILED_ISOLATED = "FAILED_ISOLATED"
    DLQ = "DLQ"


class SyncQueueStatus(str, Enum):
    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    RETRY_WAIT = "RETRY_WAIT"
    FAILED_ISOLATED = "FAILED_ISOLATED"
    DLQ = "DLQ"


# =============================================================================
# EDGE DATABASE ORM MODELS (Always-available local SQLite store)
# =============================================================================


class EdgeTransaction(EdgeBase):
    __tablename__ = "edge_transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    transaction_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    facility_id: Mapped[str] = mapped_column(String(64), index=True)
    source_node: Mapped[str] = mapped_column(String(64))
    entity_type: Mapped[str] = mapped_column(String(48), index=True)
    entity_id: Mapped[str] = mapped_column(String(64), index=True)
    sequence_number: Mapped[int] = mapped_column(Integer, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    priority: Mapped[str] = mapped_column(String(16), default="normal")
    emergency_override: Mapped[bool] = mapped_column(Boolean, default=False)
    payload_json: Mapped[str] = mapped_column(Text)
    payload_checksum: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), index=True)
    accepted_offline: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class EdgeSyncQueueItem(EdgeBase):
    __tablename__ = "edge_sync_queue"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    transaction_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), index=True)
    sequence_number: Mapped[int] = mapped_column(Integer, index=True)
    queue_status: Mapped[str] = mapped_column(String(32), default="PENDING", index=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    next_retry_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class EdgeEventLog(EdgeBase):
    __tablename__ = "edge_event_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(64), unique=True)
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    severity: Mapped[str] = mapped_column(String(16), default="INFO")
    actor: Mapped[str] = mapped_column(String(64), default="edge-engine")
    message: Mapped[str] = mapped_column(Text)
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


# =============================================================================
# CLOUD PRIMARY / STANDBY DATABASE ORM MODELS
# =============================================================================


class CloudRecord(CloudBase):
    __tablename__ = "cloud_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entity_type: Mapped[str] = mapped_column(String(48), index=True)
    entity_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    facility_id: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    last_transaction_id: Mapped[str] = mapped_column(String(64))
    last_sequence_number: Mapped[int] = mapped_column(Integer, default=0)
    payload_json: Mapped[str] = mapped_column(Text)
    payload_checksum: Mapped[str] = mapped_column(String(64))
    emergency_override: Mapped[bool] = mapped_column(Boolean, default=False)
    record_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class IdempotencyLedger(CloudBase):
    __tablename__ = "idempotency_ledger"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    transaction_id: Mapped[str] = mapped_column(String(64), index=True)
    payload_checksum: Mapped[str] = mapped_column(String(64))
    outcome: Mapped[str] = mapped_column(String(32))
    duplicate_hits: Mapped[int] = mapped_column(Integer, default=0)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class SyncCheckpoint(CloudBase):
    __tablename__ = "sync_checkpoints"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    checkpoint_id: Mapped[str] = mapped_column(String(64), unique=True)
    facility_id: Mapped[str] = mapped_column(String(64), index=True)
    last_synced_seq: Mapped[int] = mapped_column(Integer, default=0)
    batch_size: Mapped[int] = mapped_column(Integer, default=0)
    synced_count: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_count: Mapped[int] = mapped_column(Integer, default=0)
    conflict_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class ConflictRecord(CloudBase):
    __tablename__ = "conflict_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conflict_id: Mapped[str] = mapped_column(String(64), unique=True)
    transaction_id: Mapped[str] = mapped_column(String(64), index=True)
    entity_type: Mapped[str] = mapped_column(String(48))
    entity_id: Mapped[str] = mapped_column(String(64), index=True)
    policy_applied: Mapped[str] = mapped_column(String(64))
    resolution: Mapped[str] = mapped_column(String(64))
    incoming_version: Mapped[int] = mapped_column(Integer)
    existing_version: Mapped[int] = mapped_column(Integer)
    incoming_payload_json: Mapped[str] = mapped_column(Text)
    existing_payload_json: Mapped[str] = mapped_column(Text)
    resolved: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class HealthSnapshot(CloudBase):
    __tablename__ = "health_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    overall_status: Mapped[str] = mapped_column(String(32), index=True)
    components_json: Mapped[str] = mapped_column(Text)
    api_latency_ms: Mapped[float] = mapped_column(Float, default=0.0)
    queue_depth: Mapped[int] = mapped_column(Integer, default=0)
    sync_lag_seconds: Mapped[float] = mapped_column(Float, default=0.0)
    transient_failures: Mapped[int] = mapped_column(Integer, default=0)
    persistent_failures: Mapped[int] = mapped_column(Integer, default=0)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class FailoverEvent(CloudBase):
    __tablename__ = "failover_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(64), unique=True)
    action: Mapped[str] = mapped_column(String(48))
    from_state: Mapped[str] = mapped_column(String(48))
    to_state: Mapped[str] = mapped_column(String(48))
    trigger_reason: Mapped[str] = mapped_column(Text)
    secondary_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    human_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    approved_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32))
    duration_ms: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class BackupManifest(CloudBase):
    __tablename__ = "backup_manifests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    backup_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    source_store: Mapped[str] = mapped_column(String(32))
    file_path: Mapped[str] = mapped_column(Text)
    storage_location: Mapped[str] = mapped_column(String(64))
    encrypted: Mapped[bool] = mapped_column(Boolean, default=True)
    checksum_sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    record_count: Mapped[int] = mapped_column(Integer, default=0)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    last_tx_timestamp: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class RecoveryAudit(CloudBase):
    __tablename__ = "recovery_audits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    recovery_id: Mapped[str] = mapped_column(String(64), unique=True)
    backup_id: Mapped[str] = mapped_column(String(64), index=True)
    recovery_type: Mapped[str] = mapped_column(String(48))
    target_rto_seconds: Mapped[float] = mapped_column(Float)
    measured_rto_seconds: Mapped[float] = mapped_column(Float)
    target_rpo_seconds: Mapped[float] = mapped_column(Float)
    measured_rpo_seconds: Mapped[float] = mapped_column(Float)
    rto_met: Mapped[bool] = mapped_column(Boolean)
    rpo_met: Mapped[bool] = mapped_column(Boolean)
    consistency_verified: Mapped[bool] = mapped_column(Boolean)
    records_restored: Mapped[int] = mapped_column(Integer, default=0)
    outcome: Mapped[str] = mapped_column(String(32))
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class SimulationRunRecord(CloudBase):
    __tablename__ = "simulation_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    scenario_id: Mapped[str] = mapped_column(String(32), index=True)
    scenario_name: Mapped[str] = mapped_column(String(128))
    failure_injected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    detected_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    recovery_initiated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    recovery_completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    mttd_seconds: Mapped[float] = mapped_column(Float, default=0.0)
    rto_seconds: Mapped[float] = mapped_column(Float, default=0.0)
    rpo_seconds: Mapped[float] = mapped_column(Float, default=0.0)
    transactions_affected: Mapped[int] = mapped_column(Integer, default=0)
    transactions_recovered: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_transactions: Mapped[int] = mapped_column(Integer, default=0)
    lost_transactions: Mapped[int] = mapped_column(Integer, default=0)
    consistency_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    outcome: Mapped[str] = mapped_column(String(32))
    details_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


# =============================================================================
# PYDANTIC API SCHEMAS
# =============================================================================


class TransactionCreateRequest(BaseModel):
    entity_type: EntityType
    entity_id: str = Field(..., min_length=2, max_length=64)
    payload: Dict[str, Any]
    idempotency_key: Optional[str] = Field(default=None, max_length=128)
    version: int = Field(default=1, ge=1)
    priority: PriorityLevel = PriorityLevel.NORMAL
    emergency_override: bool = False


class TransactionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    transaction_id: str
    idempotency_key: str
    facility_id: str
    source_node: str
    entity_type: str
    entity_id: str
    sequence_number: int
    version: int
    priority: str
    emergency_override: bool
    payload_checksum: str
    status: str
    accepted_offline: bool
    created_at: datetime
    synced_at: Optional[datetime] = None


class FaultInjectionRequest(BaseModel):
    internet_outage: Optional[bool] = None
    primary_db_down: Optional[bool] = None
    cloud_storage_down: Optional[bool] = None
    primary_api_down: Optional[bool] = None
    message_queue_down: Optional[bool] = None
    sync_interrupted: Optional[bool] = None
    region_unavailable: Optional[bool] = None
    injected_latency_ms: Optional[float] = Field(default=None, ge=0.0, le=10000.0)
    interrupt_sync_after_n: Optional[int] = Field(default=None, ge=1)
    active_scenario: Optional[str] = None


class FailoverRequest(BaseModel):
    target_mode: str = Field(..., description="DEGRADED_EDGE_AUTONOMOUS | FAILOVER_STANDBY_ACTIVE | PRIMARY_ACTIVE")
    reason: str = Field(..., min_length=3, max_length=500)
    human_approved: bool = False
    approved_by: Optional[str] = None


class BackupCreateRequest(BaseModel):
    source_store: str = Field(default="edge_and_primary")
    encrypt: bool = True


class RestoreRequest(BaseModel):
    backup_id: str
    verify_only: bool = False


class SyncResult(BaseModel):
    batch_id: str
    attempted: int
    synced: int
    deduplicated: int
    conflicts_detected: int
    conflicts_resolved: int
    failed_isolated: int
    dlq_moved: int
    interrupted: bool = False
    message: str
    throughput_tx_per_sec: float = 0.0
    details: List[Dict[str, Any]] = Field(default_factory=list)
