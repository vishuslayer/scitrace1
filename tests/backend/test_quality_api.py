import hashlib

from backend.app.config import get_settings
from backend.app.services.manifest import canonical_hash
from tests.backend.helpers import upload, version_of

CSV = b"label,score\nham,1\nham,1\nspam,\n"
STEPS = [{"op": "drop_duplicates"}, {"op": "fill_missing", "column": "score", "strategy": "mean"}]
RULES = [{"name": "score present", "type": "max_missing", "column": "score", "severity": "critical"}]


def post(client, path, body=None):
    return client.post(f"/api/v1{path}", json=body)


def get(client, path):
    return client.get(f"/api/v1{path}").json()


def test_profile_and_manifest(client, dataset):
    version = version_of(client, upload(client, dataset["id"], CSV).json())
    profile = get(client, f"/versions/{version['id']}/profile")
    assert (profile["row_count"], profile["duplicate_row_count"]) == (3, 1)
    record = get(client, f"/versions/{version['id']}/manifest")
    manifest = record["manifest"]
    assert canonical_hash(manifest) == record["manifest_sha256"]
    assert manifest["source"]["sha256"] == hashlib.sha256(CSV).hexdigest()
    assert manifest["parent_version_id"] is None and manifest["runtime"]["pandas"]


def test_gate_keeps_failed_evidence_and_blocks_approval(client, dataset):
    base = f"/datasets/{dataset['id']}"
    version_id = upload(client, dataset["id"], CSV).json()["version_id"]
    approve = f"/versions/{version_id}/approve"
    assert post(client, approve).json()["error"]["code"] == "QUALITY_CHECK_REQUIRED"
    assert client.put(f"/api/v1{base}/rules", json=RULES).status_code == 200
    assert post(client, approve).status_code == 409  # rules changed since the last run
    assert post(client, f"/versions/{version_id}/quality").json()["status"] == "succeeded"
    assert post(client, approve).json()["error"]["code"] == "QUALITY_GATE_FAILED"
    report = get(client, f"/versions/{version_id}/quality")
    assert [r["status"] for r in report["runs"]] == ["failed", "not_checked"]
    assert report["approved"] is False

    client.put(f"/api/v1{base}/rules", json=[{**RULES[0], "severity": "warning"}])
    post(client, f"/versions/{version_id}/quality")
    assert post(client, approve).status_code == 200
    assert get(client, f"/versions/{version_id}/quality")["approved"] is True


def test_preprocessing_creates_reproducible_derived_version(client, dataset):
    source = version_of(client, upload(client, dataset["id"], CSV).json())
    job = post(client, f"/versions/{source['id']}/preprocess", STEPS).json()
    assert job["status"] == "succeeded", job
    derived = version_of(client, job)
    assert derived["parent_version_id"] == source["id"]
    assert (derived["number"], derived["row_count"]) == (2, 2)
    assert derived["source_sha256"] == source["source_sha256"]
    content = client.get(f"/api/v1/versions/{derived['id']}/download").content
    assert content == b"label,score\nham,1\nspam,1.0\n"
    assert hashlib.sha256(content).hexdigest() == derived["processed_sha256"]
    assert client.get(f"/api/v1/versions/{source['id']}/download").content == CSV
    history = get(client, f"/versions/{derived['id']}/manifest")["manifest"]["processing"]["history"]
    assert [h["name"] for h in history] == ["drop_duplicates", "fill_missing"]
    assert post(client, f"/versions/{source['id']}/preprocess", STEPS).json()["version_id"] == derived["id"]

    # Same input and steps in another dataset give byte-identical output.
    other = post(client, f"/projects/{dataset['project_id']}/datasets", {"name": "E"}).json()
    twin = upload(client, other["id"], CSV).json()["version_id"]
    repeat = version_of(client, post(client, f"/versions/{twin}/preprocess", STEPS).json())
    assert repeat["processed_sha256"] == derived["processed_sha256"]

    # A later upload descends from the previous upload, not from the derived version.
    newer = version_of(client, upload(client, dataset["id"], CSV + b"ham,2\n").json())
    assert newer["parent_version_id"] == source["id"]
    assert list((get_settings().artifact_root / "staging").iterdir()) == []


def test_failed_preprocessing_publishes_nothing(client, dataset):
    version_id = upload(client, dataset["id"], CSV).json()["version_id"]
    job = post(client, f"/versions/{version_id}/preprocess",
               [{"op": "scale", "column": "label", "method": "minmax"}]).json()
    assert (job["status"], job["error_code"]) == ("failed", "PREPROCESSING_FAILED")
    assert len(get(client, f"/datasets/{dataset['id']}/versions")) == 1
    bad = post(client, f"/versions/{version_id}/preprocess", [{"op": "exec", "code": "1"}])
    assert bad.status_code == 422
