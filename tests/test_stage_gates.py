"""Which jobs the tailor and cover stages take on, and what state their results leave a job in."""

import shutil
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from applypilot import config, database
from applypilot.claude_cli import ClaudeCliClient, ClaudeCliError
from applypilot.database import count_jobs_by_stage, current_state, get_jobs_by_stage, state_history, transition_state
from applypilot.pipeline import _count_pending
from applypilot.scoring import cover_letter as cl
from applypilot.scoring import pdf, tailor
from applypilot.scoring.master_resume import load_master
from applypilot.scoring.scorer import _flush_score_batch
from test_master_tailor import FIXTURE, FakeLLM, entry_json, reply

PROFILE = {"personal": {"full_name": "Jane Doe", "preferred_name": "Jane"}}
NOW = "2026-12-04T05:00:00+00:00"
MIN_SCORE = 8
AGE_WINDOW_DAYS = 14
NON_US = "non_us_only"
ELIGIBLE = "eligible"
APPLY_URL = "https://boards.greenhouse.io/acme/jobs/1"


def _untailored(conn, seed_job, suffix: str, state: str, **overrides) -> str:
    row = {"fit_score": 9, "eligibility": ELIGIBLE, "tailored_resume_path": None, "cover_letter_path": None}
    row.update(overrides)
    return seed_job(conn, url_suffix=suffix, company=f"employer-{suffix}", state=state, **row)["url"]


def _selected(conn, min_score: int = MIN_SCORE) -> set[str]:
    return {j["url"] for j in get_jobs_by_stage(conn, "pending_tailor", min_score=min_score, max_age_days=0)}


def _committed(url: str, columns: str = "state, tailor_attempts") -> dict:
    other = sqlite3.connect(database.DB_PATH)
    other.row_factory = sqlite3.Row
    try:
        return dict(other.execute(f"SELECT {columns} FROM jobs WHERE url = ?", (url,)).fetchone())
    finally:
        other.close()


def test_pending_tailor_takes_scored_and_tailor_failed_jobs_only(tmp_db, seed_job):
    conn = tmp_db()
    scored = _untailored(conn, seed_job, "scored", "scored")
    retry = _untailored(conn, seed_job, "retry", "tailor_failed", tailor_attempts=2)
    _untailored(conn, seed_job, "archived", "archived")
    _untailored(conn, seed_job, "rejected", "apply_failed", apply_status="failed", apply_attempts=99)

    assert _selected(conn) == {scored, retry}


def test_pending_tailor_below_the_default_threshold_reaches_a_low_score_job(tmp_db, seed_job):
    conn = tmp_db()
    low = _untailored(conn, seed_job, "seven", "low_score", fit_score=7)

    assert _selected(conn, min_score=7) == {low}


def _rescore(conn, url: str, score: int, eligibility: str) -> None:
    _flush_score_batch(conn, [{"url": url, "score": score, "keywords": "k", "reasoning": "r",
                               "eligibility": eligibility}], NOW)
    conn.commit()


def test_rescore_eligible_brings_a_non_us_archive_back_to_scored(tmp_db, seed_job):
    conn = tmp_db()
    url = _untailored(conn, seed_job, "abroad", "enriched", fit_score=2, eligibility=NON_US)
    transition_state(conn, url, "archived", reason="non_us_only employer/role", force=True)

    _rescore(conn, url, 9, ELIGIBLE)

    assert current_state(conn, url) == "scored"
    latest = state_history(conn, url)[0]
    assert (latest["from_state"], latest["to_state"]) == ("archived", "scored")
    assert "eligible" in latest["reason"]


def test_rescore_eligible_low_score_brings_a_non_us_archive_back_to_low_score(tmp_db, seed_job):
    conn = tmp_db()
    url = _untailored(conn, seed_job, "abroad-low", "archived", fit_score=2, eligibility=NON_US)

    _rescore(conn, url, MIN_SCORE - 1, ELIGIBLE)

    assert current_state(conn, url) == "low_score"


