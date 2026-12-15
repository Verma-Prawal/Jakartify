"""The agents (LangGraph nodes) of the migration pipeline.

    analyze -> plan -> scaffold -> translate -> write_tests -> verify --(fail)--> repair --> verify
                                                                      \\--(pass / budget spent)--> report

Every LLM output is treated as untrusted: it is parsed, checked against invariants
(syntax, package, type names, test preservation) and rejected if it breaks them,
in which case the deterministic result is kept and the reason is reported.
"""

from __future__ import annotations

import re
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypedDict

from pydantic import ValidationError

from . import metrics, prompts
from .analyzer import Analysis, analyze_project, count_findings, find_patterns
from .config import Settings
from .java_syntax import outline
from .llm.base import LLMClient, LLMError, UsageMeter, extract_code, extract_json
from .models import FilePlan, JavaFile, MigrationPlan, VerifyResult
from .rules import apply_rules
from .sandbox import Sandbox
from .scaffold import application_class, base_package, build_pom, detect_features

EmitFn = Callable[[str, str, str], None]  # (stage, level, message)

_TEST_ANNOT = re.compile(r"@(Test|ParameterizedTest|RepeatedTest)\b")
_ASSERTION = re.compile(r"\b(assert\w*|fail|verify)\s*\(")


@dataclass
class MigrationOptions:
    provider: str = "rules"
    max_repairs: int = 3
    generate_tests: bool = True
    max_generated_tests: int = 5
    max_llm_files: int = 60  # hard cost ceiling per job


class MigrationState(TypedDict, total=False):
    source_dir: str
    output_dir: str
    analysis: dict[str, Any]
    plan: dict[str, Any]
    original: dict[str, str]  # path -> original Java source
    files: dict[str, str]  # path -> current Java source (main + tests + generated)
    file_log: dict[str, dict[str, Any]]  # path -> what happened to it
    generated_tests: list[str]
    quarantined_tests: list[str]
    repair_counts: dict[str, int]
    verify: dict[str, Any]
    history: list[dict[str, Any]]
    attempts: int
    stuck: bool
    report: dict[str, Any]
    started_at: float


@dataclass
class Deps:
    settings: Settings
    sandbox: Sandbox
    llm: LLMClient | None
    options: MigrationOptions
    emit: EmitFn
    meter: UsageMeter = field(default_factory=UsageMeter)


# ----------------------------------------------------------------------------- helpers


def test_signature(code: str) -> tuple[int, int]:
    return len(_TEST_ANNOT.findall(code)), len(_ASSERTION.findall(code))


def check_invariants(
    original: str, candidate: str, is_test: bool, expected_types: list[str] | None = None
) -> str | None:
    """Return a reason string if `candidate` is not an acceptable replacement for `original`."""
    o_new = outline(candidate)
    if not o_new.ok:
        return f"syntax errors near line(s) {o_new.error_lines[:5]}"
    o_old = outline(original)
    if o_new.package != o_old.package:
        return f"package changed from {o_old.package!r} to {o_new.package!r}"
    missing = set(expected_types if expected_types is not None else o_old.types) - set(o_new.types)
    if missing:
        return f"top-level type(s) removed or renamed: {sorted(missing)}"
    if is_test:
        tests_old, asserts_old = test_signature(original)
        tests_new, asserts_new = test_signature(candidate)
        if tests_new < tests_old:
            return f"test methods dropped ({tests_old} -> {tests_new})"
        if asserts_new < asserts_old:
            return f"assertions dropped ({asserts_old} -> {asserts_new})"
    return None


def _fmt_findings(jf: JavaFile | None) -> str:
    if jf is None or not jf.findings:
        return "(none)"
    return "\n".join(f"- line {f.line}: {f.category.value}: {f.snippet}" for f in jf.findings[:25])


def _context(paths: list[str], files: dict[str, str], per_file: int = 6000, total: int = 18000) -> str:
    out, used = [], 0
    for p in paths:
        code = files.get(p)
        if code is None:
            continue
        snippet = code[:per_file] + ("\n// ... truncated" if len(code) > per_file else "")
        if used + len(snippet) > total:
            break
        out.append(f"--- {p}\n```java\n{snippet}\n```")
        used += len(snippet)
    return "\n".join(out) if out else "(none)"


