"""Background execution of migration jobs on a small thread pool."""

from __future__ import annotations

import logging
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from .. import metrics
from ..agents import MigrationOptions
from ..config import Settings
from ..ingest import IngestError, clone_repo, copy_sample, extract_zip, zip_directory
from ..llm.base import LLMError
from ..llm.factory import ProviderNotConfigured
from ..pipeline import run_migration
from .store import JobStore

log = logging.getLogger("jakartify.runner")


@dataclass
class JobSource:
    kind: str  # upload | sample | git
    value: str  # path to uploaded zip | sample name | git url


def job_dir(settings: Settings, job_id: str) -> Path:
    return settings.data_dir / "jobs" / job_id


class JobRunner:
    def __init__(self, settings: Settings, store: JobStore, run_fn=run_migration):
        self.settings = settings
        self.store = store
        self.run_fn = run_fn  # injectable for tests
        self.pool = ThreadPoolExecutor(max_workers=settings.worker_threads, thread_name_prefix="migration")

    def submit(self, job_id: str, source: JobSource, options: MigrationOptions):
        metrics.JOBS_QUEUED.inc()
        return self.pool.submit(self._run_measured, job_id, source, options)

    def _run_measured(self, job_id: str, source: JobSource, options: MigrationOptions) -> None:
        metrics.JOBS_QUEUED.dec()
        self._run(job_id, source, options)

    def shutdown(self) -> None:
        self.pool.shutdown(wait=False, cancel_futures=True)

    def _run(self, job_id: str, source: JobSource, options: MigrationOptions) -> None:
        base = job_dir(self.settings, job_id)
        emit = lambda stage, level, msg: self.store.add_event(job_id, stage, level, msg)  # noqa: E731
        self.store.set_status(job_id, "running")
        metrics.JOBS_RUNNING.inc()
        started = time.perf_counter()
        status, outcome = "failed", "error"
        try:
            emit("ingest", "info", f"Fetching source ({source.kind}) ...")
            src_dir = base / "source"
            if src_dir.exists():
                shutil.rmtree(src_dir)
            if source.kind == "upload":
                project = extract_zip(Path(source.value), src_dir, self.settings)
            elif source.kind == "sample":
                project = copy_sample(source.value, src_dir, self.settings)
            else:
                project = clone_repo(source.value, src_dir, self.settings)
            (base / "source_root").write_text(str(project), encoding="utf-8")

            report = self.run_fn(project, base / "output", options, self.settings, emit=emit)
            zip_directory(base / "output", base / "migrated.zip")
            self.store.save_file_changes(job_id, report.pop("file_log", {}))
            self.store.set_status(job_id, "completed", report=report)
            status, outcome = "completed", report.get("outcome", "unknown")
            metrics.observe_report(options.provider, report)
        except (IngestError, ProviderNotConfigured, LLMError, ValueError) as exc:
            emit("error", "error", str(exc))
            self.store.set_status(job_id, "failed", error=str(exc))
        except Exception as exc:  # unexpected: log the trace server-side, show a safe message
            log.exception("Job %s crashed", job_id)
            outcome = "crashed"
            emit("error", "error", f"Internal error: {type(exc).__name__}")
            self.store.set_status(job_id, "failed", error=f"Internal error: {type(exc).__name__}")
        finally:
            metrics.JOBS_RUNNING.dec()
            metrics.JOBS_FINISHED.labels(options.provider, status, outcome).inc()
            metrics.JOB_DURATION.labels(options.provider, outcome).observe(time.perf_counter() - started)
            upload = base / "upload.zip"
            if upload.exists():
                upload.unlink()
