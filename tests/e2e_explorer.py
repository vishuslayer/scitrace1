"""Browser check. Needs API, worker and `npm run preview` running: python tests/e2e_explorer.py"""
import time

import httpx
from playwright.sync_api import expect, sync_playwright

api = httpx.Client(base_url="http://127.0.0.1:8000/api/v1", timeout=30)


def done(response):
    job = response.json()
    while job["status"] not in ("succeeded", "failed"):
        time.sleep(0.1)
        job = api.get(f"/jobs/{job['id']}").json()
    assert job["status"] == "succeeded", job
    return job


def csv(extra=""):
    return ("n,g\n" + "".join(f"{i % 40},{'ab'[i % 2]}\n" for i in range(200)) + extra).encode()


name = f"e2e {time.time()}"
USER = {"username": "e2e-user", "password": "correct-horse-1"}
api.post("/auth/register", json=USER)  # needs ALLOW_REGISTRATION=true if accounts exist
api.headers["Authorization"] = f"Bearer {api.post('/auth/login', json=USER).json()['token']}"
project = api.post("/projects", json={"name": name}).json()["id"]
dataset = api.post(f"/projects/{project}/datasets", json={"name": name}).json()["id"]
v1, v2 = (done(api.post(f"/datasets/{dataset}/uploads", files={"file": ("e.csv", body)}))["version_id"]
          for body in (csv(), csv("99,z\n" * 100)))
done(api.post(f"/versions/{v2}/compare", json={"reference_version_id": v1}))

with sync_playwright() as p:
    page = p.chromium.launch().new_page(viewport={"width": 1280, "height": 800})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto("http://127.0.0.1:4173")
    expect(page.get_by_role("heading", name="Know what changed in your data")).to_be_visible()
    page.get_by_role("link", name="Sign in or create account").first.click()
    page.get_by_label("Username").fill(USER["username"])
    page.get_by_label("Password").fill(USER["password"])
    page.get_by_role("button", name="Sign in").click()
    page.locator("header select").nth(0).select_option(project)
    page.locator("header select").nth(1).select_option(dataset)
    page.get_by_role("button", name="Compare", exact=True).first.click()
    page.locator("select[name=current]").select_option(v2)
    page.get_by_role("button", name="Compare").last.click()
    expect(page.get_by_role("heading", name="Findings")).to_be_visible()
    expect(page.locator("select[name=current]")).to_have_value(v2)  # selection survives the run
    page.get_by_role("button", name="Versions").click()
    page.locator(".page > p select").select_option(v2)
    page.get_by_role("button", name="Show profile").click()
    expect(page.locator("table").last).to_contain_text("missing count")
    page.get_by_role("button", name="Experiments").click()
    page.locator(".page > p select").select_option(v2)
    page.locator("select[name=task]").select_option("regression")
    page.locator("select[name=model]").select_option("ridge")
    page.locator("select[name=target]").select_option("n")
    page.locator("select[name=features]").select_option("g")
    page.get_by_role("button", name="Train").click()
    expect(page.get_by_role("status")).to_have_text("Done.", timeout=30000)
    nav = lambda n: page.locator("nav").get_by_role("button", name=n, exact=True).click()
    ok = lambda: expect(page.get_by_role("status")).to_have_text("Done.", timeout=30000)
    nav("Home")
    page.get_by_label("New project").fill("made in browser")
    page.get_by_role("button", name="Create project").click(); ok()
    page.get_by_label("New dataset").fill("browser dataset")
    page.get_by_role("button", name="Create dataset").click(); ok()
    nav("Versions")
    page.locator("input[type=file]").set_input_files(files={"name": "u.csv", "mimeType": "text/csv", "buffer": csv("7,a\n")})
    page.get_by_role("button", name="Upload").click(); ok()
    nav("Quality")
    page.locator(".page > p select").select_option(v1)
    page.locator("textarea[name=rules]").fill('[{"name":"cap","type":"range","column":"n","max":5,"severity":"critical"}]')
    page.get_by_role("button", name="Save rules").click(); ok()
    page.get_by_role("button", name="Run checks").click(); ok()
    expect(page.locator("table")).to_contain_text("Not met")
    page.get_by_role("button", name="Approve version").click()
    expect(page.get_by_role("status")).to_contain_text("critical quality rule failed")
    page.get_by_role("button", name="Create derived version").click(); ok()
    nav("Monitoring")
    page.get_by_role("button", name="Save monitor").click(); ok()
    page.locator("input[type=file]").set_input_files(files={"name": "b.csv", "mimeType": "text/csv", "buffer": csv("9,q\n" * 100)})
    page.get_by_role("button", name="Queue batch").click(); ok()
    nav("Alerts")
    button = page.get_by_role("button", name="Acknowledge:").first
    expect(button).to_be_visible(); button.click(); ok()
    nav("Compare")
    page.locator("select[name=current]").select_option(v2)
    page.get_by_role("button", name="Compare").last.click(); ok()
    with page.expect_download() as download:
        page.get_by_role("button", name="Export report").click()
    assert "Scitrace comparison report" in open(download.value.path()).read()
    page.get_by_role("button", name="Lineage").click()
    for kind in ("source", "version", "step", "quality", "drift", "experiment"):
        expect(page.locator(f".react-flow__node.{kind}").first).to_be_visible()
    page.locator(".react-flow__node.drift").first.click()
    page.get_by_label("Feature").select_option("g")
    expect(page.locator("aside")).to_contain_text("Jensen-Shannon")
    expect(page.locator(".recharts-bar-rectangle").first).to_be_visible()
    page.screenshot(path="/tmp/explorer.png")
    page.get_by_role("button", name="Show baseline").click()
    expect(page.locator("aside h2")).to_have_text("Version 1")
    page.locator(".react-flow__node.version", has_text="Version 2").focus()
    page.keyboard.press("Enter")
    expect(page.locator("aside h2")).to_have_text("Version 2")
    assert not errors, errors
    print("browser check passed")
