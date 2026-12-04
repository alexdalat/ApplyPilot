"""A re-tailor leaves the files apply reads untouched until it is approved and the job is still re-tailorable."""

import os
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from applypilot import config
from applypilot.scoring import tailor
from applypilot.scoring.master_resume import load_master
from test_master_tailor import FIXTURE, FakeLLM, entry_json, needs_tex, reply

MASTER_MTIME = datetime(2026, 11, 29, 12, tzinfo=UTC).timestamp()
BEFORE_MASTER = "2026-11-27T22:57:35.123155+00:00"
PROFILE = {"personal": {"full_name": "Jane Doe"}}
OLD = {
    ".txt": b"Jane Doe\nOld tailored resume text\n",
    ".tex": b"% old tailored tex\n",
    "_JOB.txt": b"Title: old job file\n",
    "_REPORT.json": b'{"status": "approved", "old": true}\n',
}
OLD_PDF = b"%PDF-1.4 old approved resume\n"


@pytest.fixture
def env(tmp_db, tmp_path, monkeypatch):
    master = tmp_path / "master_resume.tex"
    shutil.copy(FIXTURE, master)
    os.utime(master, (MASTER_MTIME, MASTER_MTIME))
    tailored_dir = tmp_path / "tailored_resumes"
    tailored_dir.mkdir()
    monkeypatch.setattr(tailor, "MASTER_RESUME_PATH", master)
    monkeypatch.setattr(tailor, "TAILORED_DIR", tailored_dir)
    monkeypatch.setattr(config, "RESUME_PDF_DIR", tmp_path / "resumes")
    monkeypatch.setattr(tailor, "load_profile", lambda: PROFILE)
    (tmp_path / "resumes").mkdir()
    return tmp_db()


@pytest.fixture
def tailored(env, seed_job):
    """Seed a ready_to_apply job with a complete previously approved file set on disk."""

    def _seed(suffix: str, description: str = "Train PyTorch models.") -> dict:
        row = {"title": "Machine Learning Engineer", "fit_score": 9, "full_description": description,
               "state": "ready_to_apply", "tailored_at": BEFORE_MASTER, "cover_letter_path": "/tmp/cl.txt",
               "cover_attempts": 1}
        url = f"https://example.com/job/{suffix}"  # the URL seed_job builds
        prefix = tailor._file_prefix({**row, "url": url, "site": "linkedin"}, PROFILE)
        for ending, data in OLD.items():
            (tailor.TAILORED_DIR / f"{prefix}{ending}").write_bytes(data)
        txt = tailor.TAILORED_DIR / f"{prefix}.txt"
        config.tailored_document(txt, "pdf").write_bytes(OLD_PDF)
        return seed_job(env, url_suffix=suffix, tailored_resume_path=str(txt), **row)

    return _seed


def _files(job: dict) -> dict[Path, bytes]:
    txt = Path(job["tailored_resume_path"])
    stem = str(txt.with_suffix(""))
    paths = [Path(f"{stem}{ending}") for ending in OLD] + [config.tailored_document(txt, "pdf")]
    return {p: p.read_bytes() for p in paths}


def _previous(job: dict) -> dict[Path, bytes]:
    txt = Path(job["tailored_resume_path"])
    stem = str(txt.with_suffix(""))
    files = {Path(f"{stem}{ending}"): data for ending, data in OLD.items()}
    files[config.tailored_document(txt, "pdf")] = OLD_PDF
    return files


def _all_files() -> set[Path]:
    return {p for d in (tailor.TAILORED_DIR, config.RESUME_PDF_DIR) for p in d.iterdir()}


def _row(conn, url: str) -> dict:
    return dict(conn.execute("SELECT * FROM jobs WHERE url = ?", (url,)).fetchone())


def _approving_llm() -> FakeLLM:
    master = load_master(FIXTURE)
    return FakeLLM(reply(
        entry_json(master, "peregrine-technologies", [0, 1, 2]),
        entry_json(master, "path-tracer", [0, 1]),
    ))


class ObservingLLM:
    """Delegates to a FakeLLM and runs `on_call` before each reply, i.e. during the LLM phase."""

    def __init__(self, inner: FakeLLM, on_call):
        self.inner = inner
        self.on_call = on_call

    def chat(self, messages, temperature=0.0, max_tokens=4096):
        self.on_call()
        return self.inner.chat(messages, temperature=temperature, max_tokens=max_tokens)


