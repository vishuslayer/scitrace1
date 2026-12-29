def sign_in(client, name="alice"):
    body = {"username": name, "password": "correct-horse-1"}
    client.post("/api/v1/auth/register", json=body)
    token = client.post("/api/v1/auth/login", json=body).json()["token"]
    client.headers["Authorization"] = f"Bearer {token}"
    return client


def upload(client, dataset_id, content, name="data.csv", **form):
    return client.post(f"/api/v1/datasets/{dataset_id}/uploads",
                       files={"file": (name, content, "text/csv")}, data=form)


def version_of(client, job):
    return client.get(f"/api/v1/versions/{job['version_id']}").json()
