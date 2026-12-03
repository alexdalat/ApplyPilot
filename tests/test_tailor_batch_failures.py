"""What a tailor batch takes on and how it handles failures that are not about the job (DB flush, Claude CLI outages)."""

import shutil
import sqlite3
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from applypilot import config, database
from applypilot.claude_cli import ClaudeCliError
from applypilot.scoring import tailor
from applypilot.scoring.master_resume import load_master
from test_master_tailor import FIXTURE, FakeLLM, entry_json, needs_tex, reply

PROFILE = {"personal": {"full_name": "Jane Doe"}}
SCORED = "scored"
AGE_WINDOW_DAYS = 14
OLD_RESUME = "Jane Doe\nOld tailored resume text\n"
SENT_COVER_LETTER = "/tmp/cl.txt"


@pytest.fixture
def env(tmp_db, tmp_path, monkeypatch):
    master = tmp_path / "master_resume.tex"
    shutil.copy(FIXTURE, master)
    monkeypatch.setattr(tailor, "MASTER_RESUME_PATH", master)
    monkeypatch.setattr(tailor, "TAILORED_DIR", tmp_path / "tailored")
    monkeypatch.setattr(config, "RESUME_PDF_DIR", tmp_path / "resumes")
    monkeypatch.setattr(tailor, "load_profile", lambda: PROFILE)
    return tmp_db()


@pytest.fixture
def pending(env, seed_job):
    def _seed(suffix: str, fit_score: int = 9) -> str:
        return seed_job(env, url_suffix=suffix, company=f"employer-{suffix}", fit_score=fit_score,
                        state=SCORED, tailored_resume_path=None, cover_letter_path=None)["url"]

    return _seed


def _invalid_reply() -> dict:
    """A selection that never validates, so the job ends failed_fit without a LaTeX render."""
    master = load_master(FIXTURE)
    return reply(entry_json(master, "path-tracer", [0], rewrite={0: "Rendered **9999** scenes"}))


def _row(url: str) -> dict:
    """Read through a separate connection so only committed data counts."""
    other = sqlite3.connect(database.DB_PATH)
    other.row_factory = sqlite3.Row
    try:
        return dict(other.execute("SELECT state, tailor_attempts FROM jobs WHERE url = ?", (url,)).fetchone())
    finally:
        other.close()


class Raising:
    def __init__(self, error: Exception):
        self.error = error

    def chat(self, messages, temperature=0.0, max_tokens=4096):
        raise self.error


def _clients(monkeypatch, *clients) -> None:
    """One client per tailored job, in the order the batch takes them."""
    queue = list(clients)
    monkeypatch.setattr(tailor, "ClaudeCliClient", lambda: queue.pop(0))


def test_failed_db_flush_raises_instead_of_reporting_the_batch_as_saved(env, pending, monkeypatch):
    first = pending("first", fit_score=9)
    second = pending("second", fit_score=8)

    class DeletesSecondJob(FakeLLM):
        """Another process removes the second job while the batch is tailoring."""

        def chat(self, messages, temperature=0.0, max_tokens=4096):
            other = sqlite3.connect(database.DB_PATH)
            other.execute("DELETE FROM jobs WHERE url = ?", (second,))
            other.commit()
            other.close()
            return super().chat(messages, temperature, max_tokens)

    _clients(monkeypatch, DeletesSecondJob(_invalid_reply()), FakeLLM(_invalid_reply()))

    with pytest.raises(ValueError, match="Job not found"):
        tailor.run_tailoring(limit=10, max_age_days=0)
    assert _row(first) == {"state": SCORED, "tailor_attempts": 0}


@pytest.mark.parametrize("error", [
    ClaudeCliError("claude CLI returned an error: usage limit reached"),
    subprocess.TimeoutExpired(cmd="claude", timeout=600),
], ids=["usage-limit", "timeout"])
def test_cli_outage_aborts_the_batch_without_spending_a_tailor_attempt(env, pending, monkeypatch, error):
    url = pending("only")
    _clients(monkeypatch, Raising(error))

    with pytest.raises(type(error)):
        tailor.run_tailoring(limit=10, max_age_days=0)
    assert _row(url) == {"state": SCORED, "tailor_attempts": 0}


def test_cli_outage_keeps_results_already_in_hand_and_skips_the_rest(env, pending, monkeypatch):
    done = pending("done", fit_score=9)
    hit = pending("hit", fit_score=8)
    untouched = pending("untouched", fit_score=7)
    _clients(monkeypatch, FakeLLM(_invalid_reply()), Raising(ClaudeCliError("usage limit reached")),
             FakeLLM(_invalid_reply()))

    with pytest.raises(ClaudeCliError):
        tailor.run_tailoring(min_score=7, limit=10, max_age_days=0)
    assert _row(done) == {"state": "tailor_failed", "tailor_attempts": 1}
    assert _row(hit) == {"state": SCORED, "tailor_attempts": 0}
    assert _row(untouched) == {"state": SCORED, "tailor_attempts": 0}


def test_cli_output_that_is_not_json_aborts_instead_of_becoming_model_feedback(env, pending, monkeypatch):
    url = pending("only")

    def fake_run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 0, stdout="Claude is temporarily unavailable", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    with pytest.raises(ClaudeCliError, match="not JSON"):
        tailor.run_tailoring(limit=10, max_age_days=0)
    assert _row(url) == {"state": SCORED, "tailor_attempts": 0}


