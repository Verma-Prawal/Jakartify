"""Sandbox runners: the Docker isolation flags, the two-phase run, timeouts and missing tools.

`_run` is replaced with a recorder, so these tests need neither Docker nor Maven.
"""

from __future__ import annotations

import subprocess
from dataclasses import replace

import pytest

from jakartify import sandbox
from jakartify.sandbox import DockerMavenSandbox, LocalMavenSandbox, NoSandbox, _run, make_sandbox


class Recorder:
    def __init__(self, *results):
        self.results, self.cmds = list(results), []

    def __call__(self, cmd, cwd, timeout, env=None):
        self.cmds.append(cmd)
        return self.results[min(len(self.cmds) - 1, len(self.results) - 1)]


@pytest.fixture
def project(tmp_path):
    (tmp_path / "target").mkdir()  # stale build output must be removed before a run
    return tmp_path


def test_docker_runs_compile_with_network_then_tests_without(monkeypatch, project, settings):
    rec = Recorder((0, "BUILD SUCCESS", False), (0, "BUILD SUCCESS", False))
    monkeypatch.setattr(sandbox, "_run", rec)
    result = DockerMavenSandbox(replace(settings, sandbox_memory="1g")).run(project)

    assert result.status == "passed"
    assert not (project / "target").exists()
    phase1, phase2 = rec.cmds
    for cmd in (phase1, phase2):
        for flag in ("--cap-drop", "ALL", "--pids-limit", "no-new-privileges", "--memory", "1g", "--rm"):
            assert flag in cmd
    assert "--network" not in phase1  # dependencies need the network ...
    assert phase2[phase2.index("--network") + 1] == "none"  # ... model-written tests never get it
    assert "-o" in phase2  # Maven offline


def test_docker_stops_after_failed_compile(monkeypatch, project, settings):
    log = "[ERROR] /work/src/main/java/A.java:[3,5] cannot find symbol\nCOMPILATION ERROR"
    rec = Recorder((1, log, False))
    monkeypatch.setattr(sandbox, "_run", rec)
    result = DockerMavenSandbox(settings).run(project)
    assert result.status == "compile_failed"
    assert len(rec.cmds) == 1


def test_docker_timeout_is_reported_as_error(monkeypatch, project, settings):
    monkeypatch.setattr(sandbox, "_run", Recorder((124, "", True)))
    result = DockerMavenSandbox(settings).run(project)
    assert result.status == "error"
    assert "timed out" in result.log_tail


def test_offline_miss_is_retried_once_with_network(monkeypatch, project, settings):
    rec = Recorder(
        (0, "", False),
        (1, "Cannot access central in offline mode", False),
        (0, "BUILD SUCCESS", False),
    )
    monkeypatch.setattr(sandbox, "_run", rec)
    result = DockerMavenSandbox(settings).run(project)
    assert len(rec.cmds) == 3
    assert "--network" not in rec.cmds[2]
    assert "retried with network" in result.log_tail


def test_host_path_translation_when_app_runs_in_docker(monkeypatch, settings):
    monkeypatch.setenv("SANDBOX_HOST_DATA_DIR", "/srv/jakartify-data")
    sb = DockerMavenSandbox(settings)
    job = settings.data_dir / "jobs" / "1" / "output"
    assert sb._host_path(job).replace("\\", "/") == "/srv/jakartify-data/jobs/1/output"


def test_local_sandbox_reports_missing_maven(monkeypatch, project, settings):
    monkeypatch.setattr(sandbox, "_run", Recorder((127, "Executable not found: mvn", False)))
    assert LocalMavenSandbox(settings).run(project).status == "error"


def test_run_handles_missing_executable_and_timeout(monkeypatch, tmp_path):
    code, out, timed_out = _run(["definitely-not-a-real-binary-xyz"], tmp_path, 5)
    assert (code, timed_out) == (127, False) and "not found" in out

    def slow(*a, **k):
        raise subprocess.TimeoutExpired(cmd="mvn", timeout=1, output="partial")

    monkeypatch.setattr(sandbox.subprocess, "run", slow)
    assert _run(["mvn"], tmp_path, 1) == (124, "partial", True)


def test_make_sandbox(settings):
    assert isinstance(make_sandbox("none", settings), NoSandbox)
    assert make_sandbox("none", settings).run(settings.data_dir).status == "skipped"
    assert isinstance(make_sandbox("local", settings), LocalMavenSandbox)
    with pytest.raises(ValueError, match="Unknown sandbox"):
        make_sandbox("vm", settings)
