"""Runtime settings, read once from environment variables.

Secrets (API keys) are only ever read from the environment and never logged or stored.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:  # fail fast on bad config instead of silently using a default
        raise ValueError(f"Environment variable {name} must be an integer, got {raw!r}") from exc


@dataclass(frozen=True)
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("JAKARTIFY_DATA_DIR", "data")).resolve())
    samples_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv("JAKARTIFY_SAMPLES_DIR", str(_REPO_ROOT / "samples"))
        ).resolve()
    )

    # LLM
    default_provider: str = field(default_factory=lambda: os.getenv("LLM_PROVIDER", "rules"))
    anthropic_model: str = field(default_factory=lambda: os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5"))
    openai_model: str = field(default_factory=lambda: os.getenv("OPENAI_MODEL", "gpt-4o"))
    openai_base_url: str | None = field(default_factory=lambda: os.getenv("OPENAI_BASE_URL") or None)

    # Target platform
    spring_boot_version: str = field(default_factory=lambda: os.getenv("SPRING_BOOT_VERSION", "3.5.0"))
    java_version: str = field(default_factory=lambda: os.getenv("TARGET_JAVA_VERSION", "21"))

    # Sandbox
    sandbox: str = field(default_factory=lambda: os.getenv("SANDBOX", "docker"))  # docker | local | none
    sandbox_image: str = field(
        default_factory=lambda: os.getenv("SANDBOX_IMAGE", "maven:3.9-eclipse-temurin-21")
    )
    sandbox_timeout_s: int = field(default_factory=lambda: _int("SANDBOX_TIMEOUT_S", 600))
    sandbox_memory: str = field(default_factory=lambda: os.getenv("SANDBOX_MEMORY", "1g"))

    # Limits (defence against huge or hostile uploads)
    max_upload_mb: int = field(default_factory=lambda: _int("MAX_UPLOAD_MB", 20))
    max_unpacked_mb: int = field(default_factory=lambda: _int("MAX_UNPACKED_MB", 100))
    max_files: int = field(default_factory=lambda: _int("MAX_FILES", 2000))
    max_java_file_kb: int = field(default_factory=lambda: _int("MAX_JAVA_FILE_KB", 200))
    max_repairs: int = field(default_factory=lambda: _int("MAX_REPAIRS", 3))
    worker_threads: int = field(default_factory=lambda: _int("WORKER_THREADS", 2))

    # Optional shared secret protecting job creation on a public deployment
    api_key: str | None = field(default_factory=lambda: os.getenv("APP_API_KEY") or None)

    # Observability: expose Prometheus metrics at GET /metrics
    metrics_enabled: bool = field(
        default_factory=lambda: (
            os.getenv("METRICS_ENABLED", "true").strip().lower() not in ("0", "false", "no")
        )
    )


def get_settings() -> Settings:
    return Settings()
