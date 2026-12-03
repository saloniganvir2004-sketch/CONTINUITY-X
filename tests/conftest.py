"""Shared pytest fixtures for CONTINUITY-X isolated local tests."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.api import create_app
from backend.config import Settings
from backend.container import ContinuityContainer


@pytest.fixture()
def container(tmp_path: Path):
    settings = Settings(
        CX_ENV="local",
        CX_API_KEY="test-secret-key",
        CX_EDGE_DB_URL=f"sqlite:///{tmp_path / 'edge.db'}",
        CX_PRIMARY_DB_URL=f"sqlite:///{tmp_path / 'primary.db'}",
        CX_STANDBY_DB_URL=f"sqlite:///{tmp_path / 'standby.db'}",
        CX_BACKUP_DIR=tmp_path / "backups",
        CX_LOCAL_CLOUD_STORAGE_DIR=tmp_path / "sim_s3",
        CX_LOCAL_QUEUE_DIR=tmp_path / "sim_sqs",
        CX_FAILURE_THRESHOLD=3,
        CX_TARGET_RTO_SECONDS=30.0,
        CX_TARGET_RPO_SECONDS=5.0,
    )
    c = ContinuityContainer(settings=settings)
    yield c
    c.close()


@pytest.fixture()
def api_client(container: ContinuityContainer):
    app = create_app(container=container, enable_background_loops=False)
    with TestClient(app) as client:
        yield client
