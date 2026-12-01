"""Controllable fault injection state for reproducible failure simulations."""

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from threading import RLock
from typing import Dict, Optional


@dataclass
class FaultState:
    """Represents active infrastructure fault flags and performance degradations."""

    internet_outage: bool = False
    primary_db_down: bool = False
    cloud_storage_down: bool = False
    primary_api_down: bool = False
    message_queue_down: bool = False
    sync_interrupted: bool = False
    region_unavailable: bool = False
    injected_latency_ms: float = 0.0
    interrupt_sync_after_n: Optional[int] = None
    last_updated: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    active_scenario: Optional[str] = None

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


class FaultController:
    """Thread-safe controller for injecting and clearing infrastructure faults."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._state = FaultState()

    def get_state(self) -> FaultState:
        with self._lock:
            return FaultState(**asdict(self._state))

    def inject(
        self,
        *,
        internet_outage: Optional[bool] = None,
        primary_db_down: Optional[bool] = None,
        cloud_storage_down: Optional[bool] = None,
        primary_api_down: Optional[bool] = None,
        message_queue_down: Optional[bool] = None,
        sync_interrupted: Optional[bool] = None,
        region_unavailable: Optional[bool] = None,
        injected_latency_ms: Optional[float] = None,
        interrupt_sync_after_n: Optional[int] = None,
        active_scenario: Optional[str] = None,
    ) -> FaultState:
        with self._lock:
            if internet_outage is not None:
                self._state.internet_outage = internet_outage
            if primary_db_down is not None:
                self._state.primary_db_down = primary_db_down
            if cloud_storage_down is not None:
                self._state.cloud_storage_down = cloud_storage_down
            if primary_api_down is not None:
                self._state.primary_api_down = primary_api_down
            if message_queue_down is not None:
                self._state.message_queue_down = message_queue_down
            if sync_interrupted is not None:
                self._state.sync_interrupted = sync_interrupted
            if region_unavailable is not None:
                self._state.region_unavailable = region_unavailable
            if injected_latency_ms is not None:
                self._state.injected_latency_ms = max(0.0, injected_latency_ms)
            if interrupt_sync_after_n is not None:
                self._state.interrupt_sync_after_n = interrupt_sync_after_n
            if active_scenario is not None:
                self._state.active_scenario = active_scenario
            self._state.last_updated = datetime.now(timezone.utc).isoformat()
            return self.get_state()

    def clear_sync_breakpoint(self) -> None:
        with self._lock:
            self._state.interrupt_sync_after_n = None
            self._state.sync_interrupted = False
            self._state.last_updated = datetime.now(timezone.utc).isoformat()

    def reset_all(self) -> FaultState:
        with self._lock:
            self._state = FaultState()
            return self.get_state()

    def is_cloud_reachable(self) -> bool:
        with self._lock:
            return not (self._state.internet_outage or self._state.region_unavailable)

    def is_primary_db_available(self) -> bool:
        with self._lock:
            return (
                self.is_cloud_reachable()
                and not self._state.primary_db_down
            )

    def is_storage_available(self) -> bool:
        with self._lock:
            return (
                self.is_cloud_reachable()
                and not self._state.cloud_storage_down
            )

    def is_queue_available(self) -> bool:
        with self._lock:
            return (
                self.is_cloud_reachable()
                and not self._state.message_queue_down
            )

    def is_primary_api_available(self) -> bool:
        with self._lock:
            return (
                self.is_cloud_reachable()
                and not self._state.primary_api_down
            )
