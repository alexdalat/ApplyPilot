"""Scorer behaviors: the region pre-filter, the prompt's employer line, failure retries and the score_failed give-up."""

import pytest

from applypilot.scoring import scorer
from applypilot.scoring.scorer import MAX_SCORE_RETRIES, _check_ineligible, _flush_score_batch

OUT_OF_REGION = "out-of-region location"


def _job(location: str) -> dict:
    return {"title": "Software Engineer", "location": location, "full_description": "US role."}


@pytest.mark.parametrize("location", [
    "Albuquerque, New Mexico",
    "Santa Fe, New Mexico, United States",
    "Remote - United States (New Mexico)",
])
def test_new_mexico_locations_are_not_out_of_region(location):
    assert _check_ineligible(_job(location)) is None


@pytest.mark.parametrize("location", ["Mexico City, Mexico", "Guadalajara, México"])
def test_mexico_locations_stay_out_of_region(location):
    assert _check_ineligible(_job(location)).startswith(OUT_OF_REGION)


# ── Failure retries ─────────────────────────────────────────────────

NOW = "2026-12-03T05:00:00+00:00"
LLM_ERROR = "LLM error: 429"


def _seed_enriched(tmp_db, seed_job, attempts: int):
    conn = tmp_db()
    url = seed_job(conn, title="Software Engineer", state="enriched", fit_score=None,
                   tailored_resume_path=None, cover_letter_path=None,
                   score_attempts=attempts)["url"]
    return conn, url


def _fail_once(conn, url):
    _flush_score_batch(conn, [{"url": url, "score": None, "error": LLM_ERROR}], NOW)
    conn.commit()
    return dict(conn.execute(
        "SELECT state, score_attempts, score_error, score_next_retry_at FROM jobs WHERE url = ?",
        (url,),
    ).fetchone())


def test_final_allowed_failure_marks_the_job_score_failed(tmp_db, seed_job):
    conn, url = _seed_enriched(tmp_db, seed_job, attempts=MAX_SCORE_RETRIES - 1)
    row = _fail_once(conn, url)
    assert row["state"] == "score_failed"
    assert row["score_attempts"] == MAX_SCORE_RETRIES
    assert row["score_next_retry_at"] is None
    assert row["score_error"] == LLM_ERROR


def test_failure_before_the_limit_schedules_a_retry_and_stays_enriched(tmp_db, seed_job):
    conn, url = _seed_enriched(tmp_db, seed_job, attempts=MAX_SCORE_RETRIES - 2)
    row = _fail_once(conn, url)
    assert row["state"] == "enriched"
    assert row["score_attempts"] == MAX_SCORE_RETRIES - 1
    assert row["score_next_retry_at"] is not None


# ── Prompt employer line ────────────────────────────────────────────

SCORE_PROFILE = {
    "experience": {"education_level": "BS", "current_title": "Intern", "years_of_experience_total": 0},
    "availability": {"earliest_start_date": "2026-06-01"},
    "skills_boundary": {"programming_languages": ["Python"], "frameworks": ["PyTorch"]},
}
REPLY = "ELIGIBILITY: eligible\nSCORE: 8\nKEYWORDS: python\nREASONING: Good fit."


class RecordingClient:
    def __init__(self, reply: str):
        self.reply = reply
        self.messages: list[list[dict]] = []

    def chat(self, messages, **kwargs):
        self.messages.append(messages)
        return self.reply


def _score_prompt(monkeypatch, job: dict) -> str:
    client = RecordingClient(REPLY)
    monkeypatch.setattr(scorer, "get_client", lambda *a, **kw: client)
    scorer.score_job("RESUME", job, SCORE_PROFILE)
    return client.messages[0][1]["content"]


def _aggregator_job(company):
    return {"title": "Software Engineer", "site": "linkedin", "company": company,
            "application_url": "https://www.linkedin.com/jobs/view/1",
            "location": "Seattle, WA", "full_description": "Build things."}


def test_score_prompt_names_the_employer_not_the_job_board(monkeypatch):
    prompt = _score_prompt(monkeypatch, _aggregator_job("Acme Corp"))
    assert "COMPANY: Acme Corp" in prompt
    assert "COMPANY: linkedin" not in prompt


def test_score_prompt_marks_an_unknown_employer_unknown(monkeypatch):
    prompt = _score_prompt(monkeypatch, _aggregator_job(None))
    assert "COMPANY: unknown" in prompt
    assert "COMPANY: linkedin" not in prompt


# ── Unparseable replies ─────────────────────────────────────────────

def _score_reply(monkeypatch, reply: str) -> dict:
    client = RecordingClient(reply)
    monkeypatch.setattr(scorer, "get_client", lambda *a, **kw: client)
    return scorer.score_job("RESUME", _aggregator_job("Acme Corp"), SCORE_PROFILE)


def test_markdown_bold_score_line_is_parsed(monkeypatch):
    reply = "**ELIGIBILITY:** eligible\n**SCORE:** 8\n**KEYWORDS:** python\n**REASONING:** Good fit."
    result = _score_reply(monkeypatch, reply)
    assert result["score"] == 8
    assert result["keywords"] == "python"
    assert result["reasoning"] == "Good fit."


def test_reply_without_a_score_line_is_an_error_not_a_zero(monkeypatch):
    result = _score_reply(monkeypatch, "ELIGIBILITY: eligible\nKEYWORDS: python\nREASONING: Good fit.")
    assert result["score"] is None
    assert "SCORE" in result["error"]


def test_score_line_without_a_number_is_an_error(monkeypatch):
    result = _score_reply(monkeypatch, "ELIGIBILITY: eligible\nSCORE: N/A\nREASONING: Unclear.")
    assert result["score"] is None
    assert "SCORE" in result["error"]
