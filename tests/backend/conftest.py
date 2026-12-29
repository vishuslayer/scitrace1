import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from backend.app import queue
from backend.app.main import app
from backend.app.services.ingestion import process_job
from tests.backend.helpers import sign_in

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def alembic_config(tmp_path, monkeypatch):
    url = os.getenv("TEST_DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    command.upgrade(config, "head")
    yield config
    command.downgrade(config, "base")


@pytest.fixture
def client(alembic_config, monkeypatch):
    """API with jobs executed inline. The real queue is covered in test_queue.py."""
    monkeypatch.setattr(queue, "enqueue", process_job)
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield sign_in(test_client)


@pytest.fixture
def dataset(client):
    project = client.post("/api/v1/projects", json={"name": "P"}).json()
    return client.post(f"/api/v1/projects/{project['id']}/datasets", json={"name": "D"}).json()
