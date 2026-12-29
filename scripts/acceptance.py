"""The 25-step workflow with real processes, including a restart of every service.

Needs PostgreSQL and Redis installed as Linux services, and DATABASE_URL, REDIS_URL,
ARTIFACT_ROOT and ALLOW_REGISTRATION=true set. Run: python scripts/acceptance.py
"""
import hashlib
import subprocess
import time

import httpx

api = httpx.Client(base_url="http://127.0.0.1:8000/api/v1", timeout=60)
procs, step = [], 0


def ok(text, condition=True):
    global step
    step += 1
    assert condition, f"step {step} failed: {text}"
    print(f"PASS {step:2} {text}")


def start():
    for args in (["uvicorn", "backend.app.main:app", "--port", "8000"],
                 ["python", "-m", "backend.app.worker"], ["python", "-m", "backend.app.scheduler"]):
        procs.append(subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    for _ in range(60):
        try:
            if httpx.get("http://127.0.0.1:8000/health/ready").status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(1)
    raise SystemExit("API did not become ready")


def stop():
    while procs:
        p = procs.pop()
        p.terminate()
        p.wait(timeout=100)  # an idle RQ worker takes about a minute to exit


def job(response):
    j = response.json()
    for _ in range(300):
        if j["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.2)
        j = api.get(f"/jobs/{j['id']}").json()
    assert j["status"] == "succeeded", j
    return j


def csv(n, shift=0, groups="ab"):
    return ("x,g,y\n" + "".join(f"{i % 97 + shift},{groups[i % len(groups)]},{int(i % 97 > 48)}\n"
                                 for i in range(n))).encode()


try:
    subprocess.run(["alembic", "upgrade", "head"], check=True, capture_output=True)
    start()
    user = {"username": f"accept{int(time.time())}", "password": "correct-horse-1"}
    api.post("/auth/register", json=user)
    api.headers["Authorization"] = f"Bearer {api.post('/auth/login', json=user).json()['token']}"
    ok("application started", api.get("/projects").status_code == 200)
    p = api.post("/projects", json={"name": "Acceptance"}).json()["id"]
    ok("project created", bool(p))
    d = api.post(f"/projects/{p}/datasets", json={"name": "synthetic"}).json()["id"]
    ok("dataset created", bool(d))
    data = csv(600)
    upload = lambda body: api.post(f"/datasets/{d}/uploads", files={"file": ("s.csv", body)})
    first = upload(data)
    ok("CSV uploaded", first.status_code == 202)
    v1 = job(first)["version_id"]
    bad = api.get(f"/jobs/{upload(b'a,a' + bytes([10]) + b'1,2').json()['id']}").json()
    time.sleep(2)
    bad = api.get(f"/jobs/{bad['id']}").json()
    ok("invalid file rejected", bad["error_code"] == "INVALID_DATASET_SCHEMA")
    version = api.get(f"/versions/{v1}").json()
    ok("immutable version with checksum", version["source_sha256"] == hashlib.sha256(data).hexdigest())
    ok("manifest", api.get(f"/versions/{v1}/manifest").json()["manifest"]["version_id"] == v1)
    ok("profile", api.get(f"/versions/{v1}/profile").json()["row_count"] == 600)
    api.put(f"/datasets/{d}/rules", json=[{"name": "range", "type": "range", "column": "x",
                                           "max": 120, "severity": "critical"}])
    job(api.post(f"/versions/{v1}/quality"))
    ok("quality checks", api.get(f"/versions/{v1}/quality").json()["runs"][0]["status"] == "passed")
    derived = job(api.post(f"/versions/{v1}/preprocess", json=[{"op": "drop_duplicates"}]))["version_id"]
    ok("preprocessing ran", bool(derived))
    ok("derived version", api.get(f"/versions/{derived}").json()["parent_version_id"] == v1)
    v2 = job(upload(csv(600, 40, "az")))["version_id"]
    cid = job(api.post(f"/versions/{v2}/compare", json={"reference_version_id": v1}))["id"]
    ok("versions compared")
    report = api.get(f"/comparisons/{cid}").json()["report"]
    drift = {f["column"] for f in report["features"] if f["severity"] == "significant"}
    ok("controlled drift detected", {"x", "g"} <= drift)
    evidence = api.get(f"/comparisons/{cid}/feature", params={"column": "g"}).json()
    ok("drift evidence", evidence["feature"]["categories"]["new"]["examples"] == ["z"])
    graph = api.get(f"/datasets/{d}/lineage").json()
    ok("impact graph", bool(graph["nodes"]))
    ok("lineage links", any(e["source"] == v1 and e["label"] == "parent" for e in graph["edges"]))
    config = {"task": "classification", "target": "y", "features": ["x", "g"], "model": "decision_tree"}
    eid = job(api.post(f"/versions/{v1}/experiments", json=config))["id"]
    ok("experiment trained")
    run = api.get(f"/experiments/{eid}").json()
    ok("real target and held-out score", run["config"]["target"] == "y" and run["result"]["test_rows"] > 0
       and run["result"]["metrics"]["accuracy"] > 0.9)
    again = job(api.post(f"/experiments/{eid}/reproduce"))["id"]
    ok("experiment reproduced", api.get(f"/experiments/{again}").json()["result"]["reproduction_matches"])
    graph = api.get(f"/datasets/{d}/lineage").json()
    ok("dataset linked to experiment", any(e["source"] == v1 and e["label"] == "trained" for e in graph["edges"]))
    m = api.put(f"/datasets/{d}/monitor", json={"reference_version_id": v1, "interval_minutes": 1}).json()["id"]
    api.post(f"/monitors/{m}/batches", files={"file": ("b.csv", csv(600, 60))})
    ok("monitoring configured", bool(m))
    history = []
    for _ in range(120):
        history = api.get(f"/monitors/{m}").json()["history"]
        if history and history[0]["status"] == "succeeded":
            break
        time.sleep(1)
    ok("scheduled monitoring result", bool(history) and history[0]["status"] == "succeeded")
    kinds = {a["kind"] for a in api.get("/alerts").json() if a["monitor_id"] == m}
    ok("alerts raised", {"drift", "quality"} <= kinds)
    export = api.get(f"/comparisons/{cid}/export")
    ok("report exported", export.status_code == 200 and "Findings" in export.text)
    stop()
    for name in ("postgresql", "redis-server"):
        subprocess.run(["service", name, "restart"], check=True, capture_output=True)
    start()
    kept = api.get(f"/versions/{v1}/download")
    ok("records and files survive a restart of all services", kept.content == data
       and api.get(f"/experiments/{eid}/model").status_code == 200
       and api.get(f"/comparisons/{cid}").status_code == 200)
finally:
    stop()
