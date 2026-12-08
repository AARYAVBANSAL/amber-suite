import time

import pytest
from starlette.testclient import TestClient

from amber_suite.ui import create_app

from conftest import D


def wait(c, jid, timeout=60):
    t = time.time()
    while time.time() - t < timeout:
        r = c.get(f"/status/{jid}").json()
        if r["status"] != "running":
            return r
        time.sleep(0.2)
    raise AssertionError("job did not finish")


def test_offline_demo_banner_and_sample_run():
    c = TestClient(create_app(oracle=True))
    assert "Offline demo mode" in c.get("/").text
    jid = c.post("/run-sample").json()["id"]
    r = wait(c, jid)
    assert r["status"] == "done", r
    html = c.get(f"/report/{jid}")
    assert html.status_code == 200 and "ALPHA-26-24-13" in html.text
    assert c.get(f"/report/{jid}/xlsx").status_code == 200
    assert c.get(f"/report/{jid}/json").json()["specialist"] == "package_pipeline"


def test_normal_mode_has_no_demo_banner():
    assert "Offline demo mode" not in TestClient(create_app(oracle=False)).get("/").text


def test_upload_without_files_is_rejected():
    assert TestClient(create_app()).post("/run", data={}).status_code == 400


def test_upload_missing_pieces_gives_a_plain_reason(monkeypatch):
    c = TestClient(create_app())
    jid = c.post("/run", files=[("files", ("bid.pdf", (D / "bid_A.pdf").read_bytes(), "application/pdf"))], data={"scope": "thing"}).json()["id"]
    r = wait(c, jid)
    assert r["status"] == "error" and "Missing required" in r["error"]


def test_upload_without_api_key_explains_how_to_fix(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    c = TestClient(create_app())
    names = ["bid_A.pdf", "bid_B.pdf", "spec_26_24_13.pdf", "schedule.xlsx", "purchase_orders.xlsx"]
    files = [("files", (n, (D / n).read_bytes(), "application/octet-stream")) for n in names]
    jid = c.post("/run", files=files, data={"scope": "Switchgear\nTesting"}).json()["id"]
    r = wait(c, jid)
    assert r["status"] == "error" and "API key" in r["error"]


def test_unsafe_filenames_and_types_are_neutralised():
    c = TestClient(create_app())
    files = [("files", ("../../evil.exe", b"x", "application/octet-stream")), ("files", ("../../../etc/passwd.txt", b"hello", "text/plain"))]
    jid = c.post("/run", files=files).json()["id"]
    from pathlib import Path
    from amber_suite.ui import JOBS
    folder = Path(JOBS[jid]["dir"])
    assert not (folder / "evil.exe").exists() and not Path("/etc/passwd.txt").exists()
    assert (folder / "passwd.txt").exists()


def test_eight_bid_sample_runs_in_the_app():
    c = TestClient(create_app(oracle=True))
    jid = c.post("/run-sample?which=transformers").json()["id"]
    r = wait(c, jid)
    assert r["status"] == "done", r
    assert "BETA-26-12-19" in c.get(f"/report/{jid}").text
