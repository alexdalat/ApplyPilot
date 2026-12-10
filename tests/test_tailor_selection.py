"""select_tailor_batch: the jobs a tailor run takes, shared by run_tailoring and the Stats tab's "if it ran now"."""

import pytest

from applypilot import config
from applypilot.scoring import tailor
from test_tailor_batch_failures import _clients, _invalid_reply, _row, env  # noqa: F401
from test_master_tailor import FakeLLM

SCORED = "scored"


def _pending(seed_job, conn, suffix: str, company: str, fit_score: int = 9) -> str:
    return seed_job(conn, url_suffix=suffix, company=company, fit_score=fit_score, state=SCORED,
                    tailored_resume_path=None, cover_letter_path=None)["url"]


@pytest.fixture
def conn(env):  # noqa: F811 (the imported fixture)
    return env


@pytest.fixture
def cap_of_one(monkeypatch):
    monkeypatch.setitem(config.DEFAULTS, "max_tailored_per_company", 1)


def test_a_company_at_its_cap_is_skipped_and_reported_over_cap(conn, seed_job, cap_of_one):
    seed_job(conn, url_suffix="acme-done", company="acme", state="tailored")
    _pending(seed_job, conn, "acme-next", "acme")
    other = _pending(seed_job, conn, "globex-next", "globex")

    batch = tailor.select_tailor_batch(conn, min_score=8, limit=10, max_age_days=0)

    assert ([job["url"] for job in batch.jobs], batch.eligible, batch.over_cap) == ([other], 2, 1)


def test_over_cap_counts_jobs_past_the_limit(conn, seed_job, cap_of_one):
    first = _pending(seed_job, conn, "acme-1", "acme", fit_score=10)
    _pending(seed_job, conn, "acme-2", "acme", fit_score=9)
    _pending(seed_job, conn, "acme-3", "acme", fit_score=8)

    batch = tailor.select_tailor_batch(conn, min_score=8, limit=1, max_age_days=0)

    assert ([job["url"] for job in batch.jobs], batch.eligible, batch.over_cap) == ([first], 3, 2)


def test_run_tailoring_tailors_exactly_the_selected_batch(conn, seed_job, cap_of_one, monkeypatch):
    seed_job(conn, url_suffix="acme-done", company="acme", state="tailored")
    capped = _pending(seed_job, conn, "acme-next", "acme")
    taken = _pending(seed_job, conn, "globex-next", "globex")
    _clients(monkeypatch, FakeLLM(_invalid_reply()))

    tailor.run_tailoring(limit=10, max_age_days=0)

    assert (_row(taken)["tailor_attempts"], _row(capped)["tailor_attempts"]) == (1, 0)
