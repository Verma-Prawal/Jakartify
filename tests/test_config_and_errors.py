"""Configuration validation, git clone failure handling, and the API's catch-all error response."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from jakartify import ingest
from jakartify.api.app import create_app
from jakartify.config import Settings
from jakartify.ingest import IngestError, clone_repo

URL = "https://github.com/acme/legacy-app"


def test_bad_integer_setting_fails_fast(monkeypatch):
    monkeypatch.setenv("MAX_REPAIRS", "three")
    with pytest.raises(ValueError, match="MAX_REPAIRS must be an integer"):
        Settings()


@pytest.mark.parametrize("value,expected", [("false", False), ("0", False), ("true", True), ("", True)])
def test_metrics_flag(monkeypatch, value, expected):
    monkeypatch.setenv("METRICS_ENABLED", value)
    assert Settings().metrics_enabled is expected


def _fake_git(monkeypatch, behaviour):
    calls = []

    def run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return behaviour(cmd)

    monkeypatch.setattr(ingest.subprocess, "run", run)
    return calls


def test_clone_is_shallow_promptless_and_strips_git(monkeypatch, tmp_path, settings):
    dest = tmp_path / "repo"

    def ok(cmd):
        (dest / ".git").mkdir(parents=True)
        (dest / "pom.xml").write_text("<project/>")
        return SimpleNamespace(returncode=0, stderr="")

    calls = _fake_git(monkeypatch, ok)
    assert clone_repo(URL, dest, settings) == dest
    cmd, kwargs = calls[0]
    assert cmd[:3] == ["git", "clone", "--depth"] and cmd[-2:] == [URL, str(dest)]
    assert "--" in cmd  # the URL can never be read as an option
    assert kwargs["env"]["GIT_TERMINAL_PROMPT"] == "0"
    assert not (dest / ".git").exists()


def test_clone_failure_timeout_and_missing_git(monkeypatch, tmp_path, settings):
    _fake_git(monkeypatch, lambda cmd: SimpleNamespace(returncode=128, stderr="fatal: repository not found"))
    with pytest.raises(IngestError, match="repository not found"):
        clone_repo(URL, tmp_path / "a", settings)

    def timeout(cmd):
        raise subprocess.TimeoutExpired(cmd, 120)

    _fake_git(monkeypatch, timeout)
    with pytest.raises(IngestError, match="timed out"):
        clone_repo(URL, tmp_path / "b", settings)

    def missing(cmd):
        raise FileNotFoundError("git")

    _fake_git(monkeypatch, missing)
    with pytest.raises(IngestError, match="git is not installed"):
        clone_repo(URL, tmp_path / "c", settings)


def test_clone_rejects_bad_ref_and_url(settings, tmp_path):
    with pytest.raises(IngestError, match="Invalid git ref"):
        clone_repo(URL, tmp_path / "x", settings, ref="main; rm -rf /")
    with pytest.raises(IngestError, match="Only public"):
        clone_repo("http://evil.local/x", tmp_path / "y", settings)


def test_unexpected_api_error_returns_json_without_details(settings):
    app = create_app(settings)

    @app.get("/api/boom")
    def boom():
        raise RuntimeError("secret internal detail")

    app.router.routes.insert(0, app.router.routes.pop())  # before the static mount
    with TestClient(app, raise_server_exceptions=False) as client:
        r = client.get("/api/boom")
    assert r.status_code == 500
    assert r.json() == {"detail": "Internal server error."}
    assert "secret" not in r.text
