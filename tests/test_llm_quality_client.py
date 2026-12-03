"""get_client(quality=True) returns a quality-tier client whatever the env overrides."""

import pytest

from applypilot import llm

PROVIDER_ENV = (
    "GEMINI_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY",
    "LLM_URL", "LLM_API_KEY", "LLM_MODEL", "LLM_MODEL_QUALITY",
)


@pytest.fixture
def gemini_env(monkeypatch):
    for name in PROVIDER_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(llm, "_instance", None)
    monkeypatch.setattr(llm, "_quality_instance", None)
    return monkeypatch


def test_quality_client_defaults_to_the_pro_model(gemini_env):
    client = llm.get_client(quality=True)

    assert client.model == "gemini-2.5-pro"
    assert client.quality is True


def test_fast_client_keeps_the_flash_model(gemini_env):
    client = llm.get_client()

    assert client.model == "gemini-2.5-flash"
    assert client.quality is False


def test_quality_client_uses_llm_model_when_no_quality_override(gemini_env):
    gemini_env.setenv("LLM_MODEL", "gemini-2.5-flash")

    client = llm.get_client(quality=True)

    assert client.model == "gemini-2.5-flash"
    assert client.quality is True


def test_quality_override_wins_over_llm_model(gemini_env):
    gemini_env.setenv("LLM_MODEL", "gemini-2.5-flash")
    gemini_env.setenv("LLM_MODEL_QUALITY", "gemini-2.5-pro")

    assert llm.get_client(quality=True).model == "gemini-2.5-pro"


def test_openai_quality_client_defaults_to_the_mini_model(gemini_env):
    gemini_env.delenv("GEMINI_API_KEY")
    gemini_env.setenv("OPENAI_API_KEY", "test-key")

    assert llm.get_client(quality=True).model == "gpt-4.1-mini"