@needs_tex
def test_files_stay_at_the_previous_version_while_a_retailor_is_in_its_llm_phase(env, tailored, monkeypatch):
    jobs = [tailored("first"), tailored("second")]
    seen: list[bool] = []
    llm = ObservingLLM(_approving_llm(), lambda: seen.append(all(_files(j) == _previous(j) for j in jobs)))
    monkeypatch.setattr(tailor, "ClaudeCliClient", lambda: llm)

    result = tailor.run_retailoring([j["url"] for j in jobs])

    assert result["approved"] == 2
    assert len(seen) >= 2
    assert all(seen)


@needs_tex
def test_a_job_apply_acquires_during_the_retailor_keeps_its_previous_files_and_row(
    env, tailored, monkeypatch, tmp_path
):
    job = tailored("taken")
    before = _row(env, job["url"])

    def acquire():
        apply_conn = sqlite3.connect(tmp_path / "applypilot.db")
        apply_conn.execute("UPDATE jobs SET apply_status='in_progress', agent_id='worker-0' WHERE url=?",
                           (job["url"],))
        apply_conn.commit()
        apply_conn.close()

    monkeypatch.setattr(tailor, "ClaudeCliClient", lambda: ObservingLLM(_approving_llm(), acquire))

    result = tailor.run_retailoring([job["url"]])

    after = _row(env, job["url"])
    assert result["skipped"] == 1
    assert _files(job) == _previous(job)
    assert {k: after[k] for k in ("state", "tailored_at", "tailored_resume_path", "cover_letter_path")} == {
        k: before[k] for k in ("state", "tailored_at", "tailored_resume_path", "cover_letter_path")
    }
    assert _all_files() == set(_previous(job))


@needs_tex
def test_a_retailor_that_fails_the_fit_rules_leaves_every_file_as_it_was(env, tailored, monkeypatch, tmp_path):
    master = load_master(FIXTURE)
    job = tailored("too-short")
    # One bullet never reaches the minimum rendered lines, so the fit loop ends in failed_fit.
    monkeypatch.setattr(tailor, "ClaudeCliClient", lambda: FakeLLM(reply(entry_json(master, "ios-virtual-location", [1]))))

    result = tailor.run_retailoring([job["url"]])

    assert result["failed"] == 1
    assert _files(job) == _previous(job)
    assert _all_files() == set(_previous(job))


def test_a_retailor_that_never_passes_validation_leaves_every_file_as_it_was(env, tailored, monkeypatch, tmp_path):
    job = tailored("invalid")
    bad = reply({"id": "no-such-entry", "relevance": 8, "bullets": [{"index": 0, "text": "Made it up."}]})
    monkeypatch.setattr(tailor, "ClaudeCliClient", lambda: FakeLLM(bad))

    result = tailor.run_retailoring([job["url"]])

    assert result["failed"] == 1
    assert _files(job) == _previous(job)
    assert _all_files() == set(_previous(job))


@needs_tex
def test_an_interrupted_retailor_leaves_the_finished_jobs_files_and_no_temporary_files(
    env, tailored, monkeypatch, tmp_path
):
    jobs = [tailored("done"), tailored("interrupted", description="Build robots. INTERRUPT-HERE")]
    inner = _approving_llm()

    class InterruptedLLM:
        def chat(self, messages, temperature=0.0, max_tokens=4096):
            if "INTERRUPT-HERE" in messages[-1]["content"]:
                raise KeyboardInterrupt
            return inner.chat(messages, temperature=temperature, max_tokens=max_tokens)

    monkeypatch.setattr(tailor, "ClaudeCliClient", InterruptedLLM)

    with pytest.raises(KeyboardInterrupt):
        tailor.run_retailoring([j["url"] for j in jobs])

    assert inner.prompts, "the first job reached its LLM phase before the interrupt"
    for job in jobs:
        assert _files(job) == _previous(job)
    assert _all_files() == set(_previous(jobs[0])) | set(_previous(jobs[1]))


@needs_tex
def test_an_approved_retailor_ends_with_the_complete_new_set_and_no_temporary_files(
    env, tailored, monkeypatch, tmp_path
):
    job = tailored("approved")
    monkeypatch.setattr(tailor, "ClaudeCliClient", _approving_llm)

    result = tailor.run_retailoring([job["url"]])

    assert result["approved"] == 1
    files = _files(job)
    assert all(files[p] != old for p, old in _previous(job).items())
    txt = Path(job["tailored_resume_path"])
    assert "Monte Carlo path tracer" in txt.read_text(encoding="utf-8")
    assert files[config.tailored_document(txt, "pdf")].startswith(b"%PDF")
    assert b'"status": "approved"' in files[Path(str(txt.with_suffix("")) + "_REPORT.json")]
    assert _all_files() == set(_previous(job))
    assert _row(env, job["url"])["state"] == "tailored"
