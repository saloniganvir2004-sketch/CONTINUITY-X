"""Service container wiring all CONTINUITY-X engines together."""

from pathlib import Path
from typing import Optional

from backend.config import BASE_DIR, Settings, get_settings
from backend.database import DatabaseManager
from backend.fault_state import FaultController
from cloud.aws_adapter import CloudAdapter
from edge.engine import EdgeContinuityEngine
from monitoring.detector import FailureDetectionEngine
from monitoring.observability import ObservabilityService
from recovery.disaster_recovery import DisasterRecoveryEngine
from recovery.failover import FailoverOrchestrationEngine
from recovery.intelligent_engine import IntelligentRecoveryEngine
from security.auth import SecurityService
from security.scanner import TerraformSecurityScanner
from synchronization.engine import CloudSynchronizationEngine
from synchronization.integrity import TransactionIntegrityEngine


class ContinuityContainer:
    """Dependency injection container for CONTINUITY-X."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self.settings.ensure_directories()
        self.db = DatabaseManager(
            edge_url=self.settings.edge_db_url,
            primary_url=self.settings.primary_db_url,
            standby_url=self.settings.standby_db_url,
        )
        self.db.create_all()

        self.fault_controller = FaultController()
        self.cloud_adapter = CloudAdapter(self.settings, self.fault_controller)
        self.security = SecurityService(self.settings, self.db)
        self.tf_scanner = TerraformSecurityScanner(Path(BASE_DIR / "terraform"))
        self.edge = EdgeContinuityEngine(self.settings, self.db, self.fault_controller)
        self.integrity = TransactionIntegrityEngine(self.db)
        self.sync = CloudSynchronizationEngine(
            self.settings,
            self.db,
            self.fault_controller,
            self.cloud_adapter,
            self.integrity,
        )
        self.detector = FailureDetectionEngine(self.settings, self.db, self.fault_controller)
        self.observability = ObservabilityService(self.settings, self.db, self.cloud_adapter)
        self.intelligent = IntelligentRecoveryEngine(self.settings, self.db)
        self.failover = FailoverOrchestrationEngine(self.settings, self.db, self.fault_controller)
        self.dr = DisasterRecoveryEngine(
            self.settings, self.db, self.fault_controller, self.cloud_adapter
        )

    def close(self) -> None:
        self.db.dispose()
