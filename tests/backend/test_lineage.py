from sqlalchemy import text

from backend.app.db import session_factory
from backend.app.services.lineage import _related
from tests.backend.helpers import upload

CSV = "n,g\n" + "".join(f"{i % 40},{'ab'[i % 2]}\n" for i in range(200))


def test_graph_traversal_and_evidence(client, dataset):
    api, base = "/api/v1", f"/api/v1/datasets/{dataset['id']}/lineage"
    assert client.get(base).json() == {"nodes": [], "edges": []}
    v1 = upload(client, dataset["id"], CSV.encode()).json()["version_id"]
    v2 = upload(client, dataset["id"], (CSV + "99,z\n" * 100).encode()).json()["version_id"]
    v3 = client.post(f"{api}/versions/{v1}/preprocess", json=[{"op": "drop_duplicates"}]).json()["version_id"]
    job = client.post(f"{api}/versions/{v2}/compare", json={"reference_version_id": v1}).json()["id"]
    graph = client.get(base).json()
    links = {(e["source"], e["target"]) for e in graph["edges"]}
    assert {(v1, v2), (v1, f"step:{v3}"), (f"step:{v3}", v3), (v2, f"drift:{job}")} <= links
    ids = {n["id"] for n in graph["nodes"]}
    assert all(a in ids and b in ids for a, b in links)  # no dangling edges
    focused = {n["id"] for n in client.get(base, params={"focus": v3}).json()["nodes"]}
    assert v1 in focused and v2 not in focused
    evidence = client.get(f"{api}/comparisons/{job}/feature", params={"column": "g"}).json()
    assert evidence["current"]["number"] == 2 and evidence["feature"]["categories"]["new"]["examples"] == ["z"]
    assert sum(x["count"] for x in evidence["baseline"]["profile"]["frequencies"]) == 200
    assert client.get(f"{api}/comparisons/{job}/feature", params={"column": "no"}).status_code == 404
    with session_factory()() as db:  # corrupt a parent link: traversal must still end
        db.execute(text("UPDATE dataset_versions SET parent_version_id=:c WHERE id=:p"), {"c": v2, "p": v1})
        db.commit()
    assert client.get(base, params={"focus": v1}).status_code == 200
    assert _related({"a": "b", "b": "a"}, "a") == {"a", "b"}
    with session_factory()() as db:
        db.execute(text("UPDATE dataset_versions SET parent_version_id=NULL WHERE id=:p"), {"p": v1})
        db.commit()
