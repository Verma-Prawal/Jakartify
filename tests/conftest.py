from __future__ import annotations

import shutil
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from jakartify.config import Settings
from jakartify.llm.base import LLMResponse
from jakartify.models import VerifyResult

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
FIXTURES = Path(__file__).parent / "fixtures"


class FakeLLM:
    """Scripted LLM. Routes on the system prompt so each agent can get its own behaviour."""

    name = "fake:scripted"

    def __init__(self, **handlers: Callable[[str, str], str]):
        self.handlers = handlers
        self.calls: list[tuple[str, str]] = []

    @staticmethod
    def role(system: str) -> str:
        if "migration architect" in system:
            return "planner"
        if "You migrate one Java source file" in system:
            return "translator"
        if "You write JUnit 5 unit tests" in system:
            return "test_writer"
        if "You fix a Java file" in system:
            return "repair"
        return "unknown"

    def complete(self, system: str, prompt: str, *, max_tokens: int = 8000) -> LLMResponse:
        role = self.role(system)
        self.calls.append((role, prompt))
        handler = self.handlers.get(role)
        if handler is None:
            raise AssertionError(f"Unexpected LLM call for role {role}")
        return LLMResponse(handler(system, prompt), input_tokens=100, output_tokens=50)


class FakeSandbox:
    """Returns pre-scripted verification results, one per call (last one repeats)."""

    name = "fake"

    def __init__(self, *results: VerifyResult):
        self.results = list(results)
        self.runs = 0
        self.snapshots: list[dict[str, str]] = []

    def run(self, project_dir: Path) -> VerifyResult:
        self.snapshots.append(
            {p.relative_to(project_dir).as_posix(): p.read_text() for p in project_dir.rglob("*.java")}
        )
        result = self.results[min(self.runs, len(self.results) - 1)]
        self.runs += 1
        return result


def code_between(prompt: str) -> str:
    """Extract the 'Current ... content' java block from an agent prompt."""
    marker = "```java\n"
    start = prompt.rfind(marker)
    end = prompt.rfind("```")
    return prompt[start + len(marker) : end]


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return replace(
        Settings(), data_dir=tmp_path / "data", samples_dir=SAMPLES, sandbox="none", worker_threads=1
    )


@pytest.fixture
def sample_copy(tmp_path: Path) -> Callable[[str], Path]:
    def _copy(name: str) -> Path:
        dest = tmp_path / "src" / name
        shutil.copytree(SAMPLES / name, dest, ignore=shutil.ignore_patterns("SAMPLE.md"))
        return dest

    return _copy
