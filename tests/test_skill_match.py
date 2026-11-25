"""Skill extraction cache, deterministic JD/resume matching, gap classification and the skill dashboard HTML."""

import json
import re
import shutil
from pathlib import Path

import pytest

from applypilot import config
from applypilot.scoring.master_resume import load_master
from applypilot.skill_dashboard import generate_skill_dashboard
from applypilot.skill_match import (
    ABSENT, DROPPED, IMPLIED, MATCHED, SKILLS_SUFFIX, Skill,
    jd_body, load_or_extract_skills, match_job, parse_skills, segments, sibling, term_pattern,
)

FIXTURES = Path(__file__).parent / "fixtures"
MASTER = FIXTURES / "master_resume_sample.tex"
TRIO = FIXTURES / "skill_match"
STEM = "Jane_Doe_Software_Engineer_c2db09a6"
LLM_REPLY = (TRIO / "llm_skills_response.json").read_text(encoding="utf-8")


class FakeClient:
    def __init__(self, reply: str):
        self.reply = reply
        self.prompts: list[str] = []

    def ask(self, prompt: str, **_) -> str:
        self.prompts.append(prompt)
        return self.reply


def _no_client():
    raise AssertionError("LLM must not be called when the skills cache exists")


@pytest.fixture
def tailored(tmp_path) -> Path:
    for path in TRIO.glob(f"{STEM}*"):
        shutil.copy(path, tmp_path / path.name)
    return tmp_path / f"{STEM}.txt"


@pytest.fixture
def master():
    return load_master(MASTER)


def _found(term: str, text: str) -> list[str]:
    return [m.group(0) for m in term_pattern((term,)).finditer(text)]


def test_term_matches_exact_word():
    assert _found("TypeScript", "Developed a TypeScript REST API") == ["TypeScript"]


def test_term_match_ignores_case_for_longer_terms():
    assert _found("typescript", "full-stack TypeScript application") == ["TypeScript"]


def test_short_term_is_case_sensitive():
    assert _found("Go", "Wrote services in Go; ready to go") == ["Go"]


def test_multi_word_term_tolerates_hyphens_and_plurals():
    assert _found("REST API", "built REST-APIs and a REST API") == ["REST-APIs", "REST API"]


def test_term_does_not_match_inside_a_longer_word():
    assert _found("SQL", "PostgreSQL only") == []
    assert _found("C", "C++ and C# but also C") == ["C"]


def test_segments_tag_overlapping_skills_on_shared_text():
    runs = segments("GitHub Actions CI", [term_pattern(("GitHub Actions",)), term_pattern(("GitHub",))])
    assert runs == [("GitHub", frozenset({0, 1})), (" Actions", frozenset({0})), (" CI", frozenset())]


def test_jd_body_drops_the_header_block(tailored):
    body = jd_body(sibling(tailored, "_JOB.txt").read_text(encoding="utf-8"))
    assert body.startswith("We are looking for a friendly")
    assert "Title:" not in body


def test_parse_skills_rejects_unknown_importance():
    with pytest.raises(ValueError, match="importance"):
        parse_skills({"skills": [{"name": "SQL", "importance": "critical"}]})


def test_extraction_is_cached_next_to_the_tailored_resume(tailored):
    client = FakeClient(LLM_REPLY)
    first = load_or_extract_skills(tailored, lambda: client)
    second = load_or_extract_skills(tailored, _no_client)

    assert "Knowledge of: TypeScript, SQL, Node.js" in client.prompts[0]
    assert sibling(tailored, SKILLS_SUFFIX).exists()
    assert second == first
    assert Skill("SQL", "required", ("PostgreSQL", "MySQL", "SQLite"), ("SQL",)) in first


def _status(match, name: str) -> str:
    return next(r.status for r in match.results if r.skill.name == name)


def test_alias_in_resume_counts_as_a_match(tailored, master):
    skills = [Skill("SQL", "required", aliases=("PostgreSQL",))]
    match = match_job(skills, tailored.read_text(encoding="utf-8"), master)
    assert _status(match, "SQL") == MATCHED


