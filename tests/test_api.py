"""API tests. Jobs run synchronously through the real pipeline in rules-only mode with SANDBOX=none."""

from __future__ import annotations

import io
import zipfile
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from jakartify.api.app import create_app
from jakartify.api.runner import JobRunner

from .conftest import SAMPLES


class SyncRunner(JobRunner):
    """Runs the job inline so tests do not need to poll."""

    def submit(self, job_id, source, options):
        self._run(job_id, source, options)


@pytest.fixture
def client(settings):
    app = create_app(settings, runner_factory=SyncRunner)
    with TestClient(app) as c:
        yield c


def _sample_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for f in (SAMPLES / "order-routing").rglob("*"):
            if f.is_file():
                zf.write(f, "order-routing/" + f.relative_to(SAMPLES / "order-routing").as_posix())
    return buf.getvalue()


def test_health_samples_providers(client):
    assert client.get("/api/health").json()["status"] == "ok"
    assert "bank-ledger" in {s["name"] for s in client.get("/api/samples").json()}
    providers = {p["id"]: p for p in client.get("/api/providers").json()}
    assert providers["rules"]["available"] is True


def test_sample_job_end_to_end(client):
    r = client.post("/api/jobs", data={"sample": "bank-ledger", "provider": "rules"})
    assert r.status_code == 202
    job_id = r.json()["id"]

    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "completed"
    assert job["outcome"] == "unverified"  # no sandbox in tests
    assert job["report"]["modernization"]["total_before"] > job["report"]["modernization"]["total_after"]

    stages = [e["stage"] for e in client.get(f"/api/jobs/{job_id}/events").json()]
    assert stages[0] == "ingest" and stages[-1] == "report"
    after = client.get(f"/api/jobs/{job_id}/events").json()[-1]["id"]
    assert client.get(f"/api/jobs/{job_id}/events?after={after}").json() == []

    files = client.get(f"/api/jobs/{job_id}/files").json()
    test_file = next(f for f in files if f["path"].endswith("AccountTest.java"))
    assert "junit4_to_junit5" in test_file["rules"]

    diff = client.get(f"/api/jobs/{job_id}/diff", params={"path": test_file["path"]}).json()
    assert "+import org.junit.jupiter.api.Test;" in diff["diff"]

    dl = client.get(f"/api/jobs/{job_id}/download")
    assert dl.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(dl.content)).namelist()
    assert "pom.xml" in names and "MIGRATION_REPORT.json" in names

    assert client.get("/api/jobs").json()[0]["id"] == job_id


def test_zip_upload_job(client):
    r = client.post(
        "/api/jobs",
        data={"provider": "rules"},
        files={"file": ("order-routing.zip", _sample_zip(), "application/zip")},
    )
    assert r.status_code == 202
    job = client.get(f"/api/jobs/{r.json()['id']}").json()
    assert job["status"] == "completed", job["error"]
    assert job["source_name"] == "order-routing.zip"


def test_bad_upload_fails_the_job_with_a_clear_message(client):
    r = client.post(
        "/api/jobs", data={"provider": "rules"}, files={"file": ("x.zip", b"not a zip", "application/zip")}
    )
    job = client.get(f"/api/jobs/{r.json()['id']}").json()
    assert job["status"] == "failed"
    assert "not a valid .zip" in job["error"]


@pytest.mark.parametrize(
    "data,files,msg",
    [
        ({"provider": "rules"}, None, "exactly one source"),
        ({"sample": "bank-ledger", "git_url": "https://github.com/a/b"}, None, "exactly one source"),
        ({"sample": "nope"}, None, "Unknown sample"),
        ({"git_url": "http://internal.local/repo"}, None, "Only public"),
        ({"sample": "bank-ledger", "provider": "skynet"}, None, "Unknown provider"),
        ({"sample": "bank-ledger", "max_repairs": "9"}, None, "between 0 and 5"),
        ({}, {"file": ("x.tar.gz", b"x", "application/gzip")}, ".zip"),
    ],
)
def test_validation_errors(client, data, files, msg):
    r = client.post("/api/jobs", data=data, files=files)
    assert r.status_code == 422
    assert msg in r.json()["detail"]