@pytest.mark.parametrize("stored_eligibility", [ELIGIBLE, None], ids=["eligible", "unscored-eligibility"])
def test_rescore_leaves_a_job_archived_for_another_reason_archived(tmp_db, seed_job, stored_eligibility):
    conn = tmp_db()
    url = _untailored(conn, seed_job, f"stale-{stored_eligibility}", "archived", eligibility=stored_eligibility)

    _rescore(conn, url, 9, ELIGIBLE)

    assert current_state(conn, url) == "archived"


def test_rescore_eligible_leaves_an_archived_job_that_was_already_tailored_archived(tmp_db, seed_job):
    conn = tmp_db()
    url = _untailored(conn, seed_job, "abroad-tailored", "archived", fit_score=2, eligibility=NON_US,
                      tailored_resume_path="/resumes/abroad.txt")

    _rescore(conn, url, 9, ELIGIBLE)

    assert current_state(conn, url) == "archived"


def test_rescore_non_us_again_keeps_the_job_archived(tmp_db, seed_job):
    conn = tmp_db()
    url = _untailored(conn, seed_job, "still-abroad", "archived", fit_score=2, eligibility=NON_US)

    _rescore(conn, url, 9, NON_US)

    assert current_state(conn, url) == "archived"


@pytest.mark.parametrize("missing", [None, ""], ids=["null", "empty"])
def test_pending_tailor_skips_a_job_without_an_application_url(tmp_db, seed_job, missing):
    conn = tmp_db()
    with_url = _untailored(conn, seed_job, "has-url", "scored", application_url=APPLY_URL)
    _untailored(conn, seed_job, "no-url", "scored", application_url=missing)

    assert _selected(conn) == {with_url}
    assert count_jobs_by_stage(conn, "pending_tailor", min_score=MIN_SCORE, max_age_days=0) == 1


def test_stream_pending_tailor_count_excludes_jobs_without_an_application_url(tmp_db, seed_job):
    conn = tmp_db()
    _untailored(conn, seed_job, "no-url", "scored", application_url=None)

    assert _count_pending("tailor", min_score=MIN_SCORE, max_age_days=0) == 0


def test_status_backlog_excludes_jobs_without_an_application_url(tmp_db, seed_job):
    conn = tmp_db()
    _untailored(conn, seed_job, "has-url", "scored", application_url=APPLY_URL)
    _untailored(conn, seed_job, "no-url", "scored", application_url=None)

    assert database.get_stats(conn)["untailored_eligible"] == 1


@pytest.fixture
def tailor_env(tmp_db, tmp_path, monkeypatch):
    master = tmp_path / "master_resume.tex"
    shutil.copy(FIXTURE, master)
    monkeypatch.setattr(tailor, "MASTER_RESUME_PATH", master)
    monkeypatch.setattr(tailor, "TAILORED_DIR", tmp_path / "tailored")
    monkeypatch.setattr(config, "RESUME_PDF_DIR", tmp_path / "resumes")
    monkeypatch.setattr(tailor, "load_profile", lambda: PROFILE)
    return tmp_db()


def _invalid_reply() -> dict:
    """A selection that never validates, so a tailored job ends failed_fit without a LaTeX render."""
    master = load_master(FIXTURE)
    return reply(entry_json(master, "path-tracer", [0], rewrite={0: "Rendered **9999** scenes"}))


def _fake_cli(monkeypatch) -> None:
    monkeypatch.setattr(tailor, "ClaudeCliClient", lambda: FakeLLM(_invalid_reply()))


def test_tailor_run_leaves_a_job_without_an_application_url_untouched(tailor_env, seed_job, monkeypatch):
    with_url = _untailored(tailor_env, seed_job, "has-url", "scored", application_url=APPLY_URL)
    no_url = _untailored(tailor_env, seed_job, "no-url", "scored", application_url=None)
    _fake_cli(monkeypatch)

    tailor.run_tailoring(limit=10, max_age_days=0)

    assert _committed(with_url) == {"state": "tailor_failed", "tailor_attempts": 1}
    assert _committed(no_url) == {"state": "scored", "tailor_attempts": 0}


