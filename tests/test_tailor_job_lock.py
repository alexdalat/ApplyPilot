"""The per-job tailoring lock: a job another process is tailoring is skipped, spending nothing."""

import shutil
from pathlib import Path

import pytest

from applypilot import config
from applypilot.dashboard.locks import try_lock
from applypilot.dashboard.paths import job_id
from applypilot.scoring import tailor
from applypilot.scoring.master_resume import load_master
from test_master_tailor import FIXTURE, FakeLLM, entry_json, needs_tex, reply

PROFILE = {"personal": {"full_name": "Jane Doe"}}
BEFORE_MASTER = "2000-01-01T00:00:00+00:00"
OLD_RESUME = "Jane Doe\nOld tailored resume text\n"


@pytest.fixture
def env(tmp_db, tmp_path, monkeypatch):
    master = tmp_path / "master_resume.tex"
    shutil.copy(FIXTURE, master)
    monkeypatch.setattr(tailor, "MASTER_RESUME_PATH", master)
    monkeypatch.setattr(tailor, "TAILORED_DIR", tmp_path / "tailored")
    monkeypatch.setattr(config, "RESUME_PDF_DIR", tmp_path / "resumes")
    monkeypatch.setattr(tailor, "load_profile", lambda: PROFILE)
    return tmp_db()


def _held_elsewhere(url: str):
    """The job's lock file locked through a separate open file, as another process holds it."""
    return try_lock(config.APP_DIR / tailor.JOB_LOCKS_DIR / f"tailor-{job_id(url)}.lock")


def _invalid_reply() -> dict:
    """A selection that never validates, so a tailored job ends failed_fit without a LaTeX render."""
    return reply(entry_json(load_master(FIXTURE), "path-tracer", [0], rewrite={0: "Rendered **9999** scenes"}))


def _attempts(conn, url: str) -> int:
    return conn.execute("SELECT tailor_attempts FROM jobs WHERE url = ?", (url,)).fetchone()[0] or 0


def test_job_lock_refuses_a_second_holder(env):
    url = "https://example.com/job/locked"

    with tailor.job_lock(url), pytest.raises(tailor.JobBusy), tailor.job_lock(url):
        pass


def test_job_lock_is_free_again_once_released(env):
    url = "https://example.com/job/released"
    with tailor.job_lock(url):
        pass

    with tailor.job_lock(url):
        pass


def test_run_tailoring_skips_a_job_another_process_is_tailoring(env, seed_job, monkeypatch):
    busy = seed_job(env, url_suffix="busy", company="busy-co", state="scored", tailored_resume_path=None,
                    cover_letter_path=None)["url"]
    free = seed_job(env, url_suffix="free", company="free-co", state="scored", tailored_resume_path=None,
                    cover_letter_path=None)["url"]
    llm = FakeLLM(_invalid_reply())
    monkeypatch.setattr(tailor, "ClaudeCliClient", lambda: llm)

    with _held_elsewhere(busy):
        tailor.run_tailoring(limit=10, max_age_days=0)

    assert (_attempts(env, busy), _attempts(env, free)) == (0, 1)


@pytest.fixture
def stale_tailored(env, seed_job, tmp_path):
    row = {"title": "Machine Learning Engineer", "fit_score": 9, "full_description": "Train PyTorch models.",
           "state": "ready_to_apply", "tailored_at": BEFORE_MASTER, "cover_letter_path": None}
    url = "https://example.com/job/retailor"
    path = tailor.TAILORED_DIR / f"{tailor._file_prefix({**row, 'url': url}, PROFILE)}.txt"
    path.parent.mkdir(parents=True)
    path.write_text(OLD_RESUME, encoding="utf-8")
    return seed_job(env, url=url, tailored_resume_path=str(path), **row)


def test_run_retailoring_reports_a_job_another_process_holds_as_kept(env, stale_tailored, monkeypatch):
    llm = FakeLLM(_invalid_reply())
    monkeypatch.setattr(tailor, "ClaudeCliClient", lambda: llm)

    with _held_elsewhere(stale_tailored["url"]):
        result = tailor.run_retailoring([stale_tailored["url"]])

    assert result["kept"] == {stale_tailored["url"]: tailor.BUSY_REASON}
    assert llm.prompts == []


def test_run_retailoring_says_why_a_failed_fit_kept_the_previous_resume(env, stale_tailored, monkeypatch):
    monkeypatch.setattr(tailor, "ClaudeCliClient", lambda: FakeLLM(_invalid_reply()))

    result = tailor.run_retailoring([stale_tailored["url"]])

    assert result["approved"] == 0
    assert result["kept"][stale_tailored["url"]].startswith("failed_fit: ")


@needs_tex
def test_run_retailoring_without_locking_works_while_the_caller_holds_the_lock(env, stale_tailored, monkeypatch):
    master = load_master(FIXTURE)
    monkeypatch.setattr(tailor, "ClaudeCliClient", lambda: FakeLLM(reply(
        entry_json(master, "peregrine-technologies", [0, 1, 2]),
        entry_json(master, "path-tracer", [0, 1]),
    )))

    with tailor.job_lock(stale_tailored["url"]):
        result = tailor.run_retailoring([stale_tailored["url"]], lock_jobs=False)

    assert (result["approved"], result["kept"]) == (1, {})
    assert Path(stale_tailored["tailored_resume_path"]).read_text(encoding="utf-8") != OLD_RESUME