def test_master_skill_tag_of_a_reworded_bullet_implies_the_skill(tailored, master):
    match = match_job([Skill("Code review", "required")], tailored.read_text(encoding="utf-8"), master)

    implied_lines = [match.resume_lines[i] for i, skills in match.implied.items() if 0 in skills]
    assert _status(match, "Code review") == IMPLIED
    assert implied_lines == ["- Maintained an open-source codebase with outside GitHub contributors, "
                             "merging 5 pull requests adding multi-language and multi-platform support"]


def test_skill_in_master_but_not_tailored_resume_is_dropped(tailored, master):
    match = match_job([Skill("Reinforcement learning", "preferred")], tailored.read_text(encoding="utf-8"), master)

    result = match.results[0]
    assert result.status == DROPPED
    assert "Autonomous Vehicles Club (MSU)" in result.master_sources


def test_skill_nowhere_in_background_is_absent(tailored, master):
    match = match_job([Skill("Kubernetes", "required", aliases=("k8s",))], tailored.read_text(encoding="utf-8"), master)
    assert match.results[0].status == ABSENT
    assert match.results[0].master_sources == []


def test_match_percent_counts_matched_and_implied(tailored, master):
    skills = [
        Skill("TypeScript", "required"),
        Skill("Code review", "required"),
        Skill("Reinforcement learning", "preferred"),
        Skill("Kubernetes", "required"),
    ]
    match = match_job(skills, tailored.read_text(encoding="utf-8"), master)
    assert match.match_percent == 50


@pytest.fixture
def dashboard(tmp_db, seed_job, tailored, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MASTER_RESUME_PATH", MASTER)
    seed_job(tmp_db(), title="Software Engineer", company="Grist", site="Wellfound",
             tailored_resume_path=str(tailored), fit_score=9, state="tailored")
    seed_job(tmp_db(), title="Legacy docx", tailored_resume_path="/tmp/old.docx")
    out = tmp_path / "skill_match"
    index = generate_skill_dashboard(out, client=FakeClient(LLM_REPLY))
    return index.read_text(encoding="utf-8"), (out / f"{STEM}.html").read_text(encoding="utf-8")


def _skill_id(page: str, name: str) -> str:
    return re.search(rf'data-s="(s\d+)"><span class="sw"></span>{re.escape(name)}<', page).group(1)


def test_job_page_highlights_the_skill_in_jd_and_resume_with_one_colour(dashboard):
    _, page = dashboard
    sid = _skill_id(page, "TypeScript")
    jd, resume = page.split('id="resume"')
    pattern = rf'<mark class="hl (c\d)" data-s="{sid}">TypeScript</mark>'

    jd_colours = set(re.findall(pattern, jd.split('id="jd"')[1]))
    resume_colours = set(re.findall(pattern, resume.split('class="pane gaps"')[0]))
    assert len(jd_colours) == 1
    assert resume_colours == jd_colours


def test_job_page_marks_implied_bullets_as_connector_targets(dashboard):
    _, page = dashboard
    sid = _skill_id(page, "Code review")
    assert re.search(rf'<li class="implied" data-s="[^"]*\b{sid}\b[^"]*">.*merging 5 pull requests', page)


def test_job_page_lists_gaps_by_kind(dashboard):
    _, page = dashboard
    dropped, absent = page.split('class="ga-h"')
    dropped = dropped.split('class="gd-h"')[1]

    assert '<span class="gap-name">Programming</span>' in dropped
    assert '<span class="gap-name">Production support</span>' in absent
    assert '<mark class="hl ga" data-s=' in page


def test_index_lists_only_master_tailored_jobs_with_their_match(dashboard):
    index, page = dashboard
    percent = re.search(r'<svg class="ring".*?<text[^>]*>(\d+)%</text>', page).group(1)

    assert index.count("<tr data-href=") == 1
    assert f'data-href="{STEM}.html"' in index
    assert f'data-match="{percent}"' in index
    assert '<span class="gname" title="Production support">Production support</span>' in index
