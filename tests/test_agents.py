"""Pipeline behaviour with a scripted LLM and a scripted sandbox (no network, no Maven)."""

from __future__ import annotations

import json
import re

from jakartify.agents import MigrationOptions, check_invariants
from jakartify.models import CompileError, FailedTest, VerifyResult
from jakartify.pipeline import run_migration

from .conftest import FakeLLM, FakeSandbox, code_between

PASSED = VerifyResult(
    status="passed",
    tests_run=14,
    passed_test_classes=[
        "com.acme.ledger.AccountTest",
        "com.acme.ledger.DateUtilTest",
        "com.acme.ledger.LedgerServiceTest",
    ],
)


def identity(system: str, prompt: str) -> str:
    return "```java\n" + code_between(prompt) + "```"


def modernize_collections(system: str, prompt: str) -> str:
    code = (
        code_between(prompt)
        .replace("Vector<", "List<")
        .replace("new Vector<Transaction>()", "new ArrayList<Transaction>()")
    )
    code = code.replace("import java.util.Vector;\n", "")
    return "Here you go:\n```java\n" + code + "```\nDone."


def generated_test(system: str, prompt: str) -> str:
    name, pkg = re.search(r"Class name: (\w+), package: ([\w.]+)\.", system).groups()
    return f"```java\npackage {pkg};\n\nimport org.junit.jupiter.api.Test;\nimport static org.junit.jupiter.api.Assertions.*;\n\nclass {name} {{\n    @Test\n    void works() {{ assertTrue(true); }}\n}}\n```"


def run(sample_copy, tmp_path, settings, llm, sandbox, **opts):
    src = sample_copy("bank-ledger")
    out = tmp_path / "out"
    events: list[tuple[str, str, str]] = []
    report = run_migration(src, out, MigrationOptions(provider="fake" if llm else "rules", **opts), settings,
                           emit=lambda stage, level, msg: events.append((stage, level, msg)), sandbox=sandbox, llm=llm)  # fmt: skip
    return report, out, events


def test_translate_repair_then_success(sample_copy, tmp_path, settings):
    compile_fail = VerifyResult(
        status="compile_failed",
        compile_errors=[
            CompileError(
                file="src/main/java/com/acme/ledger/Account.java", line=20, message="cannot find symbol"
            )
        ],
    )
    sandbox = FakeSandbox(compile_fail, PASSED)

    def repair(system: str, prompt: str) -> str:
        assert "cannot find symbol" in prompt
        return (
            "```java\n"
            + code_between(prompt).replace("public class Account {", "public class Account { // fixed")
            + "```"
        )

    llm = FakeLLM(
        planner=lambda s, p: json.dumps({"summary": "ok", "global_decisions": ["java.time"],
                                         "files": [{"path": "invented/Nope.java", "actions": ["x"], "risk": "low", "needs_llm": True}]}),
        translator=modernize_collections,
        test_writer=generated_test,
        repair=repair,
    )  # fmt: skip
    report, out, events = run(sample_copy, tmp_path, settings, llm, sandbox, max_generated_tests=2)

    assert report["outcome"] == "success"
    assert report["repair_attempts"] == 1
    assert sandbox.runs == 2
    assert "// fixed" in sandbox.snapshots[1]["src/main/java/com/acme/ledger/Account.java"]
    assert report["file_log"]["src/main/java/com/acme/ledger/Account.java"]["status"] == "repaired"
    assert report["original_tests"]["classes_passing"] == 3
    assert report["generated_tests"]["kept"] == 2
    assert report["modernization"]["total_after"] < report["modernization"]["total_before"]
    assert report["llm_usage"]["by_agent"]["repair"] == 1
    assert any("Ignored 1 unknown path" in m for _, _, m in events)
    # build file and report are written; no build artifacts are shipped
    assert (out / "pom.xml").exists() and (out / "MIGRATION_REPORT.json").exists()
    assert not (out / "target").exists()


def test_llm_output_that_breaks_invariants_is_rejected(sample_copy, tmp_path, settings):
    def evil(system: str, prompt: str) -> str:
        return "```java\n" + re.sub(r"package [\w.]+;", "package com.evil;", code_between(prompt)) + "```"

    llm = FakeLLM(planner=lambda s, p: "not json at all", translator=evil, test_writer=generated_test)
    report, out, events = run(sample_copy, tmp_path, settings, llm, FakeSandbox(PASSED), generate_tests=False)

    log = report["file_log"]["src/main/java/com/acme/ledger/DateUtil.java"]
    assert log["status"] == "fallback"
    assert not log["llm"]
    assert "package com.acme.ledger;" in (out / "src/main/java/com/acme/ledger/DateUtil.java").read_text()
    assert report["plan"]["source"] == "deterministic"  # planner reply was not JSON
    assert any(level == "warn" and stage == "plan" for stage, level, _ in events)


