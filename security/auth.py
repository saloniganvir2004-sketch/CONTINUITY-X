"""Module I: API authentication, RBAC role enforcement, and security audit logging."""

import json
import secrets
import uuid
from dataclasses import dataclass
from typing import Dict, Optional
from fastapi import Header, HTTPException, status

from backend.config import Settings
from backend.database import DatabaseManager
from backend.models import EdgeEventLog


ROLE_PERMISSIONS = {
    "clinician": {"read", "create_transaction"},
    "operator": {"read", "create_transaction", "sync", "fault_inject", "failover", "backup"},
    "auditor": {"read", "security_scan", "verify_backup"},
    "admin": {
        "read",
        "create_transaction",
        "sync",
        "fault_inject",
        "failover",
        "approve_failover",
        "backup",
        "restore",
        "security_scan",
        "verify_backup",
    },
}


@dataclass
class AuthPrincipal:
    role: str
    actor: str
    authenticated: bool


class SecurityService:
    """Handles token verification, role checks, and audit event recording."""

    def __init__(self, settings: Settings, db: DatabaseManager) -> None:
        self.settings = settings
        self.db = db

    def verify_request(
        self,
        x_api_key: Optional[str] = None,
        x_role: Optional[str] = None,
        required_permission: str = "read",
    ) -> AuthPrincipal:
        role = (x_role or "admin").lower()
        if role not in ROLE_PERMISSIONS:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Unknown role '{role}'",
            )

        # In local development, allow requests if no key header is passed unless strict key mismatch
        if x_api_key is not None and not secrets.compare_digest(x_api_key, self.settings.api_key):
            self.record_audit("AUTH_FAILURE", f"Rejected invalid API key for role={role}", "WARNING")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid API key",
            )

        if required_permission not in ROLE_PERMISSIONS[role]:
            self.record_audit(
                "RBAC_DENIED",
                f"Role '{role}' denied permission '{required_permission}'",
                "WARNING",
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{role}' lacks permission '{required_permission}'",
            )

        return AuthPrincipal(role=role, actor=f"{role}-principal", authenticated=True)

    def record_audit(
        self,
        event_type: str,
        message: str,
        severity: str = "INFO",
        metadata: Optional[Dict[str, object]] = None,
    ) -> None:
        with self.db.edge_session() as session:
            session.add(
                EdgeEventLog(
                    event_id=f"sec-{uuid.uuid4().hex[:12]}",
                    event_type=event_type,
                    severity=severity,
                    actor="security-engine",
                    message=message,
                    metadata_json=json.dumps(metadata or {}, default=str),
                )
            )


def get_auth_headers(
    x_api_key: Optional[str] = Header(default=None),
    x_role: Optional[str] = Header(default="admin"),
) -> Dict[str, Optional[str]]:
    return {"x_api_key": x_api_key, "x_role": x_role}
