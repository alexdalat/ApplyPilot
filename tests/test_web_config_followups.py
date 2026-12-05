"""Wizard defaults and the local LLM endpoint the wizard configures."""

import httpx
import pytest

from applypilot import llm

PROVIDER_ENV = (
    "GEMINI_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY",
    "LLM_URL", "LLM_API_KEY", "LLM_MODEL", "LLM_MODEL_QUALITY",
)
LOCAL_URL = "http://localhost:8080/v1"
LOCAL_MODEL = "local-model"
MESSAGES = [{"role": "user", "content": "hi"}]


@pytest.fixture
def clean_llm_env(monkeypatch):
    for name in PROVIDER_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(llm.time, "sleep", lambda _seconds: None)
    return monkeypatch


def _completion(text: str) -> httpx.Response:
    return httpx.Response(200, json={
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "model": LOCAL_MODEL,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
    })


@pytest.mark.parametrize("quality", [False, True])
def test_keyless_local_endpoint_is_called_without_an_authorization_header(clean_llm_env, quality):
    clean_llm_env.setenv("LLM_URL", LOCAL_URL)
    clean_llm_env.setenv("LLM_MODEL", LOCAL_MODEL)
    requests = []

    def handler(request):
        requests.append(request)
        return _completion("ok")

    real_client = httpx.Client
    clean_llm_env.setattr(
        llm.httpx, "Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    client = llm.LLMClient(*llm._detect_provider(quality=quality), quality=quality)

    assert client.chat(MESSAGES) == "ok"
    assert [str(r.url) for r in requests] == [f"{LOCAL_URL}/chat/completions"]
    assert "authorization" not in requests[0].headers