def test_tailor_run_does_not_revive_an_archived_job(tailor_env, seed_job, monkeypatch):
    url = _untailored(tailor_env, seed_job, "archived", "archived")
    _fake_cli(monkeypatch)

    tailor.run_tailoring(limit=10, max_age_days=0)

    assert _committed(url) == {"state": "archived", "tailor_attempts": 0}


def test_tailor_cap_without_an_age_filter_counts_resumes_older_than_the_default_window(
    tailor_env, seed_job, monkeypatch,
):
    monkeypatch.setitem(config.DEFAULTS, "max_tailored_per_company", 1)
    old = (datetime.now(timezone.utc) - timedelta(days=AGE_WINDOW_DAYS + 6)).isoformat()
    seed_job(tailor_env, url_suffix="acme-old", company="acme", state="tailored", discovered_at=old)
    url = seed_job(tailor_env, url_suffix="acme-new", company="acme", state="scored",
                   tailored_resume_path=None, cover_letter_path=None)["url"]
    _fake_cli(monkeypatch)

    tailor.run_tailoring(limit=10, max_age_days=0)

    assert _committed(url) == {"state": "scored", "tailor_attempts": 0}


def test_missing_claude_binary_raises_a_cli_error(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))

    with pytest.raises(ClaudeCliError, match="not found"):
        ClaudeCliClient().ask("hi")


def test_missing_claude_binary_aborts_the_tailor_batch_as_an_outage(tailor_env, seed_job, tmp_path, monkeypatch):
    url = _untailored(tailor_env, seed_job, "only", "scored")
    job = get_jobs_by_stage(tailor_env, "pending_tailor", max_age_days=0)[0]
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    monkeypatch.setenv("PATH", str(empty_bin))

    results, outage = tailor._tailor_batch([job], load_master(tailor.MASTER_RESUME_PATH), PROFILE, workers=1)

    assert (results, type(outage)) == ([], ClaudeCliError)
    assert _committed(url) == {"state": "scored", "tailor_attempts": 0}


def test_missing_claude_binary_spends_no_tailor_attempt(tailor_env, seed_job, tmp_path, monkeypatch):
    url = _untailored(tailor_env, seed_job, "only", "scored")
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    monkeypatch.setenv("PATH", str(empty_bin))

    with pytest.raises(ClaudeCliError):
        tailor.run_tailoring(limit=10, max_age_days=0)

    assert _committed(url) == {"state": "scored", "tailor_attempts": 0}


def _applied_meanwhile(conn, seed_job, suffix: str) -> str:
    url = seed_job(conn, url_suffix=suffix, state="tailored", cover_letter_path=None)["url"]
    for state in ("ready_to_apply", "applying", "applied"):
        transition_state(conn, url, state)
    conn.execute("UPDATE jobs SET apply_status = 'applied' WHERE url = ?", (url,))
    conn.commit()
    return url


def test_cover_letter_written_after_apply_finished_leaves_the_job_applied(tmp_db, seed_job):
    conn = tmp_db()
    url = _applied_meanwhile(conn, seed_job, "raced-ok")

    cl._mark_cover_result(conn, url, "/x_CL.pdf")

    assert current_state(conn, url) == "applied"


def test_cover_letter_failure_after_apply_finished_leaves_the_job_applied(tmp_db, seed_job):
    conn = tmp_db()
    url = _applied_meanwhile(conn, seed_job, "raced-fail")

    cl._mark_cover_result(conn, url, None, error="validation failed")

    assert current_state(conn, url) == "applied"


@pytest.mark.parametrize("from_state", ["tailored", "cover_failed"])
def test_cover_letter_done_moves_the_job_to_ready_to_apply(tmp_db, seed_job, from_state):
    conn = tmp_db()
    url = seed_job(conn, state=from_state, cover_letter_path=None)["url"]

    cl._mark_cover_result(conn, url, "/x_CL.pdf")

    assert current_state(conn, url) == "ready_to_apply"