def test_unconfigured_provider_is_rejected(client, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    r = client.post("/api/jobs", data={"sample": "bank-ledger", "provider": "anthropic"})
    assert r.status_code == 422
    assert "not configured" in r.json()["detail"]


def test_upload_size_limit(settings):
    app = create_app(replace(settings, max_upload_mb=1), runner_factory=SyncRunner)
    with TestClient(app) as c:
        r = c.post("/api/jobs", files={"file": ("big.zip", b"0" * (1024 * 1024 + 10), "application/zip")})
    assert r.status_code == 413


def test_not_found_and_traversal(client):
    assert client.get("/api/jobs/not-a-uuid").status_code == 404
    assert client.get("/api/jobs/00000000-0000-0000-0000-000000000000").status_code == 404
    job_id = client.post("/api/jobs", data={"sample": "order-routing"}).json()["id"]
    r = client.get(f"/api/jobs/{job_id}/diff", params={"path": "../../jakartify.db"})
    assert r.status_code == 404


def test_api_key_protects_paid_providers(settings, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    app = create_app(replace(settings, api_key="s3cret"), runner_factory=SyncRunner)
    llm_job = {"sample": "bank-ledger", "provider": "anthropic"}
    with TestClient(app) as c:
        assert c.post("/api/jobs", data=llm_job).status_code == 401
        assert c.post("/api/jobs", data=llm_job, headers={"X-API-Key": "wrong"}).status_code == 401
        # the right key passes auth, then fails only because no Anthropic key is configured in tests
        assert c.post("/api/jobs", data=llm_job, headers={"X-API-Key": "s3cret"}).status_code == 422
        # the free rules baseline stays open for demo visitors
        assert c.post("/api/jobs", data={"sample": "bank-ledger", "provider": "rules"}).status_code == 202
        assert c.get("/api/health").status_code == 200


def test_interrupted_jobs_are_failed_on_startup(settings):
    app = create_app(settings, runner_factory=SyncRunner)
    app.state.store.create_job("11111111-1111-1111-1111-111111111111", "sample", "x", "rules", {})
    with TestClient(create_app(settings, runner_factory=SyncRunner)) as c:
        job = c.get("/api/jobs/11111111-1111-1111-1111-111111111111").json()
    assert job["status"] == "failed"
    assert "restarted" in job["error"]


def test_security_headers(client):
    r = client.get("/")
    assert r.status_code == 200
    assert r.headers["x-frame-options"] == "DENY"
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert "unsafe-inline" not in r.headers["content-security-policy"]
    assert r.headers["cache-control"] == "no-cache"  # UI assets are revalidated, so upgrades show at once
    for asset in ("/app.js", "/theme.js", "/styles.css", "/favicon.svg"):
        assert client.get(asset).status_code == 200, asset
    assert "cache-control" not in client.get("/api/health").headers


def test_metrics_endpoint_reports_jobs_and_routes(client):
    r = client.post("/api/jobs", data={"sample": "order-routing", "provider": "rules"})
    assert r.status_code == 202
    client.get(f"/api/jobs/{r.json()['id']}")

    m = client.get("/metrics")
    assert m.status_code == 200
    assert m.headers["content-type"].startswith("text/plain")
    body = m.text
    assert 'jakartify_jobs_submitted_total{provider="rules",source_kind="sample"}' in body
    assert 'jakartify_jobs_finished_total{outcome="unverified",provider="rules",status="completed"}' in body
    assert 'jakartify_agent_stage_duration_seconds_count{stage="analyze"}' in body
    assert 'jakartify_sandbox_runs_total{sandbox="none",status="skipped"}' in body
    # Routes are labelled by template, never by raw job id
    assert 'route="/api/jobs/{job_id}"' in body
    assert r.json()["id"] not in body


def test_metrics_can_be_disabled(settings):
    app = create_app(replace(settings, metrics_enabled=False), runner_factory=SyncRunner)
    with TestClient(app) as c:
        assert c.get("/metrics").status_code == 404


def test_metrics_label_static_ui_and_unknown_api_paths(client):
    client.get("/")
    client.get("/api/does-not-exist")
    body = client.get("/metrics").text
    assert 'route="/static"' in body
    assert "_created" not in body


def test_crashing_job_fails_safely_through_the_real_thread_pool(settings):
    """An unexpected exception marks the job failed with a generic message; internals stay in the log."""
    from jakartify.agents import MigrationOptions
    from jakartify.api.runner import JobSource
    from jakartify.api.store import JobStore

    def explode(*args, **kwargs):
        raise RuntimeError("database password is hunter2")

    store = JobStore(settings.data_dir / "t.db")
    runner = JobRunner(settings, store, run_fn=explode)
    store.create_job("11111111-1111-1111-1111-111111111111", "sample", "bank-ledger", "rules", {})
    (settings.data_dir / "jobs" / "11111111-1111-1111-1111-111111111111").mkdir(parents=True)
    runner.submit(
        "11111111-1111-1111-1111-111111111111", JobSource("sample", "bank-ledger"), MigrationOptions()
    ).result(timeout=30)
    runner.shutdown()

    job = store.get_job("11111111-1111-1111-1111-111111111111")
    assert job["status"] == "failed"
    assert job["error"] == "Internal error: RuntimeError"
    assert "hunter2" not in str(store.events("11111111-1111-1111-1111-111111111111"))
