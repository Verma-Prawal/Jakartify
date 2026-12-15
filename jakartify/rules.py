"""Deterministic, behaviour-preserving rewrites.

These run before any LLM call. They are cheap, reproducible, and cover the
mechanical part of a Java 8 -> Spring Boot 3 migration (namespaces, JUnit 4 -> 5,
deprecated constructors). Anything that needs judgement (java.time, collections
with different null semantics, JDBC -> Spring) is left to the translator agent.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_JAKARTA = re.compile(
    r"\bjavax\.(servlet|persistence|validation|inject|ws\.rs|xml\.bind|transaction|mail|json)\b"
)
_JAKARTA_ANNOT = re.compile(r"\bjavax\.annotation\.(PostConstruct|PreDestroy|Resource|Generated)\b")
_BOXED = re.compile(r"\bnew\s+(Integer|Long|Short|Byte|Double|Float|Boolean|Character)\s*\(")
_STRING_BUFFER = re.compile(r"\bStringBuffer\b")

_JUNIT_IMPORTS = [
    (re.compile(r"\bimport\s+org\.junit\.Test\s*;"), "import org.junit.jupiter.api.Test;"),
    (re.compile(r"\bimport\s+org\.junit\.Before\s*;"), "import org.junit.jupiter.api.BeforeEach;"),
    (re.compile(r"\bimport\s+org\.junit\.After\s*;"), "import org.junit.jupiter.api.AfterEach;"),
    (re.compile(r"\bimport\s+org\.junit\.BeforeClass\s*;"), "import org.junit.jupiter.api.BeforeAll;"),
    (re.compile(r"\bimport\s+org\.junit\.AfterClass\s*;"), "import org.junit.jupiter.api.AfterAll;"),
    (re.compile(r"\bimport\s+org\.junit\.Ignore\s*;"), "import org.junit.jupiter.api.Disabled;"),
    (re.compile(r"\bimport\s+org\.junit\.Assert\s*;"), "import org.junit.jupiter.api.Assertions;"),
    (
        re.compile(r"\bimport\s+static\s+org\.junit\.Assert\.(\*|\w+)\s*;"),
        r"import static org.junit.jupiter.api.Assertions.\1;",
    ),
]
_JUNIT_ANNOTATIONS = [
    (re.compile(r"@Before(?!\w)"), "@BeforeEach"),
    (re.compile(r"@After(?!\w)"), "@AfterEach"),
    (re.compile(r"@BeforeClass(?!\w)"), "@BeforeAll"),
    (re.compile(r"@AfterClass(?!\w)"), "@AfterAll"),
    (re.compile(r"@Ignore(?!\w)"), "@Disabled"),
]
_ASSERT_CLASS = re.compile(r"(?<![\w.])Assert\.(?=assert|fail)")
_EXPECTED = re.compile(r"@Test\s*\(\s*expected\s*=\s*([\w.]+)\.class\s*\)")
_TIMEOUT = re.compile(r"@Test\s*\(\s*timeout\s*=\s*(\d+)L?\s*\)")
_ASSERT_CALL = re.compile(
    r"\b(assertEquals|assertNotEquals|assertTrue|assertFalse|assertNull|assertNotNull|assertSame|assertNotSame|assertArrayEquals)\s*\("
)
_MIN_ARITY = {
    "assertTrue": 1, "assertFalse": 1, "assertNull": 1, "assertNotNull": 1,
    "assertEquals": 2, "assertNotEquals": 2, "assertSame": 2, "assertNotSame": 2, "assertArrayEquals": 2,
}  # fmt: skip
_UNHANDLED_JUNIT = [
    (re.compile(r"@RunWith\s*\("), "@RunWith needs a JUnit 5 extension (@ExtendWith)"),
    (re.compile(r"@Rule\b|ExpectedException"), "JUnit 4 @Rule / ExpectedException needs manual conversion"),
    (re.compile(r"\bimport\s+org\.junit\.(?!jupiter)"), "JUnit 4 import left after rewrite"),
]


@dataclass
class RuleResult:
    code: str
    applied: list[str] = field(default_factory=list)
    unhandled: list[str] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.applied)


# ---------------------------------------------------------------- scanning helpers


def _skip_literal_or_comment(code: str, i: int) -> int:
    """If code[i] starts a string/char literal or comment, return index after it; else i."""
    c = code[i]
    if code.startswith('"""', i):
        end = code.find('"""', i + 3)
        return len(code) if end == -1 else end + 3
    if c in ('"', "'"):
        j = i + 1
        while j < len(code):
            if code[j] == "\\":
                j += 2
                continue
            if code[j] == c or code[j] == "\n":
                return j + 1
            j += 1
        return j
    if code.startswith("//", i):
        end = code.find("\n", i)
        return len(code) if end == -1 else end
    if code.startswith("/*", i):
        end = code.find("*/", i + 2)
        return len(code) if end == -1 else end + 2
    return i


