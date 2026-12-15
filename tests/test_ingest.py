import stat
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest

from jakartify.ingest import (
    IngestError,
    clone_repo,
    copy_sample,
    extract_zip,
    is_valid_git_url,
    list_samples,
)


def _zip(path: Path, entries: dict[str, str], symlink: str | None = None) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
        if symlink:
            info = zipfile.ZipInfo(symlink)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, "/etc/passwd")
    return path


def test_extracts_and_finds_nested_project_root(tmp_path, settings):
    z = _zip(
        tmp_path / "p.zip", {"myproj/pom.xml": "<project/>", "myproj/src/main/java/A.java": "class A {}"}
    )
    root = extract_zip(z, tmp_path / "x", settings)
    assert root.name == "myproj"
    assert (root / "src/main/java/A.java").exists()


@pytest.mark.parametrize("bad", ["../evil.txt", "/abs/evil.txt", "a/../../evil.txt", "C:/win.txt"])
def test_rejects_zip_slip(tmp_path, settings, bad):
    z = _zip(tmp_path / "p.zip", {"pom.xml": "<project/>", bad: "x"})
    with pytest.raises(IngestError, match="Unsafe path"):
        extract_zip(z, tmp_path / "x", settings)
    assert not (tmp_path / "evil.txt").exists()


def test_rejects_symlinks(tmp_path, settings):
    z = _zip(tmp_path / "p.zip", {"pom.xml": "<project/>"}, symlink="link")
    with pytest.raises(IngestError, match="Symbolic links"):
        extract_zip(z, tmp_path / "x", settings)


def test_rejects_zip_bombs(tmp_path, settings):
    small = replace(settings, max_unpacked_mb=1)
    z = _zip(tmp_path / "p.zip", {"pom.xml": "<project/>", "big.txt": "0" * (2 * 1024 * 1024)})
    with pytest.raises(IngestError, match="exceeds"):
        extract_zip(z, tmp_path / "x", small)


def test_rejects_non_zip_and_missing_pom(tmp_path, settings):
    junk = tmp_path / "junk.zip"
    junk.write_text("not a zip")
    with pytest.raises(IngestError, match="not a valid"):
        extract_zip(junk, tmp_path / "x", settings)
    z = _zip(tmp_path / "p.zip", {"README.md": "hi"})
    with pytest.raises(IngestError, match="No pom.xml"):
        extract_zip(z, tmp_path / "y", settings)


def test_git_url_allowlist(tmp_path, settings):
    assert is_valid_git_url("https://github.com/spring-projects/spring-petclinic")
    assert is_valid_git_url("https://gitlab.com/group/repo.git")
    for bad in [
        "http://github.com/a/b",
        "https://evil.com/a/b",
        "https://github.com/a/b;rm -rf",
        "file:///etc",
        "https://github.com/a",
    ]:
        assert not is_valid_git_url(bad)
        with pytest.raises(IngestError):
            clone_repo(bad, tmp_path / "c", settings)


def test_samples(tmp_path, settings):
    names = {s["name"] for s in list_samples(settings)}
    assert {"bank-ledger", "inventory-service", "order-routing"} <= names
    dest = copy_sample("bank-ledger", tmp_path / "s", settings)
    assert (dest / "pom.xml").exists() and not (dest / "SAMPLE.md").exists()
    with pytest.raises(IngestError):
        copy_sample("../../etc", tmp_path / "t", settings)
