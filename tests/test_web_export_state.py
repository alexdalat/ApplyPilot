"""Dashboard stage and tab follow the canonical `state` and the configured funnel min_score."""

import json
from pathlib import Path

import pytest

from applypilot import config
from applypilot.dashboard import cards
from applypilot.database import get_jobs_by_stage
from applypilot.scoring.tailor import MAX_ATTEMPTS, _mark_tailor_result

MASTER = Path(__file__).parent / "fixtures" / "master_resume_sample.tex"
COVER_LETTER_PDF = Path(__file__).parent / "fixtures" / "skill_match" / "Jane_Doe_Software_Engineer_c2db09a6_CL.pdf"
UNTAILORED = {"tailored_resume_path": None, "cover_letter_path": None}


@pytest.fixture
def conn(tmp_db, tmp_path, monkeypatch):
    # A tailored job's card names its documents after the candidate and compares its age with the master's.
    profile = tmp_path / "profile.json"
    profile.write_text(json.dumps({"personal": {"full_name": "Jane Doe"}}), encoding="utf-8")
    monkeypatch.setattr(config, "PROFILE_PATH", profile)
    monkeypatch.setattr(config, "MASTER_RESUME_PATH", MASTER)
    return tmp_db()


def _card(title: str) -> dict:
    return next(job for job in cards.pipeline_snapshot()["jobs"] if job["title"] == title)


def _stage_tab(title: str) -> tuple[str, str]:
    card = _card(title)
    return card["stage"], card["tab"]


def test_job_scored_below_min_score_is_archived(conn, seed_job):
    below = config.DEFAULTS["min_score"] - 1
    seed_job(conn, title="Below", fit_score=below, state="enriched", **UNTAILORED)

    assert _stage_tab("Below") == ("scored", "archive")


def test_job_scored_at_min_score_is_to_tailor(conn, seed_job):
    seed_job(conn, title="At", fit_score=config.DEFAULTS["min_score"], state="scored", **UNTAILORED)

    assert _stage_tab("At") == ("scored_high", "active")


def test_job_at_min_score_without_an_application_url_is_active_with_no_apply_link(conn, seed_job):
    seed_job(conn, title="Easy Apply", fit_score=config.DEFAULTS["min_score"], state="scored",
             application_url=None, **UNTAILORED)

    assert _stage_tab("Easy Apply") == ("manual_only", "active")
    assert cards.pipeline_snapshot()["stages"]["manual_only"]["label"] == "No apply link"


def test_job_below_min_score_without_an_application_url_stays_archived(conn, seed_job):
    seed_job(conn, title="Weak", fit_score=config.DEFAULTS["min_score"] - 1, state="scored",
             application_url=None, **UNTAILORED)

    assert _stage_tab("Weak")[1] == "archive"


def test_archived_high_scoring_job_is_on_the_archive_tab(conn, seed_job):
    seed_job(conn, title="Stale", fit_score=9, state="archived", **UNTAILORED)

    assert _stage_tab("Stale") == ("archived", "archive")


def test_archived_job_with_a_cover_letter_is_archived_and_score_gated(conn, seed_job):
    seed_job(conn, title="Stale letter", fit_score=9, state="archived",
             tailored_resume_path=None, cover_letter_path=str(COVER_LETTER_PDF))

    card = _card("Stale letter")
    assert (card["stage"], card["tab"], card["alwaysShown"]) == ("archived", "archive", False)


def test_low_score_state_is_archived_whatever_the_score(conn, seed_job):
    seed_job(conn, title="Low", fit_score=9, state="low_score", **UNTAILORED)

    assert _stage_tab("Low") == ("scored", "archive")


def test_tailor_failed_job_with_attempts_used_up_is_archived(conn, seed_job):
    seed_job(conn, title="Unfit", fit_score=9, state="tailor_failed", tailor_attempts=MAX_ATTEMPTS, **UNTAILORED)

    assert _stage_tab("Unfit") == ("tailor_failed", "archive")


def test_tailor_failed_job_with_retries_left_stays_to_tailor(conn, seed_job):
    url = seed_job(conn, title="Retry", fit_score=9, state="scored", **UNTAILORED)["url"]
    _mark_tailor_result(conn, url, "failed_fit", None)
    conn.commit()

    assert url in {job["url"] for job in get_jobs_by_stage(conn, "pending_tailor")}
    assert _stage_tab("Retry") == ("scored_high", "active")


def test_applied_job_later_archived_stays_on_the_applied_tab(conn, seed_job):
    seed_job(conn, title="Done", fit_score=9, state="archived", apply_status="applied",
             applied_at="2026-11-01T00:00:00+00:00", **UNTAILORED)

    assert _stage_tab("Done") == ("applied", "applied")


def test_scored_stage_label_names_the_configured_threshold(conn):
    stages = cards.pipeline_snapshot()["stages"]

    assert stages["scored"]["label"] == f"Scored <{config.DEFAULTS['min_score']}"


@pytest.mark.parametrize(
    "overrides",
    [{}, {"apply_category": "manual_only"}, {"eligibility": "non_us_only"}],
    ids=["plain", "manual-category", "non-us"],
)
def test_manual_application_with_a_resume_is_on_the_active_tab(conn, seed_job, overrides):
    seed_job(conn, title="By hand", fit_score=None, state="manual_only", apply_status="manual",
             application_url=None, tailored_resume_path="/resumes/by-hand.txt", cover_letter_path=None,
             tailored_at="2026-12-01T12:00:00+00:00", **overrides)

    card = _card("By hand")

    assert (card["stage"], card["tab"], card["alwaysShown"]) == ("apply_manually", "active", True)


def test_manual_only_job_at_min_score_without_a_resume_is_active(conn, seed_job):
    seed_job(conn, title="No resume", fit_score=config.DEFAULTS["min_score"], state="manual_only",
             apply_category="manual_only", **UNTAILORED)

    assert _stage_tab("No resume") == ("manual_only", "active")


def test_manual_only_job_below_min_score_stays_archived(conn, seed_job):
    seed_job(conn, title="No resume", fit_score=config.DEFAULTS["min_score"] - 1, state="manual_only",
             apply_category="manual_only", **UNTAILORED)

    assert _stage_tab("No resume") == ("manual_only", "archive")


@pytest.mark.parametrize(
    "overrides",
    [{"eligibility": "non_us_only"}, {"state": "archived"}, {"applied_at": "2026-11-01T00:00:00+00:00"}],
    ids=["non-us", "archived", "applied-elsewhere"],
)
def test_manual_only_good_fit_that_is_not_actionable_stays_out_of_active(conn, seed_job, overrides):
    seed_job(conn, title="No resume", fit_score=9, **{"state": "manual_only", **overrides},
             apply_category="manual_only", apply_status="manual", **UNTAILORED)

    assert _stage_tab("No resume")[1] != "active"


def test_an_applied_job_with_a_confirmation_email_is_on_the_applied_tab(conn, seed_job):
    seed_job(conn, title="Confirmed", state="responded", apply_status="applied",
             applied_at="2026-12-01T12:00:00+00:00", tracking_status="confirmation", **UNTAILORED)

    assert _stage_tab("Confirmed") == ("track_confirmation", "applied")
