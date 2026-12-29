from tests.backend.helpers import upload


def csv(rows):
    return ("score,group\n" + "".join(f"{s},{g}\n" for s, g in rows)).encode()


BASE = csv((i % 50, "ab"[i % 2]) for i in range(300))
SHIFTED = csv((i % 50 + 30, "az"[i % 2]) for i in range(300))


def test_compare_report_and_export(client, dataset):
    first = upload(client, dataset["id"], BASE).json()["version_id"]
    second = upload(client, dataset["id"], SHIFTED).json()["version_id"]
    job = client.post(f"/api/v1/versions/{second}/compare", json={"reference_version_id": first}).json()
    assert job["status"] == "succeeded", job
    record = client.get(f"/api/v1/comparisons/{job['id']}").json()
    report = record["report"]
    assert [f["kind"] for f in report["findings"]] == ["distribution_drift", "new_or_missing_categories"]
    assert (record["baseline_id"], record["current_id"]) == (first, second)
    assert len(client.get(f"/api/v1/versions/{second}/comparisons").json()) == 1
    export = client.get(f"/api/v1/comparisons/{job['id']}/export")
    assert "attachment" in export.headers["content-disposition"]
    assert "Kolmogorov-Smirnov" in export.text and "new categories: z" in export.text

    lenient = client.post(f"/api/v1/versions/{second}/compare", json={
        "reference_version_id": first, "thresholds": {"min_sample": 1000}}).json()
    findings = client.get(f"/api/v1/comparisons/{lenient['id']}").json()["report"]["findings"]
    assert "distribution_drift" not in [f["kind"] for f in findings]


def test_invalid_comparisons(client, dataset):
    mine = upload(client, dataset["id"], BASE).json()["version_id"]
    other = client.post(f"/api/v1/projects/{dataset['project_id']}/datasets", json={"name": "E"}).json()
    theirs = upload(client, other["id"], BASE).json()["version_id"]
    url = f"/api/v1/versions/{mine}/compare"
    assert client.post(url, json={"reference_version_id": theirs}).json()["error"]["code"] == "INVALID_COMPARISON"
    assert client.post(url, json={"reference_version_id": "nope"}).status_code == 404
    assert client.post(url, json={"reference_version_id": mine, "thresholds": {"psi": -1}}).status_code == 422
    assert client.get("/api/v1/comparisons/nope").status_code == 404
