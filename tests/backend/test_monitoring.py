import os
from datetime import timedelta

from backend.app.db import session_factory
from backend.app.models import Job, Monitor, now
from backend.app.services.ingestion import process_job
from backend.app.services.monitoring import inbox, tick
from tests.backend.helpers import sign_in, upload

API = "/api/v1"


def csv(shift=0):
    return ("n\n" + "".join(f"{i % 40 + shift}\n" for i in range(200))).encode()


def run_tick():
    with session_factory()() as db:
        return tick(db, process_job)


def test_schedule_history_and_alerts(client, dataset):
    base = f"{API}/datasets/{dataset['id']}"
    reference = upload(client, dataset["id"], csv()).json()["version_id"]
    client.put(f"{base}/rules", json=[{"name": "cap", "type": "range", "column": "n",
                                       "max": 45, "severity": "critical"}])
    monitor = client.put(f"{base}/monitor", json={"reference_version_id": reference}).json()
    url = f"{API}/monitors/{monitor['id']}"
    assert client.post(f"{url}/batches", files={"file": ("b.csv", csv(30))}).status_code == 202
    (inbox(monitor["id"]) / "bad.csv").write_bytes(b"n\n1,2\n")
    assert len(run_tick()) == 2
    history = client.get(url).json()["history"]
    assert sorted(h["status"] for h in history) == ["failed", "succeeded"]
    alerts = client.get(f"{API}/alerts").json()
    assert {a["kind"] for a in alerts} == {"job_failed", "quality", "drift"}
    drift = next(a for a in alerts if a["kind"] == "drift")
    assert drift["subject"] == "n" and drift["evidence"]["tests"][0]["threshold"]
    assert drift["comparison_id"] and drift["version_id"] and drift["created_at"]

    client.post(f"{url}/batches", files={"file": ("c.csv", csv())})
    assert run_tick() == []  # not due yet
    with session_factory()() as db:
        db.get(Monitor, monitor["id"]).next_run_at = now() - timedelta(seconds=1)
        db.commit()
    assert len(run_tick()) == 1 and len(client.get(f"{API}/alerts").json()) == len(alerts)

    client.patch(f"{API}/alerts/{drift['id']}")
    assert len(client.get(f"{API}/alerts?unacknowledged=true").json()) == len(alerts) - 1


def test_stuck_job_is_failed(client, dataset):
    with session_factory()() as db:
        job = Job(dataset_id=dataset["id"], status="running", params={},
                  started_at=now() - timedelta(hours=1))
        db.add(job)
        db.commit()
    run_tick()
    assert client.get(f"{API}/jobs/{job.id}").json()["error_code"] == "WORKER_LOST"


def test_another_user_sees_nothing(client, dataset, monkeypatch):
    version = upload(client, dataset["id"], csv()).json()
    monitor = client.put(f"{API}/datasets/{dataset['id']}/monitor",
                         json={"reference_version_id": version["version_id"]}).json()
    upload(client, dataset["id"], b"n\n1,2\n")  # creates an alert
    alert = client.get(f"{API}/alerts").json()[0]
    monkeypatch.setenv("ALLOW_REGISTRATION", "true")
    sign_in(client, "mallory")
    v, d = version["version_id"], dataset["id"]
    for path in (f"projects/{dataset['project_id']}", f"datasets/{d}", f"datasets/{d}/versions",
                 f"datasets/{d}/lineage", f"datasets/{d}/experiments", f"datasets/{d}/rules",
                 f"versions/{v}", f"versions/{v}/download", f"versions/{v}/profile",
                 f"versions/{v}/manifest", f"jobs/{version['id']}", f"monitors/{monitor['id']}"):
        assert client.get(f"{API}/{path}").status_code == 404, path
    assert client.get(f"{API}/projects").json() == [] == client.get(f"{API}/alerts").json()
    assert client.patch(f"{API}/alerts/{alert['id']}").status_code == 404
    assert upload(client, d, csv()).status_code == 404


def test_authentication(client, monkeypatch):
    body = {"username": "alice", "password": "wrong-password"}
    assert client.post(f"{API}/auth/register", json={**body, "username": "bob"}).status_code == 403
    assert client.post(f"{API}/auth/logout").status_code == 204
    assert client.get(f"{API}/projects").status_code == 401
    codes = [client.post(f"{API}/auth/login", json=body).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]


def test_every_api_route_requires_sign_in(client):
    del client.headers["Authorization"]
    open_paths = {f"{API}/auth/register", f"{API}/auth/login"}
    for path, methods in client.get("/openapi.json").json()["paths"].items():
        if path.startswith(API) and path not in open_paths:
            for method in methods:
                response = client.request(method, path.replace("{", "").replace("}", ""))
                assert response.status_code == 401, (method, path, response.status_code)
