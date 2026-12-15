"""Bringing a project into the workspace safely: zip upload, bundled sample, or public Git URL."""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import zipfile
from pathlib import Path, PurePosixPath

from .config import Settings


class IngestError(ValueError):
    """A user-facing problem with the submitted source."""


_GIT_URL = re.compile(r"^https://(github\.com|gitlab\.com)/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?(\.git)?/?$")
_SAMPLE_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


def _project_root(extracted: Path) -> Path:
    """Zips often wrap the project in one top-level folder; descend to where pom.xml is."""
    if (extracted / "pom.xml").exists():
        return extracted
    poms = sorted(extracted.rglob("pom.xml"), key=lambda p: len(p.parts))
    if not poms:
        raise IngestError("No pom.xml found in the upload. Only Maven projects are supported.")
    return poms[0].parent


def extract_zip(zip_path: Path, dest: Path, settings: Settings) -> Path:
    """Extract with protection against zip-slip, symlinks and zip bombs."""
    if not zipfile.is_zipfile(zip_path):
        raise IngestError("The upload is not a valid .zip file.")
    dest.mkdir(parents=True, exist_ok=True)
    max_total = settings.max_unpacked_mb * 1024 * 1024
    with zipfile.ZipFile(zip_path) as zf:
        members = zf.infolist()
        if len(members) > settings.max_files * 2:
            raise IngestError(f"Too many entries in the zip (limit {settings.max_files * 2}).")
        total = 0
        for m in members:
            name = m.filename
            pure = PurePosixPath(name)
            if name.startswith(("/", "\\")) or ".." in pure.parts or re.match(r"^[A-Za-z]:", name):
                raise IngestError(f"Unsafe path in zip: {name!r}")
            if stat.S_ISLNK(m.external_attr >> 16):
                raise IngestError(f"Symbolic links are not allowed in the zip: {name!r}")
            total += m.file_size
            if total > max_total:
                raise IngestError(f"Unpacked size exceeds {settings.max_unpacked_mb} MB.")
        for m in members:
            target = (dest / m.filename).resolve()
            if not str(target).startswith(str(dest.resolve()) + os.sep) and target != dest.resolve():
                raise IngestError(f"Unsafe path in zip: {m.filename!r}")
            if m.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(m) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out, length=1024 * 1024)
    return _project_root(dest)


def list_samples(settings: Settings) -> list[dict[str, str]]:
    out = []
    if settings.samples_dir.is_dir():
        for d in sorted(settings.samples_dir.iterdir()):
            if (d / "pom.xml").exists():
                desc_file = d / "SAMPLE.md"
                desc = (
                    desc_file.read_text(encoding="utf-8").strip().splitlines()[0]
                    if desc_file.exists()
                    else ""
                )
                out.append({"name": d.name, "description": desc.lstrip("# ").strip()})
    return out


def copy_sample(name: str, dest: Path, settings: Settings) -> Path:
    if not _SAMPLE_NAME.match(name):
        raise IngestError("Invalid sample name.")
    src = (settings.samples_dir / name).resolve()
    if src.parent != settings.samples_dir.resolve() or not (src / "pom.xml").exists():
        raise IngestError(f"Unknown sample {name!r}.")
    shutil.copytree(src, dest, ignore=shutil.ignore_patterns("target", ".git", "SAMPLE.md"))
    return dest


def is_valid_git_url(url: str) -> bool:
    return bool(_GIT_URL.match(url.strip()))


def clone_repo(url: str, dest: Path, settings: Settings, ref: str | None = None) -> Path:
    url = url.strip()
    if not _GIT_URL.match(url):
        raise IngestError(
            "Only public https://github.com/<owner>/<repo> or https://gitlab.com/<owner>/<repo> URLs are accepted."
        )
    if ref is not None and not re.match(r"^[A-Za-z0-9._/-]{1,100}$", ref):
        raise IngestError("Invalid git ref.")
    cmd = ["git", "clone", "--depth", "1", "--no-tags", "--single-branch"]
    if ref:
        cmd += ["--branch", ref]
    cmd += ["--", url, str(dest)]
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1"}
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, env=env)  # noqa: S603
    except subprocess.TimeoutExpired as exc:
        raise IngestError("git clone timed out after 120 s.") from exc
    except FileNotFoundError as exc:
        raise IngestError("git is not installed on the server.") from exc
    if proc.returncode != 0:
        raise IngestError(f"git clone failed: {proc.stderr.strip()[-300:]}")
    shutil.rmtree(dest / ".git", ignore_errors=True)
    size = sum(f.stat().st_size for f in dest.rglob("*") if f.is_file())
    if size > settings.max_unpacked_mb * 1024 * 1024:
        raise IngestError(f"Repository exceeds {settings.max_unpacked_mb} MB.")
    return _project_root(dest)


def zip_directory(src: Path, zip_path: Path) -> Path:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(src.rglob("*")):
            if f.is_file() and "target" not in f.relative_to(src).parts:
                zf.write(f, f.relative_to(src).as_posix())
    return zip_path
