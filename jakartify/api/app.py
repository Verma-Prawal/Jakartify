"""HTTP API and static web UI.

Run locally:  uvicorn jakartify.api.app:app --reload
"""

from __future__ import annotations

import difflib
import hmac
import logging
import shutil
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from .. import __version__, metrics
from ..agents import MigrationOptions
from ..config import Settings, get_settings
from ..ingest import is_valid_git_url, list_samples
from ..llm.factory import PROVIDERS, available_providers
from .runner import JobRunner, JobSource, job_dir
from .schemas import Event, FileChange, FileDiff, JobCreated, JobDetail, JobSummary, ProviderInfo, SampleInfo
from .store import JobStore

WEB_DIR = Path(__file__).resolve().parents[2] / "web"
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def create_app(settings: Settings | None = None, runner_factory=None) -> FastAPI:
    settings = settings or get_settings()
    store = JobStore(settings.data_dir / "jakartify.db")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        n = store.fail_unfinished("Server restarted before the job finished.")
        if n:
            logging.getLogger("jakartify").warning("Marked %d interrupted job(s) as failed", n)
        yield
        app.state.runner.shutdown()

    app = FastAPI(title="Jakartify", version=__version__, lifespan=lifespan,
                  description="Agentic migration of legacy Java 8 Maven projects to Spring Boot 3.")  # fmt: skip
    app.state.settings = settings
    app.state.store = store
    app.state.runner = runner_factory(settings, store) if runner_factory else JobRunner(settings, store)
    metrics.set_build_info(settings.sandbox, settings.worker_threads)

    @app.middleware("http")
    async def http_metrics(request: Request, call_next):
        # Label by route template (/api/jobs/{job_id}), never the raw path, to keep cardinality bounded.
        method = request.method
        metrics.HTTP_IN_FLIGHT.inc()
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            metrics.HTTP_IN_FLIGHT.dec()
            path = getattr(request.scope.get("route"), "path", None)
            if not path or path == "/":
                # No API route matched: the static web UI mount, or an unknown /api path
                path = "unmatched" if request.url.path.startswith("/api") else "/static"
            if path != "/metrics":  # Prometheus scrapes every few seconds; keep it out of the traffic panels
                metrics.HTTP_REQUESTS.labels(method, path, str(status)).inc()
                metrics.HTTP_LATENCY.labels(method, path).observe(time.perf_counter() - start)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; connect-src 'self'"
        )
        if not request.url.path.startswith("/api") and "cache-control" not in response.headers:
            # UI assets: revalidate with the ETag on every load, so a new release is never hidden by a stale cache.
            response.headers["Cache-Control"] = "no-cache"
        return response

    def check_api_key(provider: str, x_api_key: str | None) -> None:
        """LLM providers cost money: when APP_API_KEY is set they need it. The free rules baseline stays open."""
        if settings.api_key and provider != "rules":
            if not (x_api_key and hmac.compare_digest(x_api_key, settings.api_key)):
                raise HTTPException(
                    status_code=401, detail="This provider requires a valid X-API-Key header."
                )

    def get_job_or_404(job_id: str) -> dict:
        try:
            uuid.UUID(job_id)
        except ValueError:
            raise HTTPException(status_code=404, detail="Job not found.") from None
        job = store.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found.")
        return job

    # ------------------------------------------------------------------ meta
    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "version": __version__, "sandbox": settings.sandbox}

    if settings.metrics_enabled:

        @app.get("/metrics", include_in_schema=False)
        def prometheus_metrics() -> Response:
            return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/api/samples", response_model=list[SampleInfo])
    def samples() -> list[dict]:
        return list_samples(settings)

    @app.get("/api/providers", response_model=list[ProviderInfo])
    def providers() -> list[dict]:
        return available_providers()

    # ------------------------------------------------------------------ jobs
    @app.post("/api/jobs", response_model=JobCreated, status_code=202)
    async def create_job(
        file: UploadFile | None = File(default=None),
        sample: str | None = Form(default=None),
        git_url: str | None = Form(default=None),
        provider: str = Form(default="rules"),
        max_repairs: int = Form(default=3),
        generate_tests: bool = Form(default=True),
        x_api_key: str | None = Header(default=None),
    ) -> dict:
        has_file = file is not None and bool(file.filename)
        sample = (sample or "").strip() or None
        git_url = (git_url or "").strip() or None
        if sum([has_file, sample is not None, git_url is not None]) != 1:
            raise HTTPException(
                422, "Please provide exactly one source: a .zip upload, a sample, or a Git URL."
            )
        if provider not in PROVIDERS:
            raise HTTPException(422, f"Unknown provider {provider!r}.")
        check_api_key(provider, x_api_key)
        if not next(p for p in available_providers() if p["id"] == provider)["available"]:
            raise HTTPException(
                422, f"Provider {provider!r} is not configured on this server (missing API key)."
            )
        if not 0 <= max_repairs <= 5:
            raise HTTPException(422, "max_repairs must be between 0 and 5.")

        if has_file and not file.filename.lower().endswith(".zip"):  # type: ignore[union-attr]
            raise HTTPException(422, "Upload must be a .zip of a Maven project.")
        if sample and sample not in {s["name"] for s in list_samples(settings)}:
            raise HTTPException(422, f"Unknown sample {sample!r}.")
        if git_url and not is_valid_git_url(git_url):
            raise HTTPException(
                422,
                "Only public https://github.com/<owner>/<repo> or https://gitlab.com/<owner>/<repo> URLs are accepted.",
            )

        job_id = str(uuid.uuid4())
        base = job_dir(settings, job_id)
        base.mkdir(parents=True)
        if has_file:
            assert file is not None
            limit, size = settings.max_upload_mb * 1024 * 1024, 0
            dest = base / "upload.zip"
            with open(dest, "wb") as out:
                while chunk := await file.read(1024 * 1024):
                    size += len(chunk)
                    if size > limit:
                        out.close()
                        shutil.rmtree(base, ignore_errors=True)
                        raise HTTPException(413, f"Upload exceeds {settings.max_upload_mb} MB.")
                    out.write(chunk)
            source = JobSource("upload", str(dest))
            name = Path(file.filename).name[:200]
        elif sample:
            source, name = JobSource("sample", sample), sample
        else:
            source, name = JobSource("git", git_url), git_url

        options = MigrationOptions(provider=provider, max_repairs=max_repairs, generate_tests=generate_tests)
        store.create_job(job_id, source.kind, name, provider, asdict(options))
        metrics.JOBS_SUBMITTED.labels(provider, source.kind).inc()
        app.state.runner.submit(job_id, source, options)
        return {"id": job_id, "status": "queued"}

    @app.get("/api/jobs", response_model=list[JobSummary])
    def list_jobs(limit: int = Query(default=30, ge=1, le=200)) -> list[dict]:
        return store.list_jobs(limit)

    @app.get("/api/jobs/{job_id}", response_model=JobDetail)
    def get_job(job_id: str) -> dict:
        job = get_job_or_404(job_id)
        job["outcome"] = job["report"]["outcome"] if job.get("report") else None
        return job

    @app.get("/api/jobs/{job_id}/events", response_model=list[Event])
    def job_events(job_id: str, after: int = Query(default=0, ge=0)) -> list[dict]:
        get_job_or_404(job_id)
        return store.events(job_id, after)

    @app.get("/api/jobs/{job_id}/files", response_model=list[FileChange])
    def job_files(job_id: str) -> list[dict]:
        get_job_or_404(job_id)
        return store.file_changes(job_id)

    @app.get("/api/jobs/{job_id}/diff", response_model=FileDiff)
    def job_diff(job_id: str, path: str = Query(..., max_length=500)) -> dict:
        get_job_or_404(job_id)
        known = {f["path"] for f in store.file_changes(job_id)}
        if path not in known:  # only paths we produced; blocks traversal like ../../etc/passwd
            raise HTTPException(404, "File not part of this migration.")
        base = job_dir(settings, job_id)
        root_file = base / "source_root"
        src_root = Path(root_file.read_text(encoding="utf-8")) if root_file.exists() else base / "source"
        original = _read(src_root / path)
        migrated = _read(base / "output" / path)
        diff = "".join(
            difflib.unified_diff(
                (original or "").splitlines(keepends=True),
                (migrated or "").splitlines(keepends=True),
                fromfile=f"before/{path}",
                tofile=f"after/{path}",
                n=3,
            )
        )
        return {"path": path, "original": original, "migrated": migrated, "diff": diff}

    @app.get("/api/jobs/{job_id}/download")
    def download(job_id: str) -> FileResponse:
        job = get_job_or_404(job_id)
        archive = job_dir(settings, job_id) / "migrated.zip"
        if job["status"] != "completed" or not archive.exists():
            raise HTTPException(409, "The migration has not completed yet.")
        name = f"{Path(job['source_name']).stem or 'project'}-springboot3.zip".replace('"', "")
        return FileResponse(archive, media_type="application/zip", filename=name)

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        # Same JSON shape as every other error; the trace stays in the server log, never in the response.
        logging.getLogger("jakartify.api").exception(
            "Unhandled error on %s %s", request.method, request.url.path
        )
        return JSONResponse(status_code=500, content={"detail": "Internal server error."})

    if WEB_DIR.is_dir():
        app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except (FileNotFoundError, IsADirectoryError):
        return None


def __getattr__(name: str):
    """Lazy `app` so importing this module (e.g. in tests) has no side effects; uvicorn resolves it on demand."""
    if name == "app":
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)
