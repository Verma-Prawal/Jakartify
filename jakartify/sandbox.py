"""Build-and-test verification of a migrated project.

Three backends:
- DockerMavenSandbox: default for local/dev. Two phases so that model-written code
  never runs with network access:
    1. resolve dependencies and compile (network on, no project code executed)
    2. run the tests offline (`--network none`, CPU/memory/pid limits, dropped capabilities)
- LocalMavenSandbox: runs `mvn` directly, for single-container deployments where the
  container itself is the isolation boundary.
- NoSandbox: skips verification (used when no build tool is available).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Protocol

from .config import Settings
from .models import CompileError, FailedTest, VerifyResult

_COMPILE_ERR = re.compile(
    r"^\[ERROR\]\s+(?P<path>\S+\.java):\[(?P<line>\d+),\d+\]\s+(?P<msg>.+)$", re.MULTILINE
)
_OFFLINE_MISS = re.compile(r"offline mode|has not been downloaded from it before", re.IGNORECASE)


class Sandbox(Protocol):
    name: str

    def run(self, project_dir: Path) -> VerifyResult: ...


# ----------------------------------------------------------------------------- parsing


def _relative(path: str, project_dir: Path) -> str:
    p = path.replace("\\", "/")
    for prefix in (str(project_dir).replace("\\", "/") + "/", "/work/"):
        if p.startswith(prefix):
            return p[len(prefix) :]
    idx = p.find("src/")
    return p[idx:] if idx != -1 else p


def parse_compile_errors(log: str, project_dir: Path) -> list[CompileError]:
    errors: list[CompileError] = []
    seen: set[tuple[str, int, str]] = set()
    lines = log.splitlines()
    for m in _COMPILE_ERR.finditer(log):
        rel = _relative(m.group("path"), project_dir)
        msg = m.group("msg").strip()
        # javac puts "symbol: ..." / "location: ..." on the following lines; keep them, they matter to the fixer
        line_idx = log[: m.start()].count("\n")
        for extra in lines[line_idx + 1 : line_idx + 3]:
            s = extra.strip()
            if s.startswith(("symbol:", "location:", "[ERROR]   symbol", "[ERROR]   location")):
                msg += " | " + s.removeprefix("[ERROR]").strip()
        key = (rel, int(m.group("line")), msg)
        if key not in seen:
            seen.add(key)
            errors.append(CompileError(file=rel, line=int(m.group("line")), message=msg[:500]))
    return errors


def parse_surefire_reports(project_dir: Path) -> dict:
    """Aggregate target/surefire-reports/TEST-*.xml (more reliable than scraping console output)."""
    totals = {"tests_run": 0, "failures": 0, "errors": 0, "skipped": 0}
    failed: list[FailedTest] = []
    passed_classes: list[str] = []
    found = False
    for report in sorted(project_dir.glob("**/target/surefire-reports/TEST-*.xml")):
        try:
            suite = ET.parse(report).getroot()  # noqa: S314 - file produced by our own build
        except ET.ParseError:
            continue
        found = True
        f = int(suite.get("failures", 0))
        e = int(suite.get("errors", 0))
        totals["tests_run"] += int(suite.get("tests", 0))
        totals["failures"] += f
        totals["errors"] += e
        totals["skipped"] += int(suite.get("skipped", 0))
        name = suite.get("name", "")
        if f == 0 and e == 0 and int(suite.get("tests", 0)) > 0:
            passed_classes.append(name)
        for case in suite.findall("testcase"):
            problem = case.find("failure")
            if problem is None:
                problem = case.find("error")
            if problem is not None:
                failed.append(
                    FailedTest(
                        class_name=case.get("classname", name),
                        test_name=case.get("name", ""),
                        message=(problem.get("message") or (problem.text or ""))[:500],
                    )
                )
    return {"found": found, **totals, "failed_tests": failed, "passed_classes": passed_classes}


def build_result(
    log: str, project_dir: Path, exit_code: int, duration: float, timed_out: bool = False
) -> VerifyResult:
    tail = "\n".join(log.splitlines()[-60:])
    if timed_out:
        return VerifyResult(status="error", log_tail="Build timed out.\n" + tail, duration_s=duration)
    compile_errors = parse_compile_errors(log, project_dir)
    sf = parse_surefire_reports(project_dir)
    result = VerifyResult(
        status="passed",
        compile_errors=compile_errors,
        tests_run=sf["tests_run"],
        failures=sf["failures"],
        errors=sf["errors"],
        skipped=sf["skipped"],
        failed_tests=sf["failed_tests"],
        passed_test_classes=sf["passed_classes"],
        log_tail=tail,
        duration_s=round(duration, 2),
    )
    if compile_errors or "COMPILATION ERROR" in log:
        result.status = "compile_failed"
    elif sf["failures"] or sf["errors"]:
        result.status = "tests_failed"
    elif exit_code != 0:
        result.status = "error"
    return result


# ----------------------------------------------------------------------------- backends


def _run(cmd: list[str], cwd: Path | None, timeout: int, env: dict | None = None) -> tuple[int, str, bool]:
    try:
        proc = subprocess.run(  # noqa: S603 - fixed argv, no shell
            cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env
        )
        return proc.returncode, proc.stdout + proc.stderr, False
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
        return 124, out, True
    except FileNotFoundError as exc:
        return 127, f"Executable not found: {exc}", False


def _clean(project_dir: Path) -> None:
    shutil.rmtree(project_dir / "target", ignore_errors=True)  # stale surefire reports would lie


class DockerMavenSandbox:
    name = "docker"

    def __init__(self, settings: Settings):
        self.s = settings
        self.host_data_dir = os.getenv("SANDBOX_HOST_DATA_DIR")  # set when the app itself runs in Docker

    def _host_path(self, project_dir: Path) -> str:
        p = str(project_dir.resolve())
        if self.host_data_dir and p.startswith(str(self.s.data_dir)):
            return self.host_data_dir.rstrip("/") + p[len(str(self.s.data_dir)) :]
        return p

    def _docker(self, project_dir: Path, network: bool, mvn_args: list[str]) -> list[str]:
        cmd = [
            "docker", "run", "--rm",
            "-v", f"{self._host_path(project_dir)}:/work",
            "-v", "jakartify-m2:/root/.m2",
            "-w", "/work",
            "--memory", self.s.sandbox_memory,
            "--cpus", "2",
            "--pids-limit", "512",
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges",
        ]  # fmt: skip
        if not network:
            cmd += ["--network", "none"]
        return cmd + [self.s.sandbox_image, "mvn", "-B", "-ntp", *mvn_args]

    def run(self, project_dir: Path) -> VerifyResult:
        _clean(project_dir)
        start = time.monotonic()
        # Phase 1: download dependencies and compile. Selecting a non-existent test makes Surefire
        # resolve its JUnit Platform provider without executing any project code.
        code1, log1, to1 = _run(
            self._docker(
                project_dir, True,
                ["test", "-Dtest=JakartifyNoSuchTest", "-Dsurefire.failIfNoSpecifiedTests=false"],
            ),
            None, self.s.sandbox_timeout_s,
        )  # fmt: skip
        if to1 or code1 != 0:
            return build_result(log1, project_dir, code1, time.monotonic() - start, to1)
        # Phase 2: run tests with no network.
        code2, log2, to2 = _run(
            self._docker(project_dir, False, ["-o", "test"]), None, self.s.sandbox_timeout_s
        )
        if code2 != 0 and _OFFLINE_MISS.search(log2):
            log2 += "\n[jakartify] WARNING: offline test run missed a dependency; retried with network.\n"
            code2, extra, to2 = _run(
                self._docker(project_dir, True, ["test"]), None, self.s.sandbox_timeout_s
            )
            log2 += extra
        return build_result(log1 + "\n" + log2, project_dir, code2, time.monotonic() - start, to2)


class LocalMavenSandbox:
    name = "local"

    def __init__(self, settings: Settings):
        self.s = settings

    def run(self, project_dir: Path) -> VerifyResult:
        _clean(project_dir)
        start = time.monotonic()
        env = {**os.environ, "MAVEN_OPTS": os.getenv("MAVEN_OPTS", "-Xmx512m")}
        code, log, timed_out = _run(["mvn", "-B", "-ntp", "test"], project_dir, self.s.sandbox_timeout_s, env)
        return build_result(log, project_dir, code, time.monotonic() - start, timed_out)


class NoSandbox:
    name = "none"

    def run(self, project_dir: Path) -> VerifyResult:
        return VerifyResult(status="skipped", log_tail="Verification skipped (SANDBOX=none).")


def make_sandbox(kind: str, settings: Settings) -> Sandbox:
    if kind == "docker":
        return DockerMavenSandbox(settings)
    if kind == "local":
        return LocalMavenSandbox(settings)
    if kind == "none":
        return NoSandbox()
    raise ValueError(f"Unknown sandbox {kind!r}; expected docker, local or none")
