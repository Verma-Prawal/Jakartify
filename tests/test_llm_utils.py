import pytest

from jakartify.config import Settings
from jakartify.llm import extract_code, extract_json
from jakartify.llm.factory import ProviderNotConfigured, make_llm


def test_extract_code_prefers_largest_fenced_block():
    text = "Note:\n```java\nint x;\n```\nFull file:\n```java\npackage a;\nclass A {}\n```\n"
    assert extract_code(text) == "package a;\nclass A {}\n"


def test_extract_code_without_fence_returns_text():
    assert extract_code("class A {}") == "class A {}\n"


def test_extract_json_variants():
    assert extract_json('{"a": 1}') == {"a": 1}
    assert extract_json('```json\n{"a": 2}\n```') == {"a": 2}
    assert extract_json('Sure! Here is the plan: {"a": 3} hope it helps') == {"a": 3}
    with pytest.raises(ValueError):
        extract_json("no json here")


def test_rules_provider_needs_no_key(monkeypatch):
    assert make_llm("rules", Settings()) is None


def test_missing_key_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ProviderNotConfigured, match="ANTHROPIC_API_KEY"):
        make_llm("anthropic", Settings())
    with pytest.raises(ProviderNotConfigured, match="Unknown provider"):
        make_llm("gpt-banana", Settings())