# ----------------------------------------------------------------------------- agents


class MigrationAgents:
    def __init__(self, deps: Deps):
        self.d = deps
        self._analysis: Analysis | None = None

    # ---- shared LLM call with metering
    def _ask(self, agent: str, system: str, prompt: str, max_tokens: int = 8000) -> str:
        assert self.d.llm is not None
        provider = self.d.options.provider
        start = time.perf_counter()
        try:
            resp = self.d.llm.complete(system, prompt, max_tokens=max_tokens)
        except Exception:
            metrics.LLM_CALLS.labels(provider, agent, "error").inc()
            raise
        finally:
            metrics.LLM_LATENCY.labels(provider, agent).observe(time.perf_counter() - start)
        metrics.LLM_CALLS.labels(provider, agent, "ok").inc()
        metrics.LLM_TOKENS.labels(provider, agent, "input").inc(resp.input_tokens)
        metrics.LLM_TOKENS.labels(provider, agent, "output").inc(resp.output_tokens)
        self.d.meter.record(agent, resp)
        return resp.text

    @property
    def analysis(self) -> Analysis:
        assert self._analysis is not None, "analyze must run first"
        return self._analysis

    # ------------------------------------------------------------------ analyze
    def analyze(self, state: MigrationState) -> dict[str, Any]:
        src = Path(state["source_dir"])
        self.d.emit("analyze", "info", "Scanning project files ...")
        a = analyze_project(src, self.d.settings.max_java_file_kb)
        self._analysis = a
        if a.build_system != "maven":
            raise ValueError("No pom.xml found at the project root. Only Maven projects are supported.")
        if not a.files:
            raise ValueError("No Java source files found.")
        original = {f.path: (src / f.path).read_text(encoding="utf-8", errors="replace") for f in a.files}
        counts = a.pattern_counts()
        n_tests = sum(1 for f in a.files if f.is_test)
        self.d.emit(
            "analyze", "info",
            f"{len(a.files)} Java files ({n_tests} tests), {sum(counts.values())} legacy findings: "
            + (", ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "none")
            + (" | dependency cycle detected, using stable order" if a.cycles else ""),
        )  # fmt: skip
        bad = [f.path for f in a.files if not f.parse_ok]
        if bad:
            self.d.emit("analyze", "warn", f"{len(bad)} file(s) did not parse cleanly: {bad[:5]}")
        return {"analysis": a.to_dict(), "original": original, "files": dict(original), "file_log": {}}

    # ------------------------------------------------------------------ plan
    def deterministic_plan(self) -> MigrationPlan:
        files = []
        for jf in self.analysis.files:
            judgement = [f for f in jf.findings if not f.rule_fixable]
            actions = sorted({f.advice for f in judgement})
            risk = "high" if len(judgement) > 5 else "medium" if judgement else "low"
            files.append(FilePlan(path=jf.path, actions=actions, risk=risk, needs_llm=bool(judgement)))
        return MigrationPlan(
            summary="Rule-based plan from static analysis.",
            global_decisions=[
                f"Target Spring Boot {self.d.settings.spring_boot_version} on Java {self.d.settings.java_version}",
                "Build file generated from template; dependency versions managed by Spring Boot",
                "Original tests are the specification; generated tests are advisory",
            ],
            files=files,
            source="deterministic",
        )

    def plan(self, state: MigrationState) -> dict[str, Any]:
        base = self.deterministic_plan()
        if self.d.llm is None:
            self.d.emit(
                "plan",
                "info",
                f"Rules-only plan: {sum(f.needs_llm for f in base.files)} files need judgement work (skipped without an LLM).",
            )
            return {"plan": base.model_dump()}

        a = self.analysis
        report_lines = []
        for path in a.order:
            jf = a.file(path)
            if jf is None:
                continue
            cats = sorted({f.category.value for f in jf.findings})
            report_lines.append(
                f"- {path} ({'test' if jf.is_test else 'main'}, {jf.loc} loc) deps={jf.depends_on} findings={cats}"
            )
        system = prompts.PLANNER_SYSTEM.format(java_version=self.d.settings.java_version)
        user = prompts.PLANNER_USER.format(
            artifact=a.maven.artifact_id,
            java_from=a.maven.java_version or "8",
            file_report="\n".join(report_lines),
        )
        try:
            raw = extract_json(self._ask("planner", system, user, max_tokens=6000))
            llm_plan = MigrationPlan.model_validate(raw)
        except (LLMError, ValueError, ValidationError) as exc:
            self.d.emit(
                "plan", "warn", f"Planner output rejected ({type(exc).__name__}); using rule-based plan."
            )
            return {"plan": base.model_dump()}

        # Merge: trust the LLM's judgement on actions/risk, but never let it drop or invent files.
        known = {f.path for f in base.files}
        merged = []
        for fp in base.files:
            lp = llm_plan.for_path(fp.path)
            if lp is not None:
                needs = lp.needs_llm or fp.needs_llm  # static findings always force a look
                merged.append(
                    FilePlan(path=fp.path, actions=lp.actions or fp.actions, risk=lp.risk, needs_llm=needs)
                )
            else:
                merged.append(fp)
        invented = [f.path for f in llm_plan.files if f.path not in known]
        plan = MigrationPlan(
            summary=llm_plan.summary[:2000],
            global_decisions=llm_plan.global_decisions[:20],
            files=merged,
            source="llm",
        )
        self.d.emit("plan", "info", f"LLM plan: {sum(f.needs_llm for f in merged)} files need judgement work."
                    + (f" Ignored {len(invented)} unknown path(s)." if invented else ""))  # fmt: skip
        return {"plan": plan.model_dump()}

    # ------------------------------------------------------------------ scaffold
    def scaffold(self, state: MigrationState) -> dict[str, Any]:
        src, out = Path(state["source_dir"]), Path(state["output_dir"])
        out.mkdir(parents=True, exist_ok=True)
        for rel in self.analysis.other_files:
            target = out / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src / rel, target)
        files = dict(state["files"])
        log = dict(state.get("file_log", {}))
        has_boot_app = any("@SpringBootApplication" in c for c in files.values())
        if not has_boot_app:
            main_pkgs = [f.package for f in self.analysis.files if not f.is_test]
            pkg = base_package(main_pkgs)
            path = "src/main/java/" + (pkg.replace(".", "/") + "/" if pkg else "") + "Application.java"
            if path not in files:
                files[path] = application_class(pkg)
                log[path] = {
                    "kind": "main",
                    "status": "added",
                    "rules": [],
                    "llm": False,
                    "notes": ["Spring Boot entry point"],
                }
        self.d.emit(
            "scaffold",
            "info",
            f"Copied {len(self.analysis.other_files)} resource file(s); Spring Boot entry point {'kept' if has_boot_app else 'added'}.",
        )
        return {"files": files, "file_log": log}

    # ------------------------------------------------------------------ translate
    def translate(self, state: MigrationState) -> dict[str, Any]:
        plan = MigrationPlan.model_validate(state["plan"])
        files = dict(state["files"])
        log = dict(state.get("file_log", {}))
        original = state["original"]
        llm_budget = self.d.options.max_llm_files
        a = self.analysis

        for i, path in enumerate(a.order, start=1):
            jf = a.file(path)
            if jf is None:
                continue
            entry: dict[str, Any] = {
                "kind": "test" if jf.is_test else "main",
                "status": "unchanged",
                "rules": [],
                "llm": False,
                "notes": [],
            }
            rr = apply_rules(original[path])
            code = original[path]
            if rr.changed:
                reason = check_invariants(original[path], rr.code, jf.is_test)
                if reason is None:
                    code = rr.code
                    entry["rules"] = rr.applied
                    entry["status"] = "migrated"
                else:  # should not happen; protects against a rule bug corrupting a file
                    entry["notes"].append(f"rule output rejected: {reason}")
            entry["notes"].extend(rr.unhandled)

            fp = plan.for_path(path)
            wants_llm = (fp is not None and fp.needs_llm) or bool(rr.unhandled)
            if wants_llm and self.d.llm is not None:
                if llm_budget <= 0:
                    entry["notes"].append("LLM budget for this job exhausted; rules output kept")
                else:
                    llm_budget -= 1
                    self.d.emit("translate", "info", f"[{i}/{len(a.order)}] {path}: translating with LLM")
                    code, entry = self._llm_translate(path, jf, fp, code, files, entry)
            files[path] = code
            log[path] = entry

        n_llm = sum(1 for e in log.values() if e.get("llm"))
        n_rules = sum(1 for e in log.values() if e.get("rules"))
        self.d.emit(
            "translate",
            "info",
            f"Translated {len(a.order)} files: {n_rules} changed by rules, {n_llm} by the LLM.",
        )
        return {"files": files, "file_log": log}

    def _llm_translate(self, path: str, jf: JavaFile, fp: FilePlan | None, code: str, files: dict[str, str],
                       entry: dict[str, Any]) -> tuple[str, dict[str, Any]]:  # fmt: skip
        s = self.d.settings
        system = prompts.TRANSLATOR_SYSTEM.format(
            boot_version=s.spring_boot_version, java_version=s.java_version
        )
        context_paths = list(jf.depends_on)
        if jf.is_test:  # tests need the migrated class under test
            for t in jf.types:
                stem = re.sub(r"(Tests?|IT)$", "", t)
                context_paths += [p for p in files if p.endswith(f"/{stem}.java") and p not in context_paths]
        user = prompts.TRANSLATOR_USER.format(
            path=path,
            actions="\n".join(f"- {a}" for a in (fp.actions if fp else []))
            or "- (modernize detected patterns)",
            findings=_fmt_findings(jf),
            context=_context(context_paths, files),
            code=code,
        )
        feedback = ""
        for attempt in range(2):
            try:
                reply = self._ask("translator", system, user + feedback)
            except LLMError as exc:
                entry["notes"].append(f"LLM error: {exc}")
                entry["status"] = "fallback"
                return code, entry
            candidate = extract_code(reply)
            reason = check_invariants(code, candidate, jf.is_test, expected_types=jf.types)
            if reason is None:
                entry.update(status="migrated", llm=True)
                return candidate, entry
            feedback = f"\n\nYour previous answer was rejected: {reason}. Fix this and return the full file."
            self.d.emit(
                "translate", "warn", f"{path}: LLM output rejected ({reason}); attempt {attempt + 1}/2"
            )
        entry["status"] = "fallback"
        entry["notes"].append("LLM output rejected twice; rules output kept")
        return code, entry

    # ------------------------------------------------------------------ write_tests
    def write_tests(self, state: MigrationState) -> dict[str, Any]:
        if self.d.llm is None or not self.d.options.generate_tests:
            self.d.emit(
                "tests",
                "info",
                "Test generation skipped" + (" (no LLM)." if self.d.llm is None else " (disabled)."),
            )
            return {"generated_tests": []}
        files = dict(state["files"])
        log = dict(state["file_log"])
        a = self.analysis
        existing_tests = {t for f in a.files if f.is_test for t in f.types}
        candidates = []
        for jf in a.files:
            if jf.is_test or not jf.types:
                continue
            code = files.get(jf.path, "")
            name = jf.types[0]
            if f"{name}Test" in existing_tests or f"{name}Tests" in existing_tests:
                continue
            if re.search(rf"\b(interface|enum|@interface)\s+{name}\b", code) or "abstract class" in code:
                continue
            candidates.append((len(jf.findings), jf))
        candidates.sort(key=lambda x: (-x[0], x[1].path))  # riskiest (most legacy findings) first

        generated: list[str] = []
        s = self.d.settings
        for _, jf in candidates[: self.d.options.max_generated_tests]:
            name = jf.types[0]
            test_class = f"{name}GeneratedTest"
            test_path = (
                jf.path.replace("src/main/java/", "src/test/java/", 1).rsplit("/", 1)[0]
                + f"/{test_class}.java"
            )
            system = prompts.TEST_WRITER_SYSTEM.format(
                boot_version=s.spring_boot_version,
                java_version=s.java_version,
                test_class=test_class,
                package=jf.package,
            )
            user = prompts.TEST_WRITER_USER.format(
                path=jf.path, code=files[jf.path], context=_context(jf.depends_on, files, total=8000)
            )
            try:
                candidate = extract_code(self._ask("test_writer", system, user, max_tokens=6000))
            except LLMError as exc:
                self.d.emit("tests", "warn", f"{test_class}: LLM error, skipped ({exc})")
                continue
            o = outline(candidate)
            if (
                not o.ok
                or test_class not in o.types
                or o.package != jf.package
                or "@SpringBootTest" in candidate
            ):
                self.d.emit("tests", "warn", f"{test_class}: generated test rejected by checks, skipped")
                continue
            files[test_path] = candidate
            log[test_path] = {
                "kind": "generated_test",
                "status": "added",
                "rules": [],
                "llm": True,
                "notes": [f"tests {jf.path}"],
            }
            generated.append(test_path)
        self.d.emit("tests", "info", f"Generated {len(generated)} new test class(es) for untested code.")
        return {"files": files, "file_log": log, "generated_tests": generated}

    # ------------------------------------------------------------------ verify
    def write_project(self, state: MigrationState) -> Path:
        out = Path(state["output_dir"])
        files = state["files"]
        for old in list(out.rglob("*.java")):
            rel = old.relative_to(out).as_posix()
            if rel not in files:
                old.unlink()
        for rel, code in files.items():
            target = out / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(code, encoding="utf-8")
        features = detect_features(files)
        s = self.d.settings
        (out / "pom.xml").write_text(
            build_pom(self.analysis.maven, features, s.spring_boot_version, s.java_version), encoding="utf-8"
        )
        return out

    def verify(self, state: MigrationState) -> dict[str, Any]:
        out = self.write_project(state)
        attempt = state.get("attempts", 0)
        self.d.emit(
            "verify",
            "info",
            f"Building and testing in sandbox '{self.d.sandbox.name}' (attempt {attempt + 1}) ...",
        )
        start = time.perf_counter()
        result = self.d.sandbox.run(out)
        metrics.SANDBOX_DURATION.labels(self.d.sandbox.name).observe(time.perf_counter() - start)
        metrics.SANDBOX_RUNS.labels(self.d.sandbox.name, result.status).inc()
        history = list(state.get("history", []))
        history.append({"attempt": attempt, "status": result.status, "tests_run": result.tests_run,
                        "tests_passed": result.tests_passed, "compile_errors": len(result.compile_errors)})  # fmt: skip
        level = "info" if result.status in ("passed", "skipped") else "warn"
        msg = {
            "passed": f"Build passed: {result.tests_passed}/{result.tests_run} tests green in {result.duration_s}s.",
            "skipped": "Verification skipped (no sandbox configured).",
            "compile_failed": f"Compilation failed with {len(result.compile_errors)} error(s).",
            "tests_failed": f"{result.failures + result.errors} of {result.tests_run} tests failed.",
            "error": "Build error (see log tail).",
        }[result.status]
        self.d.emit("verify", level, msg)
        return {"verify": result.model_dump(), "history": history}

    # ------------------------------------------------------------------ routing
    def route_after_verify(self, state: MigrationState) -> str:
        v = state["verify"]
        if v["status"] in ("passed", "skipped", "error"):
            return "report"  # 'error' = infrastructure problem; an LLM cannot fix a missing Docker daemon
        if self.d.llm is None or state.get("stuck") or state.get("attempts", 0) >= self.d.options.max_repairs:
            return "report"
        return "repair"

    # ------------------------------------------------------------------ repair
    def _file_for_type(self, simple_or_fqcn: str, files: dict[str, str]) -> str | None:
        simple = simple_or_fqcn.rsplit(".", 1)[-1]
        pkg_path = simple_or_fqcn.rsplit(".", 1)[0].replace(".", "/") if "." in simple_or_fqcn else ""
        matches = [p for p in files if p.endswith(f"/{simple}.java")]
        if pkg_path:
            exact = [p for p in matches if f"/{pkg_path}/{simple}.java" in f"/{p}"]
            matches = exact or matches
        return matches[0] if matches else None

    def repair(self, state: MigrationState) -> dict[str, Any]:
        v = VerifyResult.model_validate(state["verify"])
        files = dict(state["files"])
        log = dict(state["file_log"])
        generated = list(state.get("generated_tests", []))
        quarantined = list(state.get("quarantined_tests", []))
        counts = dict(state.get("repair_counts", {}))
        attempts = state.get("attempts", 0) + 1
        targets: dict[str, list[str]] = {}  # path -> error lines
        roles: dict[str, str] = {}

        for ce in v.compile_errors:
            if ce.file in files:
                targets.setdefault(ce.file, []).append(f"line {ce.line}: {ce.message}")
                roles.setdefault(ce.file, "generated test" if ce.file in generated else "source file")

        if not targets:  # compiles; work on failing tests
            for ft in v.failed_tests:
                test_path = self._file_for_type(ft.class_name, files)
                if test_path is None:
                    continue
                err = f"{ft.class_name}.{ft.test_name}: {ft.message}"
                if test_path in generated:
                    # Generated tests may encode wrong expectations: allow one fix, then quarantine.
                    if counts.get(test_path, 0) >= 1:
                        if test_path not in quarantined:
                            quarantined.append(test_path)
                            files.pop(test_path, None)
                            generated.remove(test_path)
                            log[test_path] = {**log.get(test_path, {}), "status": "quarantined",
                                              "notes": log.get(test_path, {}).get("notes", []) + ["removed: still failing after a repair"]}  # fmt: skip
                            self.d.emit(
                                "repair",
                                "warn",
                                f"Quarantined generated test {test_path} (failed after repair).",
                            )
                        continue
                    targets.setdefault(test_path, []).append(err)
                    roles[test_path] = "generated test - you may fix the test"
                else:
                    stem = re.sub(r"(Tests?|IT)$", "", ft.class_name.rsplit(".", 1)[-1])
                    prod = self._file_for_type(
                        stem, {p: c for p, c in files.items() if "/src/test/" not in f"/{p}"}
                    )
                    target = prod or test_path
                    targets.setdefault(target, []).append(err)
                    roles[target] = (
                        "production code - an ORIGINAL test fails, fix this code"
                        if prod
                        else "original test file"
                    )

        if not targets:
            stuck = not quarantined or len(quarantined) == len(state.get("quarantined_tests", []))
            self.d.emit(
                "repair",
                "warn",
                "No repairable file could be identified from the build output."
                if stuck
                else "Re-verifying after quarantine.",
            )
            return {"files": files, "file_log": log, "generated_tests": generated, "quarantined_tests": quarantined,
                    "attempts": attempts, "stuck": stuck}  # fmt: skip

        s = self.d.settings
        system = prompts.REPAIR_SYSTEM.format(boot_version=s.spring_boot_version, java_version=s.java_version)
        fixed = 0
        for path, errs in list(targets.items())[:8]:
            counts[path] = counts.get(path, 0) + 1
            jf = self.analysis.file(path)
            related = list(jf.depends_on) if jf else []
            if "/src/test/" in f"/{path}":
                stem = re.sub(r"(Generated)?(Tests?|IT)\.java$", "", path.rsplit("/", 1)[-1])
                related += [p for p in files if p.endswith(f"/{stem}.java")]
            else:
                related += [
                    p
                    for p in files
                    if "/src/test/" in f"/{p}" and re.search(rf"\b{re.escape(Path(path).stem)}\b", files[p])
                ][:2]
            user = prompts.REPAIR_USER.format(
                path=path, role=roles.get(path, "source file"), errors="\n".join(f"- {e}" for e in errs[:30]),
                context=_context(related, files, total=12000), code=files[path],
            )  # fmt: skip
            try:
                candidate = extract_code(self._ask("repair", system, user))
            except LLMError as exc:
                self.d.emit("repair", "warn", f"{path}: LLM error ({exc})")
                continue
            baseline = state["original"].get(path, files[path])
            is_test = "/src/test/" in f"/{path}"
            expected_types = outline(files[path]).types
            reason = check_invariants(baseline, candidate, is_test and path not in generated, expected_types)
            if reason is not None:
                self.d.emit("repair", "warn", f"{path}: fix rejected ({reason})")
                continue
            files[path] = candidate
            entry = log.get(path, {"kind": "main", "rules": [], "notes": []})
            log[path] = {
                **entry,
                "status": "repaired",
                "llm": True,
                "notes": entry.get("notes", []) + [f"repaired in attempt {attempts}"],
            }
            fixed += 1
        self.d.emit(
            "repair", "info", f"Repair attempt {attempts}: patched {fixed}/{min(len(targets), 8)} file(s)."
        )
        return {"files": files, "file_log": log, "generated_tests": generated, "quarantined_tests": quarantined,
                "repair_counts": counts, "attempts": attempts, "stuck": fixed == 0}  # fmt: skip

    # ------------------------------------------------------------------ report
    def report(self, state: MigrationState) -> dict[str, Any]:
        a = self.analysis
        v = VerifyResult.model_validate(state["verify"])
        original = state["original"]
        files = state["files"]

        orig_test_files = [f for f in a.files if f.is_test]
        orig_test_classes = {f"{f.package}.{t}" if f.package else t for f in orig_test_files for t in f.types}
        orig_test_methods = sum(test_signature(original[f.path])[0] for f in orig_test_files)
        passed_orig = sorted(orig_test_classes & set(v.passed_test_classes))

        before = count_findings(a.files)
        after: dict[str, int] = {}
        for path in original:
            for finding in find_patterns(files.get(path, original[path])):
                after[finding.category.value] = after.get(finding.category.value, 0) + 1
        n_before, n_after = sum(before.values()), sum(after.values())

        log = state.get("file_log", {})
        compiled = v.status in ("passed", "tests_failed")
        outcome = {
            "passed": "success",
            "tests_failed": "partial",
            "compile_failed": "failed",
            "error": "error",
            "skipped": "unverified",
        }[v.status]
        report = {
            "outcome": outcome,
            "provider": self.d.llm.name if self.d.llm else "rules",
            "sandbox": self.d.sandbox.name,
            "target": {
                "spring_boot": self.d.settings.spring_boot_version,
                "java": self.d.settings.java_version,
            },
            "prompt_version": prompts.PROMPT_VERSION,
            "build": {
                "status": v.status,
                "compiled": compiled if v.status != "skipped" else None,
                "tests_run": v.tests_run,
                "tests_passed": v.tests_passed,
                "failed_tests": [ft.model_dump() for ft in v.failed_tests[:50]],
                "compile_errors": [ce.model_dump() for ce in v.compile_errors[:50]],
                "log_tail": v.log_tail[-4000:],
            },
            "original_tests": {
                "classes": len(orig_test_classes),
                "methods": orig_test_methods,
                "classes_passing": len(passed_orig) if v.status != "skipped" else None,
                "pass_rate": round(len(passed_orig) / len(orig_test_classes), 3)
                if orig_test_classes and v.status != "skipped"
                else None,
            },
            "modernization": {
                "findings_before": before,
                "findings_after": after,
                "total_before": n_before,
                "total_after": n_after,
                "removed_pct": round(100 * (n_before - n_after) / n_before, 1) if n_before else 100.0,
            },
            "files": {
                "total": len(original),
                "changed_by_rules": sum(1 for e in log.values() if e.get("rules")),
                "changed_by_llm": sum(
                    1 for e in log.values() if e.get("llm") and e.get("kind") != "generated_test"
                ),
                "fallbacks": sum(1 for e in log.values() if e.get("status") == "fallback"),
                "repaired": sum(1 for e in log.values() if e.get("status") == "repaired"),
            },
            "generated_tests": {
                "kept": len(state.get("generated_tests", [])),
                "quarantined": len(state.get("quarantined_tests", [])),
            },
            "repair_attempts": state.get("attempts", 0),
            "history": state.get("history", []),
            "llm_usage": self.d.meter.to_dict(),
            "duration_s": round(time.monotonic() - state.get("started_at", time.monotonic()), 1),
        }
        self.d.emit("report", "info" if outcome in ("success", "unverified") else "warn",
                    f"Outcome: {outcome}. Legacy findings {n_before} -> {n_after} ({report['modernization']['removed_pct']}% removed).")  # fmt: skip
        return {"report": report}
