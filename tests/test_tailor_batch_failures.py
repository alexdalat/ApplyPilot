"""How a tailor batch handles failures that are not about the job: DB flush errors and Claude CLI outages."""

import shutil
import sqlite3

import pytest

from applypilot import config, database
from applypilot.scoring import tailor
from applypilot.scoring.master_resume import load_master
from test_master_tailor import FIXTURE, FakeLLM, entry_json, reply

PROFILE = {"personal": {"full_name": "Jane Doe"}}
SCORED = "scored"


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
