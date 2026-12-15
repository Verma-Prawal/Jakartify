"""Typed data passed between pipeline stages.

Pydantic models are used where data crosses a trust boundary (LLM JSON output, API),
plain dataclasses for internal values.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class Category(StrEnum):
    JAKARTA_NAMESPACE = "jakarta_namespace"
    JUNIT4 = "junit4"
    BOXED_CONSTRUCTOR = "boxed_constructor"
    STRING_BUFFER = "string_buffer"
    LEGACY_DATE_TIME = "legacy_date_time"
    LEGACY_COLLECTIONS = "legacy_collections"
    RAW_JDBC = "raw_jdbc"
    SERVLET = "servlet"
    ANONYMOUS_CLASS = "anonymous_class"
    FINALIZE = "finalize"
    INTERNAL_API = "internal_api"
    REMOVED_JDK_API = "removed_jdk_api"


@dataclass
class Finding:
    """One legacy pattern found in a file."""

    category: Category
    line: int
    snippet: str
    rule_fixable: bool
    advice: str

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["category"] = self.category.value
        return d


@dataclass
class JavaFile:
    path: str  # relative, POSIX separators
    package: str
    imports: list[str]
    types: list[str]  # top-level type names declared in the file
    is_test: bool
    parse_ok: bool
    findings: list[Finding] = field(default_factory=list)
    depends_on: list[str] = field(default_factory=list)  # relative paths of project files it uses
    loc: int = 0

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["findings"] = [f.to_dict() for f in self.findings]
        return d


# ----- LLM planner output (validated, untrusted) -----


class FilePlan(BaseModel):
    path: str
    actions: list[str] = Field(default_factory=list, max_length=20)
    risk: str = Field(default="low", pattern="^(low|medium|high)$")
    needs_llm: bool = False


class MigrationPlan(BaseModel):
    summary: str = ""
    global_decisions: list[str] = Field(default_factory=list, max_length=20)
    files: list[FilePlan] = Field(default_factory=list)
    source: str = "deterministic"  # deterministic | llm

    def for_path(self, path: str) -> FilePlan | None:
        return next((f for f in self.files if f.path == path), None)


# ----- Verification -----


class CompileError(BaseModel):
    file: str
    line: int = 0
    message: str


class FailedTest(BaseModel):
    class_name: str
    test_name: str
    message: str = ""


class VerifyResult(BaseModel):
    status: str  # passed | compile_failed | tests_failed | error | skipped
    compile_errors: list[CompileError] = Field(default_factory=list)
    tests_run: int = 0
    failures: int = 0
    errors: int = 0
    skipped: int = 0
    failed_tests: list[FailedTest] = Field(default_factory=list)
    passed_test_classes: list[str] = Field(default_factory=list)
    log_tail: str = ""
    duration_s: float = 0.0

    @property
    def tests_passed(self) -> int:
        return max(0, self.tests_run - self.failures - self.errors - self.skipped)
