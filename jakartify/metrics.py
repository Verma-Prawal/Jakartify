"""Prometheus metrics for the API, the job runner and the agent pipeline.

Everything is registered once, at import, on the default registry and served by
`GET /metrics` (see api/app.py). Labels are kept to small, fixed sets (provider,
agent, stage, status, outcome, route template) so cardinality stays bounded no
matter how many jobs run.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from prometheus_client import Counter, Gauge, Histogram, Info, disable_created_metrics

from . import __version__

# The *_created series double the output and no panel uses them.
disable_created_metrics()

# Migrations take seconds to many minutes; HTTP calls take milliseconds.
_JOB_BUCKETS = (1, 5, 10, 30, 60, 120, 300, 600, 1200, 1800, 3600)
_STAGE_BUCKETS = (0.05, 0.1, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300, 600)
_LLM_BUCKETS = (0.25, 0.5, 1, 2, 5, 10, 20, 30, 60, 120)

BUILD_INFO = Info("jakartify_build", "Version and runtime configuration of this Jakartify instance")

# ---------------------------------------------------------------------------- HTTP
HTTP_REQUESTS = Counter(
    "jakartify_http_requests_total", "HTTP requests handled", ["method", "route", "status"]
)
HTTP_LATENCY = Histogram(
    "jakartify_http_request_duration_seconds", "HTTP request latency", ["method", "route"]
)
HTTP_IN_FLIGHT = Gauge("jakartify_http_requests_in_flight", "HTTP requests currently being handled")

# ---------------------------------------------------------------------------- jobs
JOBS_SUBMITTED = Counter(
    "jakartify_jobs_submitted_total", "Migration jobs accepted by the API", ["provider", "source_kind"]
)
JOBS_FINISHED = Counter(
    "jakartify_jobs_finished_total",
    "Migration jobs that reached a terminal state",
    ["provider", "status", "outcome"],
)
JOBS_QUEUED = Gauge("jakartify_jobs_queued", "Jobs waiting for a worker thread")
JOBS_RUNNING = Gauge("jakartify_jobs_running", "Jobs currently being migrated")
WORKER_THREADS = Gauge("jakartify_worker_threads", "Size of the migration worker pool")
JOB_DURATION = Histogram(
    "jakartify_job_duration_seconds",
    "Wall-clock time of a migration job, ingest to report",
    ["provider", "outcome"],
    buckets=_JOB_BUCKETS,
)

# ---------------------------------------------------------------------------- agents
STAGE_DURATION = Histogram(
    "jakartify_agent_stage_duration_seconds",
    "Time spent in each LangGraph agent node",
    ["stage"],
    buckets=_STAGE_BUCKETS,
)
STAGE_ERRORS = Counter(
    "jakartify_agent_stage_errors_total", "Agent nodes that raised an exception", ["stage"]
)

# ---------------------------------------------------------------------------- LLM
LLM_CALLS = Counter("jakartify_llm_calls_total", "LLM calls", ["provider", "agent", "result"])
LLM_TOKENS = Counter("jakartify_llm_tokens_total", "LLM tokens consumed", ["provider", "agent", "direction"])
LLM_LATENCY = Histogram(
    "jakartify_llm_call_duration_seconds",
    "LLM call latency, including provider retries",
    ["provider", "agent"],
    buckets=_LLM_BUCKETS,
)

# ---------------------------------------------------------------------------- sandbox + quality
SANDBOX_RUNS = Counter(
    "jakartify_sandbox_runs_total", "Build-and-test runs in the sandbox", ["sandbox", "status"]
)
SANDBOX_DURATION = Histogram(
    "jakartify_sandbox_run_duration_seconds",
    "Duration of one sandbox build-and-test run",
    ["sandbox"],
    buckets=_STAGE_BUCKETS,
)
REPAIR_ATTEMPTS = Histogram(
    "jakartify_repair_attempts",
    "Repair rounds used per job",
    ["provider"],
    buckets=(0, 1, 2, 3, 4, 5),
)
FINDINGS_BEFORE = Counter(
    "jakartify_legacy_findings_before_total", "Legacy patterns found before migration", ["provider"]
)
FINDINGS_AFTER = Counter(
    "jakartify_legacy_findings_after_total", "Legacy patterns left after migration", ["provider"]
)
FILES_CHANGED = Counter(
    "jakartify_files_changed_total", "Java files changed, by who changed them", ["provider", "by"]
)
ORIGINAL_TEST_CLASSES = Counter(
    "jakartify_original_test_classes_total",
    "Original test classes in verified jobs, and how many pass after migration",
    ["provider", "result"],
)


def set_build_info(sandbox: str, worker_threads: int) -> None:
    BUILD_INFO.info({"version": __version__, "sandbox": sandbox})
    WORKER_THREADS.set(worker_threads)


@contextmanager
def time_stage(stage: str) -> Iterator[None]:
    start = time.perf_counter()
    try:
        yield
    except Exception:
        STAGE_ERRORS.labels(stage).inc()
        raise
    finally:
        STAGE_DURATION.labels(stage).observe(time.perf_counter() - start)


def timed_node(stage: str, fn: Callable[[Any], dict[str, Any]]) -> Callable[[Any], dict[str, Any]]:
    """Wrap a LangGraph node so its duration is recorded under `stage`."""

    def node(state: Any) -> dict[str, Any]:
        with time_stage(stage):
            return fn(state)

    node.__name__ = getattr(fn, "__name__", stage)
    return node


def observe_report(provider: str, report: dict[str, Any]) -> None:
    """Turn a finished job's report into quality metrics."""
    REPAIR_ATTEMPTS.labels(provider).observe(int(report.get("repair_attempts") or 0))

    modern = report.get("modernization") or {}
    FINDINGS_BEFORE.labels(provider).inc(int(modern.get("total_before") or 0))
    FINDINGS_AFTER.labels(provider).inc(int(modern.get("total_after") or 0))

    files = report.get("files") or {}
    for by, key in (("rules", "changed_by_rules"), ("llm", "changed_by_llm"), ("repair", "repaired")):
        FILES_CHANGED.labels(provider, by).inc(int(files.get(key) or 0))

    tests = report.get("original_tests") or {}
    if tests.get("classes_passing") is not None:  # None when verification was skipped
        passing = int(tests["classes_passing"])
        ORIGINAL_TEST_CLASSES.labels(provider, "passing").inc(passing)
        ORIGINAL_TEST_CLASSES.labels(provider, "failing").inc(
            max(int(tests.get("classes") or 0) - passing, 0)
        )
