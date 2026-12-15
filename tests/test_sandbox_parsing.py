import shutil
from pathlib import Path

from jakartify.sandbox import build_result, parse_compile_errors, parse_surefire_reports

from .conftest import FIXTURES

COMPILE_LOG = (FIXTURES / "maven_compile_error.log").read_text()


def test_parses_compile_errors_with_symbol_detail():
    errors = parse_compile_errors(COMPILE_LOG, Path("/irrelevant"))
    assert len(errors) == 2
    first = errors[0]
    assert first.file == "src/main/java/com/acme/ledger/Account.java"
    assert first.line == 42
    assert "cannot find symbol" in first.message
    assert "symbol:" in first.message


def test_build_result_compile_failed():
    r = build_result(COMPILE_LOG, Path("/irrelevant"), 1, 3.2)
    assert r.status == "compile_failed"


def test_surefire_reports(tmp_path: Path):
    reports = tmp_path / "target" / "surefire-reports"
    reports.mkdir(parents=True)
    for f in (FIXTURES / "surefire").glob("*.xml"):
        shutil.copy(f, reports / f.name)
    sf = parse_surefire_reports(tmp_path)
    assert sf["tests_run"] == 5
    assert sf["failures"] == 1
    assert sf["passed_classes"] == ["com.acme.ledger.DateUtilTest"]
    assert sf["failed_tests"][0].test_name == "transferMovesMoneyBetweenAccounts"

    r = build_result("[INFO] BUILD FAILURE", tmp_path, 1, 1.0)
    assert r.status == "tests_failed"
    assert r.tests_passed == 4


def test_timeout_is_an_error():
    r = build_result("partial log", Path("/x"), 124, 600, timed_out=True)
    assert r.status == "error"
    assert "timed out" in r.log_tail
