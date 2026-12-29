"""Real Redis and RQ. Skipped when no Redis server is reachable."""

import pytest
from fastapi.testclient import TestClient
from redis import Redis
from rq import Queue, SimpleWorker

from backend.app import queue
from backend.app.main import app
from backend.app.services import ingestion
from tests.backend.helpers import sign_in, upload

URL = "redis://localhost:6379/15"


@pytest.fixture
def real(alembic_config, monkeypatch):
    connection = Redis.from_url(URL, socket_connect_timeout=1)
    try:
        connection.flushdb()
    except Exception:
        pytest.skip("Redis is not running")
    monkeypatch.setenv("REDIS_URL", URL)
    with TestClient(app) as client:
        sign_in(client)
        project = client.post("/api/v1/projects", json={"name": "P"}).json()
        dataset = client.post(f"/api/v1/projects/{project['id']}/datasets", json={"name": "D"}).json()
        yield client, dataset["id"], connection
    connection.flushdb()


class Worker(SimpleWorker):
    """Skips the command-channel thread, whose shutdown blocks for about a minute."""

    def subscribe(self):
        pass

    def unsubscribe(self):
        pass


def work(connection):
    Worker([queue.QUEUE_NAME], connection=connection).work(burst=True)


def test_queued_then_succeeded(real):
    client, dataset_id, connection = real
    job = upload(client, dataset_id, b"a\n1\n").json()
    assert job["status"] == "queued"
    work(connection)
    assert client.get(f"/api/v1/jobs/{job['id']}").json()["status"] == "succeeded"
    assert client.get("/health/ready").status_code == 200


def test_transient_errors_retry_then_fail(real, monkeypatch):
    client, dataset_id, connection = real
    seen = []

    def broken(db, job, storage):
        job.status = "running"
        seen.append(job.attempts)
        raise OSError("disk")

    monkeypatch.setattr(ingestion, "HANDLERS", {"upload": broken})
    job = upload(client, dataset_id, b"a\n1\n").json()
    work(connection)
    assert client.get(f"/api/v1/jobs/{job['id']}").json()["status"] == "queued"
    rq_queue = Queue(queue.QUEUE_NAME, connection=connection)
    for _ in range(2):  # stand in for the scheduler instead of waiting for the backoff
        assert job["id"] in rq_queue.scheduled_job_registry.get_job_ids()
        rq_queue.scheduled_job_registry.remove(job["id"])
        rq_queue.enqueue_job(rq_queue.fetch_job(job["id"]))
        work(connection)
    final = client.get(f"/api/v1/jobs/{job['id']}").json()
    assert (final["status"], final["attempts"], final["error_code"]) == ("failed", 3, "PROCESSING_ERROR")
    assert seen == [1, 2, 3]


def test_queue_outage_is_reported(real, monkeypatch):
    client, dataset_id, _ = real
    monkeypatch.setenv("REDIS_URL", "redis://localhost:1/0")
    response = upload(client, dataset_id, b"a\n1\n")
    assert response.status_code == 503
    job_id = response.json()["error"]["details"]["job_id"]
    assert client.get(f"/api/v1/jobs/{job_id}").json()["status"] == "failed"
    assert client.get("/health/ready").status_code == 503
