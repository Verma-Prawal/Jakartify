"""CLI tests: real pipeline in rules-only mode, plus the error paths a user can hit."""

from __future__ import annotations

import json

import pytest

from jakartify.cli import main

from .conftest import SAMPLES


@pytest.fixture(autouse=True)
def _offline(monkeypatch, tmp_path):
    monkeypatch.setenv("SANDBOX", "none")
    monkeypatch.setenv("JAKARTIFY_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


def test_analyze_prints_inventory_and_order(capsys):
    assert main(["analyze", str(SAMPLES / "bank-ledger")]) == 0
    analysis = json.loads(capsys.readouterr().out)
    assert analysis["order"], "migration order must not be empty"
    assert any(f["is_test"] for f in analysis["files"])


def test_migrate_rules_only_writes_project_and_report(tmp_path, capsys):
    out = tmp_path / "out"
    code = main(["migrate", str(SAMPLES / "order-routing"), "--provider", "rules", "--sandbox", "none",
                 "--out", str(out)])  # fmt: skip
    assert code == 0
    printed = capsys.readouterr().out
    summary = json.loads(
        printed[printed.index("\n{") : printed.index("\nMigrated project")]
    )  # after progress lines
    assert summary["outcome"] == "unverified"
    assert summary["modernization"]["total_after"] < summary["modernization"]["total_before"]
    assert (out / "pom.xml").exists() and (out / "MIGRATION_REPORT.json").exists()
    assert "log_tail" not in summary["build"]
    assert "[info] analyze:" in printed  # live progress is shown


def test_graph_prints_mermaid(capsys):
    assert main(["graph"]) == 0
    assert "analyze" in capsys.readouterr().out


def test_missing_pom_is_a_clear_error(tmp_path, capsys):
    assert main(["analyze", str(tmp_path)]) == 2
    assert "has no pom.xml" in capsys.readouterr().err


def test_source_must_be_a_directory(tmp_path, capsys):
    assert main(["analyze", str(tmp_path / "missing")]) == 2
    assert "is not a directory" in capsys.readouterr().err


def test_unconfigured_provider_fails_without_traceback(tmp_path, capsys):
    code = main(["migrate", str(SAMPLES / "order-routing"), "--provider", "anthropic", "--sandbox", "none",
                 "--out", str(tmp_path / "o")])  # fmt: skip
    assert code == 2
    assert "ANTHROPIC_API_KEY is not set" in capsys.readouterr().err


def test_max_repairs_is_bounded(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["migrate", str(SAMPLES / "order-routing"), "--max-repairs", "9"])
    assert exc.value.code == 2
    assert "between 0 and 5" in capsys.readouterr().err
