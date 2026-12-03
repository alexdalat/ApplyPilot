import json

import pytest

from applypilot.wizard import init


def _answer_prompts(monkeypatch, *, prompt: dict[str, str] | None = None, confirm: dict[str, bool] | None = None):
    """Simulate the user: answer prompts whose text contains a key, else press Enter (take the default)."""
    prompt = prompt or {}
    confirm = confirm or {}

    def _pick(answers, text, default):
        for key, value in answers.items():
            if key in text:
                return value
        return default

    monkeypatch.setattr(init.Prompt, "ask", lambda text, *a, default="", **k: _pick(prompt, text, default))
    monkeypatch.setattr(init.Confirm, "ask", lambda text, *a, default=False, **k: _pick(confirm, text, default))


@pytest.fixture
def synced_master(tmp_path, monkeypatch):
    target = tmp_path / "sync" / "master.tex"
    target.parent.mkdir()
    target.write_text("ORIG", encoding="utf-8")
    link = tmp_path / "app" / "master_resume.tex"
    link.parent.mkdir()
    link.symlink_to(target)
    monkeypatch.setattr(init, "MASTER_RESUME_PATH", link)
    new = tmp_path / "new.tex"
    new.write_text("NEW", encoding="utf-8")
    return target, link, new


def test_replacing_symlinked_master_leaves_link_target_untouched(synced_master, monkeypatch):
    target, link, new = synced_master
    _answer_prompts(monkeypatch, prompt={"Resume file path": str(new)}, confirm={"Replace": True})

    init._setup_resume()

    assert target.read_text(encoding="utf-8") == "ORIG"
    assert not link.is_symlink()
    assert link.read_text(encoding="utf-8") == "NEW"


def test_existing_master_is_kept_by_default(synced_master, monkeypatch):
    target, link, new = synced_master
    _answer_prompts(monkeypatch, prompt={"Resume file path": str(new)})

    init._setup_resume()

    assert link.is_symlink()
    assert target.read_text(encoding="utf-8") == "ORIG"


def test_existing_profile_is_kept_by_default(tmp_path, monkeypatch):
    profile_path = tmp_path / "profile.json"
    existing = {"personal": {"full_name": "Ada", "portfolio_url": "https://ada.dev"}}
    profile_path.write_text(json.dumps(existing), encoding="utf-8")
    monkeypatch.setattr(init, "PROFILE_PATH", profile_path)
    _answer_prompts(monkeypatch, prompt={"Full name": "Someone Else"})

    returned = init._setup_profile()

    assert json.loads(profile_path.read_text(encoding="utf-8")) == existing
    assert returned == existing


def test_existing_env_is_kept_by_default(tmp_path, monkeypatch):
    env_path = tmp_path / ".env"
    env_path.write_text("GEMINI_API_KEY=g\nOPENAI_API_KEY=o\n", encoding="utf-8")
    monkeypatch.setattr(init, "ENV_PATH", env_path)
    _answer_prompts(monkeypatch, prompt={"Gemini API key": "new-key"})

    init._setup_ai_features()

    assert env_path.read_text(encoding="utf-8") == "GEMINI_API_KEY=g\nOPENAI_API_KEY=o\n"


def test_confirmed_env_replacement_writes_new_key(tmp_path, monkeypatch):
    env_path = tmp_path / ".env"
    env_path.write_text("GEMINI_API_KEY=old\n", encoding="utf-8")
    monkeypatch.setattr(init, "ENV_PATH", env_path)
    _answer_prompts(monkeypatch, prompt={"Gemini API key": "new-key"}, confirm={"Replace": True})

    init._setup_ai_features()

    assert "GEMINI_API_KEY=new-key" in env_path.read_text(encoding="utf-8").splitlines()


def test_env_survives_when_user_aborts_after_confirming_replace(tmp_path, monkeypatch):
    env_path = tmp_path / ".env"
    env_path.write_text("GEMINI_API_KEY=g\nOPENAI_API_KEY=o\n", encoding="utf-8")
    monkeypatch.setattr(init, "ENV_PATH", env_path)
    _answer_prompts(monkeypatch, confirm={"Replace": True})

    def _ctrl_c(text, *a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(init.Prompt, "ask", _ctrl_c)

    with pytest.raises(KeyboardInterrupt):
        init._setup_ai_features()

    assert env_path.read_text(encoding="utf-8") == "GEMINI_API_KEY=g\nOPENAI_API_KEY=o\n"


def test_profile_survives_when_user_aborts_after_confirming_replace(tmp_path, monkeypatch):
    profile_path = tmp_path / "profile.json"
    existing = {"personal": {"full_name": "Ada", "portfolio_url": "https://ada.dev"}}
    profile_path.write_text(json.dumps(existing), encoding="utf-8")
    monkeypatch.setattr(init, "PROFILE_PATH", profile_path)
    _answer_prompts(monkeypatch, confirm={"Replace": True})

    def _ctrl_c(text, *a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(init.Prompt, "ask", _ctrl_c)

    with pytest.raises(KeyboardInterrupt):
        init._setup_profile()

    assert json.loads(profile_path.read_text(encoding="utf-8")) == existing