def test_cover_letter_failure_moves_a_tailored_job_to_cover_failed(tmp_db, seed_job):
    conn = tmp_db()
    url = seed_job(conn, state="tailored", cover_letter_path=None)["url"]

    cl._mark_cover_result(conn, url, None, error="validation failed")

    assert current_state(conn, url) == "cover_failed"


_SENT = (
    "At Acme I ran the build platform for fifty engineering teams, "
    "moving billions of operations across regions every single day with measured uptime. "
)
LETTER = "\n\n".join(["Dear Hiring Manager,", (_SENT * 4).strip(), (_SENT * 6).strip(),
                      (_SENT * 4).strip(), (_SENT * 2).strip(), "Jane"])


class LetterClient:
    def chat(self, messages, temperature=0.0, max_tokens=4096):
        return LETTER


@pytest.fixture
def cover_env(tmp_db, tmp_path, monkeypatch):
    monkeypatch.setattr(cl, "COVER_LETTER_DIR", tmp_path / "cover_letters")
    monkeypatch.setattr(cl, "load_profile", lambda: PROFILE)
    monkeypatch.setattr(cl, "get_client", lambda quality=False: LetterClient())
    monkeypatch.setattr(pdf, "render_pdf", lambda html, output_path, metadata=None: open(output_path, "wb").close())
    monkeypatch.setitem(config.DEFAULTS, "max_tailored_per_company", 1)
    return tmp_db()


def _pending_cover(conn, seed_job, tmp_path, suffix: str) -> str:
    resume = tmp_path / f"{suffix}_resume.txt"
    resume.write_text("Jane Doe\nTailored resume\n", encoding="utf-8")
    return seed_job(conn, url_suffix=suffix, company="acme", title="Software Engineer", state="tailored",
                    tailored_resume_path=str(resume), cover_letter_path=None)["url"]


def test_cover_cap_ignores_a_letter_discovered_earlier_on_the_cutoff_day(cover_env, seed_job, tmp_path):
    cutoff = datetime.now(timezone.utc) - timedelta(days=AGE_WINDOW_DAYS)
    # Same calendar date as the cutoff but earlier, so only a timestamp comparison (not a string one) excludes it.
    before_window = cutoff.replace(hour=0, minute=0, second=1, microsecond=0)
    seed_job(cover_env, url_suffix="acme-old", company="acme", state="ready_to_apply",
             cover_letter_path="/tmp/old_CL.pdf", discovered_at=before_window.isoformat())
    url = _pending_cover(cover_env, seed_job, tmp_path, "acme-new")

    cl.run_cover_letters(max_age_days=AGE_WINDOW_DAYS)

    assert _committed(url, "cover_attempts")["cover_attempts"] == 1


def test_cover_cap_without_an_age_filter_counts_letters_older_than_the_default_window(
    cover_env, seed_job, tmp_path,
):
    old = (datetime.now(timezone.utc) - timedelta(days=AGE_WINDOW_DAYS + 6)).isoformat()
    seed_job(cover_env, url_suffix="acme-old", company="acme", state="ready_to_apply",
             cover_letter_path="/tmp/old_CL.pdf", discovered_at=old)
    url = _pending_cover(cover_env, seed_job, tmp_path, "acme-new")

    cl.run_cover_letters(max_age_days=0)

    assert _committed(url, "cover_attempts")["cover_attempts"] == 0


def _unscored(conn, seed_job, suffix: str, state: str, **overrides) -> str:
    return _untailored(conn, seed_job, suffix, state, fit_score=None, eligibility=None, **overrides)


def test_pending_score_skips_a_job_past_the_score_driven_states(tmp_db, seed_job):
    conn = tmp_db()
    enriched = _unscored(conn, seed_job, "to-score", "enriched")
    _unscored(conn, seed_job, "by-hand", "manual_only", tailored_resume_path="/resumes/by-hand.txt")

    selected = {j["url"] for j in get_jobs_by_stage(conn, "pending_score", max_age_days=0)}

    assert selected == {enriched}


