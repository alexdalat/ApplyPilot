"""Wizard defaults and the local LLM endpoint the wizard configures."""

import re

import httpx
import pytest
from rich.console import Console
from typer.testing import CliRunner

from applypilot import cli, config, llm
from applypilot.scoring.tailor import MAX_ATTEMPTS as MAX_TAILOR_ATTEMPTS
from applypilot.wizard import init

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


@pytest.fixture
def fresh_resume_paths(tmp_path, monkeypatch):
    app = tmp_path / "app"
    app.mkdir()
    paths = {
        "MASTER_RESUME_PATH": app / "master_resume.tex",
        "RESUME_PATH": app / "resume.txt",
        "RESUME_PDF_PATH": app / "resume.pdf",
    }
    for name, path in paths.items():
        monkeypatch.setattr(init, name, path)
    return paths


def _answer_resume_paths(monkeypatch, answers: list[str]) -> list[str]:
    """Answer each 'Resume file path' prompt with the next path; take the default elsewhere."""
    remaining = list(answers)

    def ask(text, *a, default="", **k):
        if "resume" in text.lower() and "path" in text.lower():
            return remaining.pop(0)
        return default

    monkeypatch.setattr(init.Prompt, "ask", ask)
    monkeypatch.setattr(init.Confirm, "ask", lambda text, *a, default=False, **k: default)
    return remaining


@pytest.mark.parametrize("suffix", [".pdf", ".txt"])
def test_resume_step_asks_for_the_tex_master_after_a_non_tex_resume(tmp_path, monkeypatch, fresh_resume_paths, suffix):
    other = tmp_path / f"resume{suffix}"
    other.write_bytes(b"resume")
    master = tmp_path / "master.tex"
    master.write_text("\\documentclass{article}", encoding="utf-8")
    remaining = _answer_resume_paths(monkeypatch, [str(other), str(master)])

    init._setup_resume()

    assert remaining == []
    assert fresh_resume_paths["MASTER_RESUME_PATH"].read_text(encoding="utf-8") == "\\documentclass{article}"


def _gemini_chain_after_wizard_defaults(tmp_path, monkeypatch, quality: bool) -> list[str]:
    env_path = tmp_path / ".env"
    monkeypatch.setattr(init, "ENV_PATH", env_path)
    monkeypatch.setattr(init.Prompt, "ask", lambda text, *a, default="", **k: "test-key" if "API key" in text else default)
    monkeypatch.setattr(init.Confirm, "ask", lambda text, *a, default=False, **k: default)

    init._setup_ai_features()

    for line in env_path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith("#"):
            name, value = line.split("=", 1)
            monkeypatch.setenv(name, value)
    base_url, model, api_key = llm._detect_provider(quality=quality)
    chain = llm._build_fallback_chain(model, quality=quality, primary_base_url=base_url, primary_api_key=api_key)
    return [entry.name for entry in chain]


def test_wizard_gemini_defaults_keep_gemini_2_5_flash_in_the_fast_chain(tmp_path, clean_llm_env):
    assert "gemini-2.5-flash" in _gemini_chain_after_wizard_defaults(tmp_path, clean_llm_env, quality=False)


def test_wizard_gemini_defaults_lead_the_quality_chain_with_gemini_2_5_pro(tmp_path, clean_llm_env):
    assert _gemini_chain_after_wizard_defaults(tmp_path, clean_llm_env, quality=True)[0] == "gemini-2.5-pro"


_APP_DIR_PATHS = (
    "ENV_PATH", "TAILORED_DIR", "RESUME_PDF_DIR", "COVER_LETTER_DIR", "TRACKING_DIR",
    "LOG_DIR", "CHROME_WORKER_DIR", "APPLY_WORKER_DIR", "SESSIONS_DIR", "FILES_DIR",
)
_WIDE = 400


def _pending_tailoring_count(output: str) -> int:
    line = next(line for line in output.splitlines() if "Pending tailoring" in line)
    return int(re.findall(r"\d+", line)[-1])


def test_status_pending_tailoring_counts_only_jobs_run_tailor_would_select(tmp_db, seed_job, tmp_path, monkeypatch):
    for name in _APP_DIR_PATHS:
        monkeypatch.setattr(config, name, tmp_path / getattr(config, name).name)
    monkeypatch.setattr(cli, "console", Console(width=_WIDE))
    conn = tmp_db()
    untailored = {"tailored_resume_path": None, "cover_letter_path": None, "fit_score": 9}
    seed_job(conn, title="Queued", tailor_attempts=0, **untailored)
    seed_job(conn, title="Exhausted", tailor_attempts=MAX_TAILOR_ATTEMPTS, **untailored)

    result = CliRunner().invoke(cli.app, ["status"])

    assert result.exit_code == 0, result.output
    assert _pending_tailoring_count(result.output) == 1