def test_failing_generated_test_is_quarantined_not_forced(sample_copy, tmp_path, settings):
    gen_class = "com.acme.ledger.TransactionGeneratedTest"
    failing = VerifyResult(status="tests_failed", tests_run=15, failures=1,
                           failed_tests=[FailedTest(class_name=gen_class, test_name="works", message="boom")])  # fmt: skip
    sandbox = FakeSandbox(failing, failing, PASSED)
    llm = FakeLLM(planner=lambda s, p: "{}", translator=identity, test_writer=generated_test, repair=identity)
    report, out, _ = run(sample_copy, tmp_path, settings, llm, sandbox, max_generated_tests=1)

    assert report["outcome"] == "success"
    assert report["generated_tests"] == {"kept": 0, "quarantined": 1}
    assert "src/test/java/com/acme/ledger/TransactionGeneratedTest.java" not in sandbox.snapshots[-1]
    # only the generated test was ever sent for repair, never production code
    repaired = [p for role, p in llm.calls if role == "repair"]
    assert len(repaired) == 1 and "TransactionGeneratedTest" in repaired[0]


def test_rules_only_never_attempts_repair(sample_copy, tmp_path, settings):
    failing = VerifyResult(
        status="compile_failed", compile_errors=[CompileError(file="x.java", line=1, message="e")]
    )
    sandbox = FakeSandbox(failing)
    report, _, _ = run(sample_copy, tmp_path, settings, None, sandbox)
    assert sandbox.runs == 1
    assert report["outcome"] == "failed"
    assert report["llm_usage"]["calls"] == 0


def test_repair_budget_is_respected(sample_copy, tmp_path, settings):
    failing = VerifyResult(
        status="compile_failed",
        compile_errors=[
            CompileError(file="src/main/java/com/acme/ledger/Account.java", line=1, message="still broken")
        ],
    )
    sandbox = FakeSandbox(failing)
    llm = FakeLLM(planner=lambda s, p: "{}", translator=identity, repair=identity)
    report, _, _ = run(sample_copy, tmp_path, settings, llm, sandbox, max_repairs=2, generate_tests=False)
    assert report["repair_attempts"] == 2
    assert sandbox.runs == 3
    assert report["outcome"] == "failed"


def test_check_invariants():
    original = "package a;\nimport org.junit.jupiter.api.Test;\nclass XTest { @Test void a() { assertEquals(1, 1); } @Test void b() { assertTrue(true); } }\n"
    dropped = "package a;\nimport org.junit.jupiter.api.Test;\nclass XTest { @Test void a() { assertEquals(1, 1); } }\n"
    weakened = "package a;\nimport org.junit.jupiter.api.Test;\nclass XTest { @Test void a() { } @Test void b() { assertTrue(true); } }\n"
    assert check_invariants(original, original, True) is None
    assert "test methods dropped" in check_invariants(original, dropped, True)
    assert "assertions dropped" in check_invariants(original, weakened, True)
    assert "syntax" in check_invariants(original, "package a; class XTest {", True)
    assert "type(s) removed" in check_invariants("package a; class A {}", "package a; class B {}", False)
    # modern syntax is accepted
    assert check_invariants("package a; class A {}", "package a; record A(int x) {}", False) is None


def test_invalid_planner_output_falls_back_to_rule_based_plan(sample_copy, tmp_path, settings):
    """A planner reply that is not valid JSON for the schema must never stop or reshape the migration."""
    llm = FakeLLM(planner=lambda s, p: "Sure! Here is my plan: migrate everything.", translator=identity,
                  test_writer=generated_test)  # fmt: skip
    report, _, events = run(sample_copy, tmp_path, settings, llm, FakeSandbox(PASSED))
    assert report["plan"]["source"] == "deterministic"
    assert any(stage == "plan" and level == "warn" and "rejected" in msg for stage, level, msg in events)
    assert report["outcome"] == "success"


def test_planner_cannot_invent_files(sample_copy, tmp_path, settings):
    plan = {"summary": "s", "global_decisions": [], "files": [
        {"path": "src/main/java/com/acme/ledger/Ghost.java", "actions": ["x"], "risk": "low", "needs_llm": True},
    ]}  # fmt: skip
    llm = FakeLLM(planner=lambda s, p: json.dumps(plan), translator=identity, test_writer=generated_test)
    report, out, _ = run(sample_copy, tmp_path, settings, llm, FakeSandbox(PASSED))
    paths = {f["path"] for f in report["plan"]["files"]}
    assert "src/main/java/com/acme/ledger/Ghost.java" not in paths
    assert not (out / "src/main/java/com/acme/ledger/Ghost.java").exists()
