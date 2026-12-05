"""Streaming-mode stage loops end once upstream is done and no runnable work remains."""

import threading

import pytest

from applypilot import config, pipeline

STAGE_FINISH_TIMEOUT_S = 5.0
FAST_POLL_S = 0.05
MIN_SCORE = 8
MAX_AGE_DAYS = 14


@pytest.fixture
def fast_poll(monkeypatch):
    monkeypatch.setattr(pipeline, "_STREAM_POLL_INTERVAL", FAST_POLL_S)


def _stream_stage(stage: str) -> tuple[bool, dict]:
    """Run one stage with every other stage already done; return (finished, result)."""
    tracker = pipeline._StageTracker()
    for other in pipeline.STAGE_ORDER:
        if other != stage:
            tracker.mark_done(other)
    stop = threading.Event()
    thread = threading.Thread(
        target=pipeline._run_stage_streaming,
        args=(stage, tracker, stop, MIN_SCORE, MAX_AGE_DAYS),
        daemon=True,
    )
    thread.start()
    thread.join(STAGE_FINISH_TIMEOUT_S)
    finished = not thread.is_alive()
    stop.set()
    thread.join(STAGE_FINISH_TIMEOUT_S)
    return finished and tracker.is_done(stage), tracker.get_results().get(stage, {})


def test_cover_stage_ends_when_only_already_applied_jobs_lack_a_letter(
    tmp_db, seed_job, tmp_path, monkeypatch, fast_poll,
):
    profile = tmp_path / "profile.json"
    profile.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(config, "PROFILE_PATH", profile)
    conn = tmp_db()
    seed_job(conn, state="applied", tailored_resume_path=str(tmp_path / "r.txt"),
             cover_letter_path=None)

    finished, _ = _stream_stage("cover")

    assert finished


def test_enrich_stage_ends_when_only_skipped_sites_are_unscraped(
    tmp_db, seed_job, fast_poll,
):
    from applypilot.enrichment.detail import SKIP_DETAIL_SITES

    conn = tmp_db()
    seed_job(conn, site=sorted(SKIP_DETAIL_SITES)[0], full_description=None)

    finished, _ = _stream_stage("enrich")

    assert finished


def test_pdf_stage_ends_when_every_tailored_resume_already_has_a_pdf(
    tmp_db, seed_job, tmp_path, monkeypatch, fast_poll,
):
    from applypilot.scoring import pdf

    tailored_dir = tmp_path / "tailored_resumes"
    pdf_dir = tmp_path / "resumes"
    tailored_dir.mkdir()
    pdf_dir.mkdir()
    monkeypatch.setattr(pdf, "TAILORED_DIR", tailored_dir)
    monkeypatch.setattr(config, "TAILORED_DIR", tailored_dir)
    monkeypatch.setattr(config, "RESUME_PDF_DIR", pdf_dir)
    resume = tailored_dir / "Ada_Lovelace_Engineer_abc123.txt"
    resume.write_text("resume", encoding="utf-8")
    (pdf_dir / "Ada_Lovelace_Engineer_abc123.pdf").write_bytes(b"%PDF-1.4")
    conn = tmp_db()
    seed_job(conn, tailored_resume_path=str(resume))

    finished, _ = _stream_stage("pdf")

    assert finished


def test_stage_whose_runner_keeps_failing_ends_with_the_error_once_upstream_is_done(
    tmp_db, seed_job, tmp_path, monkeypatch, fast_poll,
):
    from applypilot.scoring import tailor

    monkeypatch.setattr(tailor, "MASTER_RESUME_PATH", tmp_path / "missing_master.tex")
    conn = tmp_db()
    seed_job(conn, state="scored", tailored_resume_path=None, cover_letter_path=None)

    finished, result = _stream_stage("tailor")

    assert finished
    assert result["status"].startswith("error")
    assert "Master resume not found" in result["status"]
