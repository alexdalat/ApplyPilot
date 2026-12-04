"""Acronyms inside compounds, all-literal judge caches, and the state a score leaves a job in."""

import json
from pathlib import Path

import pytest

from applypilot.scoring.master_resume import load_master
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
