import hashlib
from pathlib import Path

import pytest

from backend.app.config import get_settings
from backend.app.db import session_factory
from backend.app.models import DatasetVersion
from tests.backend.helpers import upload, version_of

CSV = b"label,text\nham,hello\nspam,win now\n"


def test_project_crud_and_archive(client, dataset):
    url = f"/api/v1/projects/{dataset['project_id']}"
    assert client.patch(url, json={"name": "Renamed"}).json()["name"] == "Renamed"
    assert client.get(url).json()["name"] == "Renamed"
    assert len(client.get("/api/v1/projects").json()) == 1
    assert len(client.get(f"{url}/datasets").json()) == 1
    assert client.delete(url).status_code == 204
    assert client.get("/api/v1/projects").json() == []
    assert client.get(url).status_code == 404
    assert client.get(f"/api/v1/datasets/{dataset['id']}").status_code == 404


def test_upload_publishes_version(client, dataset):
    response = upload(client, dataset["id"], CSV, name="../../etc/My data.csv")
    assert response.status_code == 202
    job = response.json()
    assert (job["status"], job["progress"], job["attempts"]) == ("succeeded", 100, 1)
    version = version_of(client, job)
    assert version["source_sha256"] == hashlib.sha256(CSV).hexdigest()
    assert (version["number"], version["row_count"], version["column_count"]) == (1, 2, 2)
    assert version["source_filename"] == "My data.csv"
    assert [c["name"] for c in version["schema"]] == ["label", "text"]
    assert client.get(f"/api/v1/versions/{version['id']}/download").content == CSV
    root = get_settings().artifact_root
    assert not (root / version["raw_artifact"]).stat().st_mode & 0o222
    assert list((root / "staging").iterdir()) == []


def test_parents_and_idempotency(client, dataset):
    first = upload(client, dataset["id"], CSV).json()
    second = upload(client, dataset["id"], CSV + b"ham,bye\n").json()
    assert version_of(client, second)["parent_version_id"] == first["version_id"]
    again = upload(client, dataset["id"], CSV).json()
    assert again["version_id"] == first["version_id"]
    assert len(client.get(f"/api/v1/datasets/{dataset['id']}/versions").json()) == 2
    branch = upload(client, dataset["id"], CSV + b"ham,x\n", parent_version_id=first["version_id"]).json()
    assert version_of(client, branch)["parent_version_id"] == first["version_id"]


def test_parent_from_another_dataset_is_refused(client, dataset):
    other = client.post(f"/api/v1/projects/{dataset['project_id']}/datasets", json={"name": "E"}).json()
    parent = upload(client, other["id"], CSV).json()["version_id"]
    response = upload(client, dataset["id"], CSV, parent_version_id=parent)
    assert response.json()["error"]["code"] == "INVALID_PARENT"


def test_published_version_cannot_change(client, dataset):
    version_id = upload(client, dataset["id"], CSV).json()["version_id"]
    for change in (lambda db, v: setattr(v, "row_count", 99), lambda db, v: db.delete(v)):
        with session_factory()() as db:
            change(db, db.get(DatasetVersion, version_id))
            with pytest.raises(RuntimeError, match="immutable"):
                db.commit()


def test_tampered_artifact_is_not_served(client, dataset):
    version = version_of(client, upload(client, dataset["id"], CSV).json())
    path: Path = get_settings().artifact_root / version["raw_artifact"]
    path.chmod(0o644)
    path.write_bytes(b"changed")
    response = client.get(f"/api/v1/versions/{version['id']}/download")
    assert response.json()["error"]["code"] == "ARTIFACT_CORRUPT"


def test_invalid_csv_fails_job_without_version(client, dataset):
    job = upload(client, dataset["id"], b"a,b\n1\n").json()
    assert (job["status"], job["error_code"], job["version_id"]) == ("failed", "MALFORMED_ROW", None)
    assert client.get(f"/api/v1/jobs/{job['id']}").json()["status"] == "failed"
    assert client.get(f"/api/v1/datasets/{dataset['id']}/versions").json() == []
    assert list((get_settings().artifact_root / "staging").iterdir()) == []


def test_request_errors(client, dataset, monkeypatch):
    assert upload(client, dataset["id"], CSV, name="x.txt").status_code == 415
    assert upload(client, "missing", CSV).status_code == 404
    assert client.post("/api/v1/projects", json={"name": "  "}).status_code == 422
    assert client.get("/api/v1/projects?limit=0").status_code == 422
    assert client.get("/api/v1/jobs/missing").json()["error"]["request_id"]
    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    for size in (1024 * 1024 + 10, 2 * 1024 * 1024):  # streamed check, then header check
        response = upload(client, dataset["id"], b"a\n" + b"1" * size)
        assert (response.status_code, response.json()["error"]["code"]) == (413, "FILE_TOO_LARGE")
