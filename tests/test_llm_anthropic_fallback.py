"""Anthropic entries in the fallback chain: request shape and skipping a rejected model."""

import json

import httpx
import pytest

from applypilot import llm

ANTHROPIC_URL = "https://api.anthropic.com"
PROVIDER_ENV = (
    "GEMINI_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY",
    "LLM_URL", "LLM_API_KEY", "LLM_MODEL", "LLM_MODEL_QUALITY",
)
MESSAGES = [{"role": "user", "content": "hi"}]


def _message(text: str) -> httpx.Response:
    return httpx.Response(200, json={
        "id": "msg_01XFDUDYJgAACzvnptvVoYEL",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": [
            {"type": "thinking", "thinking": "", "signature": "EuYBCkQYAiJA"},
            {"type": "text", "text": text},
        ],
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 8, "output_tokens": 3},
    })


def _error(status: int, error_type: str) -> httpx.Response:
    return httpx.Response(status, json={
        "type": "error",
        "error": {"type": error_type, "message": "model: claude-sonnet-5-5"},
        "request_id": "req_011CSHoEeqs5C35K2UUqR7Fy",
    })


@pytest.fixture
def quality_client(monkeypatch):
    """Factory: a quality LLMClient whose only provider is Anthropic, served by `handler`."""
    for name in PROVIDER_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(llm.time, "sleep", lambda _seconds: None)
    real_client = httpx.Client

    def build(handler):
        monkeypatch.setattr(
            llm.httpx, "Client",
            lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
        )
        return llm.LLMClient(ANTHROPIC_URL, "claude-sonnet-5-5", "test-key", quality=True)

    return build


def test_unknown_model_falls_through_to_the_next_anthropic_model(quality_client):
    requested = []

    def handler(request):
        requested.append(json.loads(request.content)["model"])
        if len(requested) == 1:
            return _error(404, "not_found_error")
        return _message("ok")

    assert quality_client(handler).chat(MESSAGES) == "ok"
    assert requested == ["claude-sonnet-5-5", "claude-haiku-5-5"]


@pytest.mark.parametrize("status, error_type", [
    (400, "invalid_request_error"),
    (401, "authentication_error"),
    (403, "permission_error"),
])
def test_rejected_request_falls_through_to_the_next_model(quality_client, status, error_type):
    calls = []

    def handler(request):
        calls.append(request)
        return _error(status, error_type) if len(calls) == 1 else _message("ok")

    assert quality_client(handler).chat(MESSAGES) == "ok"


def test_last_model_rejection_raises_the_api_error(quality_client):
    client = quality_client(lambda request: _error(404, "not_found_error"))

    with pytest.raises(httpx.HTTPStatusError):
        client.chat(MESSAGES)


def test_unknown_model_is_not_retried_on_the_next_request(quality_client):
    requested = []

    def handler(request):
        model = json.loads(request.content)["model"]
        requested.append(model)
        return _error(404, "not_found_error") if model == "claude-sonnet-5-5" else _message("ok")

    client = quality_client(handler)
    client.chat(MESSAGES)
    client.chat(MESSAGES)

    assert requested == ["claude-sonnet-5-5", "claude-haiku-5-5", "claude-haiku-5-5"]


def test_bad_request_does_not_sideline_the_model_for_later_requests(quality_client):
    requested = []

    def handler(request):
        requested.append(json.loads(request.content)["model"])
        return _error(400, "invalid_request_error") if len(requested) == 1 else _message("ok")

    client = quality_client(handler)
    client.chat(MESSAGES)
    client.chat(MESSAGES)

    assert requested == ["claude-sonnet-5-5", "claude-haiku-5-5", "claude-sonnet-5-5"]


def test_anthropic_request_carries_no_temperature(quality_client):
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return _message("ok")

    quality_client(handler).chat(MESSAGES, temperature=0.7, max_tokens=2048)

    assert "temperature" not in bodies[0]
    assert bodies[0]["max_tokens"] == 2048
