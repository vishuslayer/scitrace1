import io

import joblib
import numpy as np
import pytest

from tests.backend.helpers import upload

API = "/api/v1"
rng = np.random.default_rng(0)
ROWS = [(x, "ab"[i % 2], int(x + rng.normal(0, .5) > 0), round(3 * x + rng.normal(0, .5), 4))
        for i, x in enumerate(rng.normal(0, 1, 200).round(4))]
CSV = ("x,g,y,z,copy\n" + "".join(f"{x},{g},{y},{z},{'no' if y == 0 else 'yes'}\n"
                                   for x, g, y, z in ROWS)).encode()
CONFIG = {"task": "classification", "target": "y", "features": ["x", "g"],
          "model": "logistic_regression"}


@pytest.fixture
def version(client, dataset):
    return upload(client, dataset["id"], CSV).json()["version_id"]


def run(client, version, **changes):
    job = client.post(f"{API}/versions/{version}/experiments", json={**CONFIG, **changes}).json()
    return job, client.get(f"{API}/experiments/{job['id']}").json()


def test_train_reproduce_compare_and_trace(client, dataset, version):
    job, first = run(client, version)
    assert job["status"] == "succeeded", job
    result = first["result"]
    scores = result["metrics"]
    assert scores["accuracy"] > 0.75 > scores["majority_baseline_accuracy"]
    matrix = np.array(scores["confusion_matrix"])
    assert matrix.sum() == result["test_rows"] == 50
    assert scores["accuracy"] == pytest.approx(np.trace(matrix) / 50)
    model = joblib.load(io.BytesIO(client.get(f"{API}/experiments/{first['id']}/model").content))
    assert hasattr(model, "predict")

    again = client.post(f"{API}/experiments/{first['id']}/reproduce").json()
    assert client.get(f"{API}/experiments/{again['id']}").json()["result"]["reproduction_matches"]
    _, other = run(client, version, seed=7, model="decision_tree", params={"max_depth": 3})
    report = client.get(f"{API}/experiments/compare", params={"ids": [first["id"], other["id"]]}).json()
    assert report["warnings"] == ["Different test rows: scores are not directly comparable."]
    assert len(client.get(f"{API}/datasets/{dataset['id']}/experiments").json()) == 3
    graph = client.get(f"{API}/datasets/{dataset['id']}/lineage").json()
    assert sum(e["label"] == "trained" and e["source"] == version for e in graph["edges"]) == 3


def test_regression(client, version):
    _, record = run(client, version, task="regression", target="z", features=["x"], model="ridge")
    scores = record["result"]["metrics"]
    assert scores["r2"] > 0.95 and scores["mae"] < scores["mean_baseline_mae"]
    assert "accuracy" not in scores


@pytest.mark.parametrize("changes, code", [
    ({"target": "nope"}, "INVALID_EXPERIMENT"),
    ({"features": ["x", "y"]}, "INVALID_EXPERIMENT"),
    ({"features": ["x", "copy"]}, "SUSPECTED_LEAKAGE"),
    ({"model": "ridge"}, "INVALID_EXPERIMENT"),
    ({"params": {"n_jobs": 4}}, "INVALID_EXPERIMENT"),
    ({"task": "regression", "target": "g", "model": "ridge"}, "INVALID_EXPERIMENT"),
])
def test_rejections(client, version, changes, code):
    job, _ = run(client, version, **changes)
    assert (job["status"], job["error_code"]) == ("failed", code)


def test_missing_targets_and_text_features(client, dataset):
    text = "".join(f"{'win cash prize now' if i % 3 == 0 else 'see you at home'} {i},"
                   f"{'spam' if i % 3 == 0 else 'ham'}\n" for i in range(90))
    version = upload(client, dataset["id"], ("t,y\n" + text + "hello there friend,\n").encode()).json()
    _, record = run(client, version["version_id"], features=["t"])
    assert record["result"]["metrics"]["accuracy"] == 1
    assert "Dropped 1 rows with no target." in record["result"]["warnings"]
