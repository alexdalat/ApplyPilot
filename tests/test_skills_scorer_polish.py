"""Acronyms inside compounds, all-literal judge caches, and the state a score leaves a job in."""

import json
from pathlib import Path

import pytest

from applypilot import config
from applypilot.database import backfill_states, current_state, state_history
from applypilot.scoring.master_resume import load_master
from applypilot.scoring.scorer import _flush_score_batch
from applypilot.skill_match import (
    ABSENT,
    MATCH_SUFFIX,
    TAILORED_JUDGE,
    Skill,
    load_or_judge_cached,
    match_key,
    term_pattern,
)

MASTER = Path(__file__).parent / "fixtures" / "master_resume_sample.tex"
NOW = "2026-12-03T05:00:00+00:00"


class FakeClient:
    def __init__(self, reply: str):
        self.reply = reply

    def ask(self, prompt: str, **_) -> str:
        return self.reply


def _no_client():
    raise AssertionError("LLM must not be called")


@pytest.fixture
def master():
    return load_master(MASTER)


def _found(term: str, text: str) -> list[str]:
    return [m.group(0) for m in term_pattern((term,)).finditer(text)]


def _absent(skill_id: int) -> dict:
    return {"id": skill_id, "status": "absent", "evidence": [], "sources": [], "note": "Not in the resume"}


# ── Item 1: acronyms inside hyphenated compounds ────────────────────

@pytest.mark.parametrize("term,text,hit", [
    ("AI", "Built AI-powered search", "AI"),
    ("ML", "Shipped ML-based ranking", "ML"),
    ("UI", "Owned a UI-heavy dashboard", "UI"),
    ("QA", "Ran QA-focused release reviews", "QA"),
    ("AI", "Led AI&ML research", "AI"),
])
def test_all_caps_acronym_matches_inside_a_compound(term, text, hit):
    assert _found(term, text) == [hit]


@pytest.mark.parametrize("term,text", [
    ("C", "briefed the C-suite"),
    ("R", "Led R&D team"),
    ("Go", "Go-to-market plan"),
])
def test_single_letters_and_mixed_case_short_terms_skip_compounds(term, text):
    assert _found(term, text) == []


def test_judge_cache_written_before_acronyms_matched_compounds_is_rejudged(tmp_path, master):
    # Under the old rule AI was not a literal hit in "AI-powered", so the sidecar holds a verdict for it.
    skills = [Skill("AI", "required", "technical"), Skill("Rust", "required", "technical")]
    resume = "Built AI-powered search\n"
    cache = tmp_path / f"job{MATCH_SUFFIX}"
    cache.write_text(json.dumps({
        "key": match_key(skills, resume, master, TAILORED_JUDGE), "verdicts": [_absent(0), _absent(1)],
    }), encoding="utf-8")
    client = FakeClient(json.dumps({"verdicts": [_absent(1)]}))

    verdicts = load_or_judge_cached(cache, skills, resume, master, lambda: client, TAILORED_JUDGE, "job")

    assert {i: v.status for i, v in verdicts.items()} == {1: ABSENT}


# ── Item 2: a job with no literal misses ─────────────────────────────

def test_all_literal_job_reloads_from_cache_without_a_judge_call(tmp_path, master):
    skills = [Skill("Python", "required", "technical"), Skill("SQL", "required", "technical")]
    resume = "Wrote Python services backed by SQL\n"
    cache = tmp_path / f"job{MATCH_SUFFIX}"

    first = load_or_judge_cached(cache, skills, resume, master, _no_client, TAILORED_JUDGE, "job")
    second = load_or_judge_cached(cache, skills, resume, master, _no_client, TAILORED_JUDGE, "job")

    assert (first, second) == ({}, {})


# ── Item 3: scoring transitions and backfill threshold ──────────────

def _seed_unscored(tmp_db, seed_job, state: str, fit_score=None):
    conn = tmp_db()
    url = seed_job(conn, state=state, fit_score=fit_score,
                   tailored_resume_path=None, cover_letter_path=None)["url"]
    return conn, url


def _score(conn, url, score: int):
    _flush_score_batch(conn, [{"url": url, "score": score, "keywords": "k", "reasoning": "r"}], NOW)
    conn.commit()


@pytest.mark.parametrize("from_state", ["enriched", "score_failed"])
def test_score_below_min_score_moves_job_to_low_score(tmp_db, seed_job, from_state):
    conn, url = _seed_unscored(tmp_db, seed_job, from_state)

    _score(conn, url, config.DEFAULTS["min_score"] - 1)

    assert current_state(conn, url) == "low_score"
    assert state_history(conn, url)[0]["from_state"] == from_state


def test_rescoring_a_low_score_job_above_min_score_moves_it_to_scored(tmp_db, seed_job):
    conn, url = _seed_unscored(tmp_db, seed_job, "low_score", fit_score=config.DEFAULTS["min_score"] - 1)

    _score(conn, url, config.DEFAULTS["min_score"])

    assert current_state(conn, url) == "scored"


@pytest.mark.parametrize("from_state", ["discovered", "enrich_failed"])
def test_scoring_a_job_that_skipped_enrichment_records_both_steps(tmp_db, seed_job, from_state):
    conn, url = _seed_unscored(tmp_db, seed_job, from_state)

    _score(conn, url, config.DEFAULTS["min_score"])

    assert current_state(conn, url) == "scored"
    steps = sorted((h["from_state"], h["to_state"]) for h in state_history(conn, url))
    assert steps == sorted([(from_state, "enriched"), ("enriched", "scored")])


def test_low_score_for_a_job_that_skipped_enrichment_lands_in_low_score(tmp_db, seed_job):
    conn, url = _seed_unscored(tmp_db, seed_job, "discovered")

    _score(conn, url, config.DEFAULTS["min_score"] - 1)

    assert current_state(conn, url) == "low_score"


def test_rescoring_a_job_past_scoring_leaves_its_state(tmp_db, seed_job):
    conn, url = _seed_unscored(tmp_db, seed_job, "applied", fit_score=config.DEFAULTS["min_score"])

    _score(conn, url, config.DEFAULTS["min_score"] - 1)

    assert current_state(conn, url) == "applied"


def test_backfill_uses_the_configured_min_score(tmp_db, seed_job, monkeypatch):
    monkeypatch.setitem(config.DEFAULTS, "min_score", 6)
    conn = tmp_db()
    url = seed_job(conn, fit_score=7, tailored_resume_path=None, cover_letter_path=None)["url"]

    backfill_states(conn)

    assert current_state(conn, url) == "scored"