def test_cli_outage_in_a_parallel_batch_spends_no_tailor_attempts(env, pending, monkeypatch):
    urls = [pending("a"), pending("b")]
    _clients(monkeypatch, Raising(ClaudeCliError("usage limit reached")), Raising(ClaudeCliError("usage limit reached")))

    with pytest.raises(ClaudeCliError):
        tailor.run_tailoring(limit=10, max_age_days=0, workers=2)
    assert [_row(url) for url in urls] == [{"state": SCORED, "tailor_attempts": 0}] * 2


def test_job_keyed_by_ats_slug_counts_toward_the_per_company_cap(env, pending, seed_job, monkeypatch):
    monkeypatch.setitem(config.DEFAULTS, "max_tailored_per_company", 1)
    seed_job(env, url_suffix="acme-done", company=None, site="linkedin", state="tailored",
             application_url="https://job-boards.greenhouse.io/acme/jobs/1")
    url = seed_job(env, url_suffix="acme-next", company=None, site="linkedin", state=SCORED,
                   application_url="https://job-boards.greenhouse.io/acme/jobs/2",
                   tailored_resume_path=None, cover_letter_path=None)["url"]
    _clients(monkeypatch, FakeLLM(_invalid_reply()))

    tailor.run_tailoring(limit=10, max_age_days=AGE_WINDOW_DAYS)

    assert _row(url) == {"state": SCORED, "tailor_attempts": 0}


def test_tailored_job_discovered_before_the_age_window_does_not_count_toward_the_cap(
    env, pending, seed_job, monkeypatch,
):
    monkeypatch.setitem(config.DEFAULTS, "max_tailored_per_company", 1)
    cutoff = datetime.now(timezone.utc) - timedelta(days=AGE_WINDOW_DAYS)
    # Same calendar date as the cutoff but earlier, so only a timestamp comparison (not a string one) excludes it.
    before_window = cutoff.replace(hour=0, minute=0, second=0, microsecond=0)
    seed_job(env, url_suffix="acme-old", company="acme", state="tailored", discovered_at=before_window.isoformat())
    url = seed_job(env, url_suffix="acme-new", company="acme", state=SCORED,
                   tailored_resume_path=None, cover_letter_path=None)["url"]
    _clients(monkeypatch, FakeLLM(_invalid_reply()))

    tailor.run_tailoring(limit=10, max_age_days=AGE_WINDOW_DAYS)

    assert _row(url) == {"state": "tailor_failed", "tailor_attempts": 1}


@needs_tex
def test_retailor_leaves_a_job_that_was_applied_to_meanwhile_as_applied(env, seed_job, monkeypatch):
    row = {"url": "https://example.com/job/raced", "title": "Machine Learning Engineer", "site": "linkedin"}
    resume = tailor.TAILORED_DIR / f"{tailor._file_prefix(row, PROFILE)}.txt"
    resume.parent.mkdir(parents=True)
    resume.write_text(OLD_RESUME, encoding="utf-8")
    url = seed_job(env, url_suffix="raced", title=row["title"], state="ready_to_apply",
                   full_description="Train PyTorch models.", tailored_resume_path=str(resume),
                   tailored_at="2026-11-27T22:57:35+00:00", cover_letter_path=SENT_COVER_LETTER)["url"]
    master = load_master(FIXTURE)

    class AppliedMeanwhile(FakeLLM):
        """The apply process submits the job while re-tailoring is still talking to the model."""

        def chat(self, messages, temperature=0.0, max_tokens=4096):
            other = sqlite3.connect(database.DB_PATH)
            other.execute("UPDATE jobs SET state = 'applied', apply_status = 'applied' WHERE url = ?", (url,))
            other.commit()
            other.close()
            return super().chat(messages, temperature, max_tokens)

    _clients(monkeypatch, AppliedMeanwhile(reply(
        entry_json(master, "peregrine-technologies", [0, 1, 2]),
        entry_json(master, "path-tracer", [0, 1]),
    )))

    result = tailor.run_retailoring([url])

    other = sqlite3.connect(database.DB_PATH)
    state, cover = other.execute("SELECT state, cover_letter_path FROM jobs WHERE url = ?", (url,)).fetchone()
    other.close()
    assert (state, cover) == ("applied", SENT_COVER_LETTER)
    assert resume.read_text(encoding="utf-8") == OLD_RESUME
    assert (result["approved"], result["skipped"]) == (0, 1)


@needs_tex
def test_retailor_replaces_the_resume_of_a_manual_apply_job_that_did_not_change_meanwhile(env, seed_job, monkeypatch):
    row = {"url": "https://example.com/job/manual", "title": "Machine Learning Engineer", "site": "linkedin"}
    resume = tailor.TAILORED_DIR / f"{tailor._file_prefix(row, PROFILE)}.txt"
    resume.parent.mkdir(parents=True)
    resume.write_text(OLD_RESUME, encoding="utf-8")
    url = seed_job(env, url_suffix="manual", title=row["title"], state="ready_to_apply", apply_status="manual",
                   full_description="Train PyTorch models.", tailored_resume_path=str(resume),
                   tailored_at="2026-11-27T22:57:35+00:00", cover_letter_path=SENT_COVER_LETTER)["url"]
    master = load_master(FIXTURE)
    _clients(monkeypatch, FakeLLM(reply(
        entry_json(master, "peregrine-technologies", [0, 1, 2]),
        entry_json(master, "path-tracer", [0, 1]),
    )))

    result = tailor.run_retailoring([url])

    other = sqlite3.connect(database.DB_PATH)
    state, cover = other.execute("SELECT state, cover_letter_path FROM jobs WHERE url = ?", (url,)).fetchone()
    other.close()
    assert (state, cover) == ("tailored", None)
    assert resume.read_text(encoding="utf-8") != OLD_RESUME
    assert (result["approved"], result["skipped"]) == (1, 0)