def _match_close(code: str, open_idx: int, open_ch: str, close_ch: str) -> int:
    """Index of the bracket closing the one at open_idx, or -1."""
    depth = 0
    i = open_idx
    while i < len(code):
        nxt = _skip_literal_or_comment(code, i)
        if nxt != i:
            i = nxt
            continue
        if code[i] == open_ch:
            depth += 1
        elif code[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _split_args(arg_src: str) -> list[str]:
    args, depth, start, i = [], 0, 0, 0
    while i < len(arg_src):
        nxt = _skip_literal_or_comment(arg_src, i)
        if nxt != i:
            i = nxt
            continue
        ch = arg_src[i]
        if ch in "([{":  # '<' is deliberately not tracked: it is also the less-than operator
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "," and depth == 0:
            args.append(arg_src[start:i])
            start = i + 1
        i += 1
    args.append(arg_src[start:])
    return [a.strip() for a in args if a.strip() != ""]


# ---------------------------------------------------------------- JUnit 4 -> 5


def _reorder_assert_messages(code: str) -> tuple[str, int]:
    """JUnit 4 puts the failure message first, JUnit 5 puts it last."""
    out, pos, moved = [], 0, 0
    for m in _ASSERT_CALL.finditer(code):
        if m.start() < pos:
            continue
        open_idx = m.end() - 1
        close_idx = _match_close(code, open_idx, "(", ")")
        if close_idx == -1:
            continue
        args = _split_args(code[open_idx + 1 : close_idx])
        name = m.group(1)
        if len(args) > _MIN_ARITY[name] and args[0].startswith('"'):
            new_args = args[1:] + [args[0]]
            out.append(code[pos : open_idx + 1])
            out.append(", ".join(new_args))
            pos = close_idx
            moved += 1
    out.append(code[pos:])
    return "".join(out), moved


def _convert_expected(code: str) -> tuple[str, int]:
    """@Test(expected = X.class) void m() { body }  ->  @Test void m() { assertThrows(X.class, () -> { body }); }"""
    converted = 0
    while True:
        m = _EXPECTED.search(code)
        if not m:
            break
        brace = code.find("{", m.end())
        if brace == -1:
            break
        close = _match_close(code, brace, "{", "}")
        if close == -1:
            break
        body = code[brace + 1 : close]
        header = code[m.end() : brace]
        new = f"@Test{header}{{\n        assertThrows({m.group(1)}.class, () -> {{{body}}});\n    }}"
        code = code[: m.start()] + new + code[close + 1 :]
        converted += 1
    if converted and not re.search(
        r"import\s+static\s+org\.junit\.jupiter\.api\.Assertions\.(\*|assertThrows)\s*;", code
    ):
        code = _add_import(code, "import static org.junit.jupiter.api.Assertions.assertThrows;")
    return code, converted


def _add_import(code: str, line: str) -> str:
    imports = list(re.finditer(r"^import\s.+;\s*$", code, flags=re.MULTILINE))
    if imports:
        end = imports[-1].end()
        return code[:end] + "\n" + line + code[end:]
    pkg = re.search(r"^package\s.+;\s*$", code, flags=re.MULTILINE)
    if pkg:
        return code[: pkg.end()] + "\n\n" + line + code[pkg.end() :]
    return line + "\n" + code


def migrate_junit(code: str) -> RuleResult:
    res = RuleResult(code)
    if not re.search(r"\borg\.junit\.(?!jupiter)", code):
        return res
    c = code
    for rx, repl in _JUNIT_IMPORTS:
        c = rx.sub(repl, c)
    for rx, repl in _JUNIT_ANNOTATIONS:
        c = rx.sub(repl, c)
    if "import org.junit.jupiter.api.Assertions;" in c:
        c = _ASSERT_CLASS.sub("Assertions.", c)
    c = _TIMEOUT.sub(
        r"@Test @org.junit.jupiter.api.Timeout(value = \1, unit = java.util.concurrent.TimeUnit.MILLISECONDS)",
        c,
    )
    c, n_expected = _convert_expected(c)
    c, n_moved = _reorder_assert_messages(c)
    res.code = c
    res.applied.append("junit4_to_junit5")
    if n_expected:
        res.applied.append(f"expected_to_assertThrows x{n_expected}")
    if n_moved:
        res.applied.append(f"assert_message_last x{n_moved}")
    for rx, note in _UNHANDLED_JUNIT:
        if rx.search(c):
            res.unhandled.append(note)
    return res


# ---------------------------------------------------------------- entry point


def apply_rules(code: str) -> RuleResult:
    res = RuleResult(code)
    c = code

    new = _JAKARTA_ANNOT.sub(r"jakarta.annotation.\1", _JAKARTA.sub(r"jakarta.\1", c))
    if new != c:
        res.applied.append("javax_to_jakarta")
        c = new

    new = _BOXED.sub(r"\1.valueOf(", c)
    if new != c:
        res.applied.append("boxed_constructor_to_valueOf")
        c = new

    new = _STRING_BUFFER.sub("StringBuilder", c)
    if new != c:
        res.applied.append("stringbuffer_to_stringbuilder")
        c = new

    junit = migrate_junit(c)
    c = junit.code
    res.applied.extend(junit.applied)
    res.unhandled.extend(junit.unhandled)

    res.code = c
    return res