@pytest.mark.parametrize("state", ["manual_only", "applied"])
def test_rescore_non_us_leaves_a_job_past_scoring_in_its_state(tmp_db, seed_job, state):
    conn = tmp_db()
    url = _unscored(conn, seed_job, f"past-{state}", state, tailored_resume_path="/resumes/past.txt")

    _rescore(conn, url, 2, NON_US)

    assert current_state(conn, url) == state
    assert conn.execute("SELECT fit_score, eligibility FROM jobs WHERE url = ?", (url,)).fetchone()[:] == (2, NON_US)


def test_rescore_non_us_archives_a_job_still_in_scoring(tmp_db, seed_job):
    conn = tmp_db()
    url = _unscored(conn, seed_job, "abroad-new", "enriched")

    _rescore(conn, url, 2, NON_US)

    assert current_state(conn, url) == "archived"


TODAY = datetime.now(timezone.utc)
MONTH_AGO = TODAY - timedelta(days=30)
TEN_DAYS_AGO = TODAY - timedelta(days=10)
UNREADABLE_DATE = "March 3, 2026"


def _first_to_tailor(conn) -> str:
    return get_jobs_by_stage(conn, "pending_tailor", min_score=MIN_SCORE, max_age_days=0, limit=1)[0]["url"]


def test_pending_tailor_takes_a_job_posted_today_before_a_better_one_posted_a_month_ago(tmp_db, seed_job):
    conn = tmp_db()
    _untailored(conn, seed_job, "old-ten", "scored", fit_score=10,
                posted_at=MONTH_AGO.isoformat(), discovered_at=TODAY.isoformat())
    fresh = _untailored(conn, seed_job, "fresh-eight", "scored", fit_score=8,
                        posted_at=TODAY.isoformat(), discovered_at=TODAY.isoformat())

    assert _first_to_tailor(conn) == fresh


def test_pending_tailor_takes_the_higher_score_first_within_one_posting_day(tmp_db, seed_job):
    conn = tmp_db()
    _untailored(conn, seed_job, "late-eight", "scored", fit_score=8,
                posted_at="2026-12-04T22:00:00+00:00", discovered_at="2026-12-05T01:00:00+00:00")
    early = _untailored(conn, seed_job, "early-ten", "scored", fit_score=10,
                        posted_at="2026-12-04T01:00:00+00:00", discovered_at="2026-12-05T01:00:00+00:00")

    assert _first_to_tailor(conn) == early


def test_pending_tailor_places_a_job_without_posted_at_by_its_discovery(tmp_db, seed_job):
    conn = tmp_db()
    _untailored(conn, seed_job, "old-ten", "scored", fit_score=10,
                posted_at=MONTH_AGO.isoformat(), discovered_at=TODAY.isoformat())
    undated = _untailored(conn, seed_job, "undated-eight", "scored", fit_score=8,
                          posted_at=None, discovered_at=TODAY.isoformat())

    assert _first_to_tailor(conn) == undated


def test_pending_tailor_places_a_job_with_an_unreadable_posted_at_by_its_discovery(tmp_db, seed_job):
    conn = tmp_db()
    _untailored(conn, seed_job, "old-ten", "scored", fit_score=10,
                posted_at=MONTH_AGO.isoformat(), discovered_at=TODAY.isoformat())
    unreadable = _untailored(conn, seed_job, "unreadable-eight", "scored", fit_score=8,
                             posted_at=UNREADABLE_DATE, discovered_at=TODAY.isoformat())

    assert _first_to_tailor(conn) == unreadable


def test_pending_tailor_ignores_a_posted_at_later_than_discovery(tmp_db, seed_job):
    conn = tmp_db()
    _untailored(conn, seed_job, "future-ten", "scored", fit_score=10,
                posted_at=TODAY.isoformat(), discovered_at=TEN_DAYS_AGO.isoformat())
    found_today = _untailored(conn, seed_job, "today-eight", "scored", fit_score=8,
                              posted_at=None, discovered_at=TODAY.isoformat())

    assert _first_to_tailor(conn) == found_today
