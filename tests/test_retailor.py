"""Re-tailoring tailored jobs from a changed master resume."""

import os
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from applypilot import config
from applypilot.scoring import tailor
from applypilot.scoring.master_resume import load_master
from test_master_tailor import FIXTURE, FakeLLM, entry_json, needs_tex, reply
from test_posting_expiry import expired_posting

MASTER_MTIME = datetime(2026, 11, 29, 12, tzinfo=UTC).timestamp()
BEFORE_MASTER = "2026-11-27T22:57:35.123155+00:00"
AFTER_MASTER = "2026-11-29T13:00:00.000000+00:00"
OLD_RESUME = "Jane Doe\nOld tailored resume text\n"
PROFILE = {"personal": {"full_name": "Jane Doe"}}


@pytest.fixture
def env(tmp_db, tmp_path, monkeypatch):
    master = tmp_path / "master_resume.tex"
    shutil.copy(FIXTURE, master)
    os.utime(master, (MASTER_MTIME, MASTER_MTIME))
    monkeypatch.setattr(tailor, "MASTER_RESUME_PATH", master)
    monkeypatch.setattr(tailor, "TAILORED_DIR", tmp_path)
    monkeypatch.setattr(config, "RESUME_PDF_DIR", tmp_path / "resumes")
    monkeypatch.setattr(tailor, "load_profile", lambda: PROFILE)
    return tmp_db()


@pytest.fixture
def tailored(env, seed_job, tmp_path):
    """Seed a tailored job whose resume .txt sits where the tailor would write it."""

    def _seed(**overrides) -> dict:
        row = {"title": "Machine Learning Engineer", "fit_score": 9, "full_description": "Train PyTorch models.",
               "state": "ready_to_apply", "tailored_at": BEFORE_MASTER, "cover_letter_path": "/tmp/cl.txt",
               "cover_attempts": 1, **overrides}
        url = f"https://example.com/job/{overrides['url_suffix']}"  # the URL seed_job builds
        path = tmp_path / f"{tailor._file_prefix({**row, 'url': url}, PROFILE)}.txt"
        path.write_text(OLD_RESUME, encoding="utf-8")
        return seed_job(env, tailored_resume_path=str(path), **row)

    return _seed


def _row(conn, url: str) -> dict:
    return dict(conn.execute("SELECT * FROM jobs WHERE url = ?", (url,)).fetchone())


def _use_llm(monkeypatch, llm: FakeLLM) -> None:
    monkeypatch.setattr(tailor, "ClaudeCliClient", lambda: llm)


def test_stale_selection_takes_only_unapplied_jobs_tailored_before_the_master_changed(env, tailored):
    stale = tailored(url_suffix="stale")["url"]
    tailored(url_suffix="fresh", tailored_at=AFTER_MASTER)
    tailored(url_suffix="sent", state="applied")

    assert [job["url"] for job in tailor._retailor_jobs(env, None)] == [stale]


def test_a_named_job_is_retailored_even_when_tailored_after_the_master(env, tailored):
    url = tailored(url_suffix="fresh", tailored_at=AFTER_MASTER)["url"]

    assert [job["url"] for job in tailor._retailor_jobs(env, [url])] == [url]


def test_legacy_docx_tailoring_is_not_retailored(env, tailored, seed_job, tmp_path):
    tailored(url_suffix="master-era")
    legacy = seed_job(env, url_suffix="legacy", state="ready_to_apply", tailored_at=BEFORE_MASTER,
                      tailored_resume_path=str(tmp_path / "Jane_Doe_old.docx"))["url"]

    assert legacy not in [job["url"] for job in tailor._retailor_jobs(env, None)]
    with pytest.raises(ValueError, match="Not re-tailorable"):
        tailor.run_retailoring([legacy])


def test_naming_an_applied_job_raises(env, tailored):
    url = tailored(url_suffix="sent", state="applied")["url"]

    with pytest.raises(ValueError, match="Not re-tailorable"):
        tailor.run_retailoring([url])


def test_nothing_stale_retailors_nothing(env, tailored):
    tailored(url_suffix="fresh", tailored_at=AFTER_MASTER)

    assert tailor.run_retailoring()["approved"] == 0


@needs_tex
def test_failed_retailor_keeps_the_previous_resume_state_and_cover_letter(env, tailored, monkeypatch):
    master = load_master(FIXTURE)
    url = tailored(url_suffix="bad")["url"]
    # Never fits, so the tailor writes its last draft over the .txt before giving up.
    _use_llm(monkeypatch, FakeLLM(reply(entry_json(master, "ios-virtual-location", [1]))))

    result = tailor.run_retailoring([url])

    row = _row(env, url)
    assert result["failed"] == 1
    assert Path(row["tailored_resume_path"]).read_text(encoding="utf-8") == OLD_RESUME
    assert (row["state"], row["tailored_at"], row["cover_letter_path"]) == ("ready_to_apply", BEFORE_MASTER, "/tmp/cl.txt")


@needs_tex
def test_approved_retailor_replaces_the_resume_and_clears_the_cover_letter(env, tailored, monkeypatch):
    master = load_master(FIXTURE)
    url = tailored(url_suffix="good")["url"]
    _use_llm(monkeypatch, FakeLLM(reply(
        entry_json(master, "peregrine-technologies", [0, 1, 2]),
        entry_json(master, "path-tracer", [0, 1]),
    )))

    result = tailor.run_retailoring([url])

    row = _row(env, url)
    assert result["approved"] == 1
    assert "Monte Carlo path tracer" in Path(row["tailored_resume_path"]).read_text(encoding="utf-8")
    assert row["state"] == "tailored"
    assert row["tailored_at"] > BEFORE_MASTER
    assert (row["cover_letter_path"], row["cover_letter_at"], row["cover_attempts"]) == (None, None, 0)


def test_a_batch_retailor_skips_an_expired_job(env, tailored, posting_retention):
    tailored(url_suffix="expired", **expired_posting())
    fresh = tailored(url_suffix="fresh")["url"]

    assert [job["url"] for job in tailor._retailor_jobs(env, None)] == [fresh]


def test_a_named_retailor_still_takes_an_expired_job(env, tailored, posting_retention):
    url = tailored(url_suffix="expired", tailored_at=AFTER_MASTER, **expired_posting())["url"]

    assert [job["url"] for job in tailor._retailor_jobs(env, [url])] == [url]
