"""Static analysis of a legacy Java project.

Deterministic on purpose: the inventory, the legacy-pattern findings and the
migration order must be reproducible, cheap and testable. The LLM is only used
later, for the parts that need judgement.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Any

from .java_syntax import outline
from .models import Category, Finding, JavaFile

# (category, regex, rule_fixable, advice)
_PATTERNS: list[tuple[Category, re.Pattern[str], bool, str]] = [
    (
        Category.JAKARTA_NAMESPACE,
        re.compile(
            r"\bjavax\.(servlet|persistence|validation|inject|ws\.rs|xml\.bind|transaction|mail|json)\b"
        ),
        True,
        "Jakarta EE 9+ renamed javax.* to jakarta.*; Spring Boot 3 requires jakarta.",
    ),
    (
        Category.JAKARTA_NAMESPACE,
        re.compile(r"\bjavax\.annotation\.(PostConstruct|PreDestroy|Resource|Generated)\b"),
        True,
        "javax.annotation lifecycle annotations moved to jakarta.annotation.",
    ),
    (
        Category.JUNIT4,
        re.compile(r"\bimport\s+(static\s+)?org\.junit\.(?!jupiter)"),
        True,
        "JUnit 4 -> JUnit 5 (Jupiter): new imports, @BeforeEach/@AfterEach, assertThrows, message argument last.",
    ),
    (
        Category.BOXED_CONSTRUCTOR,
        re.compile(r"\bnew\s+(Integer|Long|Short|Byte|Double|Float|Boolean|Character)\s*\("),
        True,
        "Boxed-primitive constructors are deprecated for removal; use valueOf().",
    ),
    (
        Category.STRING_BUFFER,
        re.compile(r"\bStringBuffer\b"),
        True,
        "StringBuffer is synchronized; StringBuilder is the modern default for local use.",
    ),
    (
        Category.LEGACY_DATE_TIME,
        re.compile(
            r"\b(java\.util\.Date|java\.util\.Calendar|java\.text\.SimpleDateFormat|new\s+Date\s*\(|Calendar\.getInstance)"
        ),
        False,
        "Replace java.util.Date/Calendar/SimpleDateFormat with java.time (LocalDate, Instant, DateTimeFormatter).",
    ),
    (
        Category.LEGACY_COLLECTIONS,
        re.compile(
            r"\b(Vector|Hashtable|Stack|Enumeration)\s*<|\bnew\s+(Vector|Hashtable|Stack)\b|\bjava\.util\.(Vector|Hashtable|Stack|Enumeration)\b"
        ),
        False,
        "Replace Vector/Hashtable/Stack/Enumeration with ArrayList/HashMap/ArrayDeque/Iterator (check null and thread-safety semantics).",
    ),
    (
        Category.RAW_JDBC,
        re.compile(
            r"\bDriverManager\.getConnection\b|\bjava\.sql\.(Connection|Statement|PreparedStatement|ResultSet)\b"
        ),
        False,
        "Raw JDBC: prefer Spring JdbcTemplate with an injected DataSource and try-with-resources.",
    ),
    (
        Category.SERVLET,
        re.compile(r"\bextends\s+HttpServlet\b"),
        False,
        "Servlet: convert to a Spring @RestController with request mappings.",
    ),
    (
        Category.ANONYMOUS_CLASS,
        re.compile(r"new\s+(Runnable|Comparator<[^>]*>|Callable<[^>]*>)\s*\(\s*\)\s*\{"),
        False,
        "Single-method anonymous class: replace with a lambda or method reference.",
    ),
    (
        Category.FINALIZE,
        re.compile(r"\bvoid\s+finalize\s*\(\s*\)"),
        False,
        "finalize() is deprecated for removal; use try-with-resources / Cleaner.",
    ),
    (
        Category.INTERNAL_API,
        re.compile(r"\bsun\.(misc|reflect)\.|\bcom\.sun\.(?!net\.httpserver)"),
        False,
        "JDK internal API: not accessible on modern JDKs without flags.",
    ),
    (
        Category.REMOVED_JDK_API,
        re.compile(
            r"\bjavax\.xml\.ws\b|\bjavax\.activation\b|\bjavax\.annotation\.processing\.Generated\b|\bThread\.(stop|suspend|resume)\s*\("
        ),
        False,
        "API removed or disabled in modern JDKs.",
    ),
]

_COMMENT_LINE = re.compile(r"^\s*(//|\*|/\*)")


@dataclass
class MavenInfo:
    group_id: str = "com.example"
    artifact_id: str = "app"
    version: str = "1.0.0"
    name: str = ""
    java_version: str = ""
    dependencies: list[dict[str, str]] = field(default_factory=list)


@dataclass
class Analysis:
    root: str
    build_system: str
    maven: MavenInfo
    files: list[JavaFile]
    order: list[str]  # migration order, dependencies first
    cycles: bool
    other_files: list[str]  # non-Java resources to copy as-is

    def file(self, path: str) -> JavaFile | None:
        return next((f for f in self.files if f.path == path), None)

    def pattern_counts(self) -> dict[str, int]:
        return count_findings(self.files)

    def to_dict(self) -> dict[str, Any]:
        return {
            "root": self.root,
            "build_system": self.build_system,
            "maven": self.maven.__dict__,
            "files": [f.to_dict() for f in self.files],
            "order": self.order,
            "cycles": self.cycles,
            "other_files": self.other_files,
            "pattern_counts": self.pattern_counts(),
        }


def count_findings(files: list[JavaFile]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for f in files:
        for finding in f.findings:
            counts[finding.category.value] = counts.get(finding.category.value, 0) + 1
    return counts


def find_patterns(code: str) -> list[Finding]:
    findings: list[Finding] = []
    for lineno, line in enumerate(code.splitlines(), start=1):
        if _COMMENT_LINE.match(line):
            continue
        seen: set[Category] = set()
        for category, regex, fixable, advice in _PATTERNS:
            if category in seen:
                continue
            if regex.search(line):
                seen.add(category)
                findings.append(Finding(category, lineno, line.strip()[:160], fixable, advice))
    return findings


def _is_test_path(rel: str, types: list[str]) -> bool:
    return "/src/test/" in f"/{rel}" or any(t.endswith(("Test", "Tests", "IT")) for t in types)


def parse_pom(pom_path: Path) -> MavenInfo:
    info = MavenInfo()
    try:
        tree = ET.parse(pom_path)  # noqa: S314 - local file we just extracted, no network entities resolved
    except ET.ParseError:
        return info
    root = tree.getroot()
    ns = {"m": root.tag.split("}")[0].strip("{")} if root.tag.startswith("{") else {}

    def find(el: ET.Element, tag: str) -> str:
        node = el.find(f"m:{tag}", ns) if ns else el.find(tag)
        return (node.text or "").strip() if node is not None and node.text else ""

    info.group_id = find(root, "groupId") or info.group_id
    info.artifact_id = find(root, "artifactId") or info.artifact_id
    info.version = find(root, "version") or info.version
    info.name = find(root, "name")
    props = root.find("m:properties", ns) if ns else root.find("properties")
    if props is not None:
        for p in props:
            tag = p.tag.split("}")[-1]
            if tag in ("maven.compiler.source", "java.version", "maven.compiler.release") and p.text:
                info.java_version = p.text.strip()
    deps = root.find("m:dependencies", ns) if ns else root.find("dependencies")
    if deps is not None:
        for dep in deps:
            info.dependencies.append(
                {
                    "groupId": find(dep, "groupId"),
                    "artifactId": find(dep, "artifactId"),
                    "version": find(dep, "version"),
                    "scope": find(dep, "scope"),
                }
            )
    return info


def analyze_project(root: Path, max_file_kb: int = 200) -> Analysis:
    root = root.resolve()
    java_files: list[JavaFile] = []
    other: list[str] = []
    type_index: dict[str, str] = {}  # fully qualified + simple name -> rel path

    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        rel = path.relative_to(root).as_posix()
        if any(part in {"target", ".git", ".idea", "build", ".gradle"} for part in Path(rel).parts):
            continue
        if path.suffix != ".java":
            if rel != "pom.xml":
                other.append(rel)
            continue
        if path.stat().st_size > max_file_kb * 1024:
            other.append(rel)  # too large to migrate safely; copied unchanged and reported
            continue
        code = path.read_text(encoding="utf-8", errors="replace")
        o = outline(code)
        jf = JavaFile(
            path=rel,
            package=o.package,
            imports=o.imports,
            types=o.types,
            is_test=_is_test_path(rel, o.types),
            parse_ok=o.ok,
            findings=find_patterns(code),
            loc=code.count("\n") + 1,
        )
        jf._refs = o.type_refs  # type: ignore[attr-defined]  # transient, used below
        java_files.append(jf)
        for t in o.types:
            type_index[f"{o.package}.{t}" if o.package else t] = rel

    # Dependency edges: explicit project imports, plus same-package simple-name references.
    by_package: dict[str, dict[str, str]] = {}
    for jf in java_files:
        for t in jf.types:
            by_package.setdefault(jf.package, {})[t] = jf.path

    for jf in java_files:
        deps: set[str] = set()
        for imp in jf.imports:
            target = type_index.get(imp.removeprefix("static ").rsplit(".*", 1)[0])
            if target is None and imp.startswith("static "):
                target = type_index.get(imp.removeprefix("static ").rsplit(".", 1)[0])
            if target and target != jf.path:
                deps.add(target)
        for ref in getattr(jf, "_refs", set()):
            target = by_package.get(jf.package, {}).get(ref)
            if target and target != jf.path:
                deps.add(target)
        jf.depends_on = sorted(deps)
        if hasattr(jf, "_refs"):
            del jf._refs  # type: ignore[attr-defined]

    order, cycles = migration_order(java_files)
    pom = root / "pom.xml"
    return Analysis(
        root=str(root),
        build_system="maven" if pom.exists() else "unknown",
        maven=parse_pom(pom) if pom.exists() else MavenInfo(),
        files=java_files,
        order=order,
        cycles=cycles,
        other_files=other,
    )


def migration_order(files: list[JavaFile]) -> tuple[list[str], bool]:
    """Topological order (dependencies first), main code before tests.

    Cycles are common in real code; on a cycle we fall back to a stable order
    (main before test, then path) instead of failing.
    """
    graph = {f.path: set(f.depends_on) for f in files}
    try:
        order = list(TopologicalSorter(graph).static_order())
        cycles = False
    except CycleError:
        order = sorted(graph)
        cycles = True
    test_paths = {f.path for f in files if f.is_test}
    main = [p for p in order if p not in test_paths]
    tests = [p for p in order if p in test_paths]
    return main + tests, cycles
