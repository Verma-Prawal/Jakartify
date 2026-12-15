"""LLM provider adapters: response mapping, retries with backoff, and errors that must not be retried.

The vendor SDKs are replaced with fakes, so no network or API key is needed.
"""

from __future__ import annotations

import sys
import types
from types import SimpleNamespace

import pytest

from jakartify.config import Settings
from jakartify.llm import providers
from jakartify.llm.base import LLMError
from jakartify.llm.factory import ProviderNotConfigured, available_providers, make_llm


class AuthenticationError(Exception):
    """Same class name as the SDKs' auth error, which must not be retried."""


class Flaky:
    """Fails `failures` times with `exc`, then returns `result`."""

    def __init__(self, result, failures=0, exc=None):
        self.result, self.failures, self.exc, self.calls, self.kwargs = result, failures, exc, 0, None

    def create(self, **kwargs):
        self.calls += 1
        self.kwargs = kwargs
        if self.calls <= self.failures:
            raise self.exc
        return self.result


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(providers.time, "sleep", sleeps.append)
    return sleeps


def _anthropic(monkeypatch, api: Flaky):
    fake = types.ModuleType("anthropic")
    fake.Anthropic = lambda **_: SimpleNamespace(messages=api)
    monkeypatch.setitem(sys.modules, "anthropic", fake)
    return providers.AnthropicLLM("claude-test", "key")


def _openai(monkeypatch, api: Flaky, base_url=None):
    fake = types.ModuleType("openai")
    fake.OpenAI = lambda **_: SimpleNamespace(chat=SimpleNamespace(completions=api))
    monkeypatch.setitem(sys.modules, "openai", fake)
    return providers.OpenAICompatibleLLM("gpt-test", "key", base_url)


ANTHROPIC_OK = SimpleNamespace(
    content=[SimpleNamespace(text="hello "), SimpleNamespace(text="world")],
    usage=SimpleNamespace(input_tokens=11, output_tokens=7),
)
OPENAI_OK = SimpleNamespace(
    choices=[SimpleNamespace(message=SimpleNamespace(content="hi"))],
    usage=SimpleNamespace(prompt_tokens=5, completion_tokens=3),
)


def test_anthropic_maps_text_and_usage(monkeypatch):
    api = Flaky(ANTHROPIC_OK)
    resp = _anthropic(monkeypatch, api).complete("sys", "prompt", max_tokens=100)
    assert (resp.text, resp.input_tokens, resp.output_tokens) == ("hello world", 11, 7)
    assert api.kwargs["system"] == "sys" and api.kwargs["max_tokens"] == 100


def test_openai_maps_text_usage_and_is_deterministic(monkeypatch):
    api = Flaky(OPENAI_OK)
    llm = _openai(monkeypatch, api)
    resp = llm.complete("sys", "prompt")
    assert (resp.text, resp.input_tokens, resp.output_tokens) == ("hi", 5, 3)
    assert api.kwargs["temperature"] == 0
    assert llm.name == "openai:gpt-test"


def test_openai_compatible_server_is_named_as_such(monkeypatch):
    assert (
        _openai(monkeypatch, Flaky(OPENAI_OK), "http://localhost:11434/v1").name
        == "openai-compatible:gpt-test"
    )


def test_transient_errors_are_retried_with_backoff(monkeypatch, no_sleep):
    api = Flaky(ANTHROPIC_OK, failures=2, exc=TimeoutError("slow"))
    assert _anthropic(monkeypatch, api).complete("s", "p").text == "hello world"
    assert api.calls == 3
    assert no_sleep == [1, 2]  # exponential backoff


def test_gives_up_after_three_attempts_with_llm_error(monkeypatch):
    api = Flaky(OPENAI_OK, failures=99, exc=ConnectionError("down"))
    with pytest.raises(LLMError, match="ConnectionError: down"):
        _openai(monkeypatch, api).complete("s", "p")
    assert api.calls == 3


@pytest.mark.parametrize("exc", [AuthenticationError("bad key"), TypeError("sdk changed")])
def test_permanent_errors_are_not_retried(monkeypatch, no_sleep, exc):
    api = Flaky(ANTHROPIC_OK, failures=99, exc=exc)
    with pytest.raises(LLMError):
        _anthropic(monkeypatch, api).complete("s", "p")
    assert api.calls == 1 and no_sleep == []


def test_factory_requires_keys(monkeypatch):
    for var in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "OPENAI_BASE_URL"):
        monkeypatch.delenv(var, raising=False)
    settings = Settings()
    assert make_llm("rules", settings) is None
    with pytest.raises(ProviderNotConfigured, match="ANTHROPIC_API_KEY"):
        make_llm("anthropic", settings)
    with pytest.raises(ProviderNotConfigured, match="OPENAI_API_KEY"):
        make_llm("openai", settings)
    with pytest.raises(ProviderNotConfigured, match="Unknown provider"):
        make_llm("gemini", settings)
    assert {p["id"]: p["available"] for p in available_providers()} == {
        "rules": True, "anthropic": False, "openai": False,
    }  # fmt: skip


def test_factory_builds_clients_when_configured(monkeypatch):
    _anthropic(monkeypatch, Flaky(ANTHROPIC_OK))
    _openai(monkeypatch, Flaky(OPENAI_OK))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:11434/v1")  # local server needs no key
    settings = Settings()
    assert make_llm("anthropic", settings).name.startswith("anthropic:")
    assert make_llm("openai", settings).name.startswith("openai-compatible:")
