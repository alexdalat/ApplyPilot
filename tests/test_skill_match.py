"""Skill extraction cache, literal JD/resume matching and the LLM judge for the skills the regex misses."""

import json
import shutil
from pathlib import Path

import pytest

from applypilot.scoring.master_resume import load_master, to_plain_text
from applypilot.skill_match import (
    ABSENT,
    DROPPED,
    EXTRACT_ATTEMPTS,
    IMPLIED,
    JUDGE_ATTEMPTS,
    MASTER_JUDGE,
    MATCH_SUFFIX,
    MATCHED,
    SKILLS_SCHEMA_VERSION,
    SKILLS_SUFFIX,
    TAILORED_JUDGE,
    Skill,
    Verdict,
    jd_body,
    judge_skills,
    load_or_extract_skills,
    load_or_judge,
    load_or_judge_cached,
    match_job,
    match_key,
    parse_skills,
    segments,
    sibling,
    skills_current,
    term_pattern,
    unmatched_skills,
)

FIXTURES = Path(__file__).parent / "fixtures"
MASTER = FIXTURES / "master_resume_sample.tex"
TRIO = FIXTURES / "skill_match"
STEM = "Jane_Doe_Software_Engineer_c2db09a6"
LLM_REPLY = (TRIO / "llm_skills_response.json").read_text(encoding="utf-8")
JUDGE_REPLY = (TRIO / "llm_judge_response.json").read_text(encoding="utf-8")
JUDGE_DATA = json.loads(JUDGE_REPLY.strip().removeprefix("```json").removesuffix("```"))
MASTER_JUDGE_REPLY = (TRIO / "llm_master_judge_response.json").read_text(encoding="utf-8")
MASTER_JUDGE_DATA = json.loads(MASTER_JUDGE_REPLY.strip().removeprefix("```json").removesuffix("```"))
SQL = Skill("SQL", "required", "technical", ("relational databases", "PostgreSQL", "MySQL", "database queries"), ("SQL",))
# A `_SKILLS.json` written before skills had a kind or the sidecar had a version.
OLD_CACHE = {"skills": [{"name": "SQL", "importance": "required", "jd_phrases": ["SQL"], "aliases": ["PostgreSQL"]}]}


class FakeClient:
    def __init__(self, reply: str):
        self.reply = reply
        self.prompts: list[str] = []

    def ask(self, prompt: str, **_) -> str:
        self.prompts.append(prompt)
        return self.reply


class SequenceClient:
    def __init__(self, replies: list[str]):
        self.replies = list(replies)
        self.prompts: list[str] = []

    def ask(self, prompt: str, **_) -> str:
        self.prompts.append(prompt)
        return self.replies.pop(0)


def _no_client():
    raise AssertionError("LLM must not be called when the cache is current")


@pytest.fixture
def tailored(tmp_path) -> Path:
    for path in TRIO.glob(f"{STEM}*"):
        shutil.copy(path, tmp_path / path.name)
    return tmp_path / f"{STEM}.txt"


@pytest.fixture
def master():
    return load_master(MASTER)


@pytest.fixture
def skills(tailored):
    return load_or_extract_skills(tailored, lambda: FakeClient(LLM_REPLY))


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
        parse_skills({"skills": [{"name": "SQL", "importance": "critical", "kind": "technical"}]})


def test_parse_skills_rejects_a_missing_kind():
    with pytest.raises(ValueError, match="kind None"):
        parse_skills(OLD_CACHE)


def test_extraction_is_cached_next_to_the_tailored_resume(tailored):
    client = FakeClient(LLM_REPLY)
    first = load_or_extract_skills(tailored, lambda: client)
    second = load_or_extract_skills(tailored, _no_client)

    assert "Knowledge of: TypeScript, SQL, Node.js" in client.prompts[0]
    assert json.loads(sibling(tailored, SKILLS_SUFFIX).read_text())["version"] == SKILLS_SCHEMA_VERSION
    assert second == first
    assert SQL in first


def test_extraction_separates_soft_skills(skills):
    kinds = {s.name: s.kind for s in skills}
    assert kinds["Cross-functional collaboration"] == "soft"
    assert kinds["TypeScript"] == "technical"


def test_unversioned_skills_cache_is_re_extracted(tailored):
    sibling(tailored, SKILLS_SUFFIX).write_text(json.dumps(OLD_CACHE), encoding="utf-8")
    assert not skills_current(tailored)

    client = FakeClient(LLM_REPLY)
    skills = load_or_extract_skills(tailored, lambda: client)

    assert len(client.prompts) == 1
    assert SQL in skills
    assert skills_current(tailored)


def test_extraction_reasks_after_an_empty_skills_list(tailored):
    client = SequenceClient(['{"skills": []}', LLM_REPLY])
    skills = load_or_extract_skills(tailored, lambda: client)

    assert SQL in skills


def test_extraction_failure_names_the_job_and_writes_no_cache(tailored):
    client = SequenceClient(['{"skills": []}'] * EXTRACT_ATTEMPTS)
    with pytest.raises(ValueError, match=rf"{STEM}\.txt: expected a non-empty 'skills' list"):
        load_or_extract_skills(tailored, lambda: client)
    assert not sibling(tailored, SKILLS_SUFFIX).exists()


def _judged(tailored, skills, master, client):
    verdicts = load_or_judge(tailored, skills, master, lambda: client)
    return match_job(skills, tailored.read_text(encoding="utf-8"), verdicts)


def _result(match, name: str):
    return next(r for r in match.results if r.skill.name == name)


def _reply_with(edit) -> str:
    """The judge fixture after `edit` mutates its verdict list."""
    verdicts = json.loads(json.dumps(JUDGE_DATA["verdicts"]))
    edit(verdicts)
    return json.dumps({"verdicts": verdicts})


def _verdict(verdicts: list[dict], skill_id: int) -> dict:
    return next(v for v in verdicts if v["id"] == skill_id)


def test_literal_hits_are_matched_and_never_sent_to_the_judge(tailored, skills, master):
    client = FakeClient(JUDGE_REPLY)
    match = _judged(tailored, skills, master, client)

    skill_lines = client.prompts[0].split("SKILLS (")[1].split("TAILORED RESUME")[0]
    assert "0. Feature development [technical, required]" in skill_lines
    assert "TypeScript [" not in skill_lines and "Bachelor's degree [" not in skill_lines
    assert (_result(match, "TypeScript").status, _result(match, "TypeScript").note) == (MATCHED, "")


def test_judge_marks_meaning_matches_implied_with_evidence_lines(tailored, skills, master):
    match = _judged(tailored, skills, master, FakeClient(JUDGE_REPLY))

    review = _result(match, "Code review")
    assert review.status == IMPLIED
    cited = [match.resume_lines[i] for i in review.evidence]
    assert cited == [(
        "- Maintained an open-source codebase with outside GitHub contributors, merging 5 pull requests "
        "adding multi-language and multi-platform support"
    )]
    assert skills.index(review.skill) in match.implied[22]


def test_judge_marks_master_only_skills_dropped_with_their_entries(tailored, skills, master):
    match = _judged(tailored, skills, master, FakeClient(JUDGE_REPLY))

    collaboration = _result(match, "Cross-functional collaboration")
    assert collaboration.status == DROPPED
    assert collaboration.master_sources == ["Connected Traffic Intelligence"]
    assert collaboration.note.startswith("Worked with traffic engineers")


def test_judge_marks_skills_missing_everywhere_absent(tailored, skills, master):
    match = _judged(tailored, skills, master, FakeClient(JUDGE_REPLY))

    support = _result(match, "Production support")
    assert (support.status, support.master_sources, support.evidence) == (ABSENT, [], [])


def test_match_percent_counts_literal_and_meaning_matches(tailored, skills, master):
    match = _judged(tailored, skills, master, FakeClient(JUDGE_REPLY))
    # 4 literal hits + 7 judged "tailored" out of 17 skills.
    assert (match.count(MATCHED), match.count(IMPLIED), match.match_percent) == (4, 7, 65)


@pytest.mark.parametrize(("bad_reply", "reason"), [
    (_reply_with(lambda vs: _verdict(vs, 0).update(evidence=[99])), "evidence lines [99] are outside 0-35"),
    (_reply_with(lambda vs: _verdict(vs, 3).update(sources=["Google"])),
     "sources ['Google'] are not among the allowed labels"),
    (_reply_with(lambda vs: vs.remove(_verdict(vs, 8))), "ids [8] have no verdict"),
    (_reply_with(lambda vs: vs.append({**_verdict(vs, 8), "id": 12})), "id 12 is not one of the asked skill ids"),
    (_reply_with(lambda vs: vs.append(_verdict(vs, 8))), "id 8 is answered more than once"),
])
def test_invalid_judge_reply_is_reasked_with_the_reason(tailored, skills, master, bad_reply, reason):
    client = SequenceClient([bad_reply, JUDGE_REPLY])
    match = _judged(tailored, skills, master, client)

    assert reason in client.prompts[1]
    assert _result(match, "Production support").status == ABSENT


def test_judge_gives_up_naming_the_job_and_writes_no_cache(tailored, skills, master):
    client = SequenceClient([_reply_with(lambda vs: vs.remove(_verdict(vs, 8)))] * JUDGE_ATTEMPTS)
    with pytest.raises(ValueError, match=rf"{STEM}\.txt: skill judge: ids \[8\] have no verdict"):
        load_or_judge(tailored, skills, master, lambda: client)
    assert not sibling(tailored, MATCH_SUFFIX).exists()


def test_judge_cache_hit_makes_no_llm_call(tailored, skills, master):
    first = load_or_judge(tailored, skills, master, lambda: FakeClient(JUDGE_REPLY))
    second = load_or_judge(tailored, skills, master, _no_client)
    assert second == first


def test_changed_resume_invalidates_the_judge_cache(tailored, skills, master):
    load_or_judge(tailored, skills, master, lambda: FakeClient(JUDGE_REPLY))
    tailored.write_text(tailored.read_text(encoding="utf-8") + "- Mentored two new interns\n", encoding="utf-8")

    client = FakeClient(JUDGE_REPLY)
    load_or_judge(tailored, skills, master, lambda: client)

    assert len(client.prompts) == 1
    assert "[36] - Mentored two new interns" in client.prompts[0]


def test_match_job_rejects_verdicts_for_the_wrong_skills():
    skills = [Skill("SQL", "required", "technical"), Skill("Kubernetes", "required", "technical")]
    with pytest.raises(ValueError, match="expected the unmatched"):
        match_job(skills, "Jane Doe\n- Wrote SQL", {0: Verdict(ABSENT, (), (), "no")})


def _master_reply_with(edit) -> str:
    verdicts = json.loads(json.dumps(MASTER_JUDGE_DATA["verdicts"]))
    edit(verdicts)
    return json.dumps({"verdicts": verdicts})


def _judge_master(skills, master, client):
    return judge_skills(client, skills, to_plain_text(master), master, MASTER_JUDGE)


def test_master_judge_sends_only_the_master_and_offers_no_master_status(skills, master):
    client = FakeClient(MASTER_JUDGE_REPLY)
    _judge_master(skills, master, client)

    prompt = client.prompts[0]
    assert "RESUME (numbered lines):\n[0] Jane Doe" in prompt
    assert "TAILORED RESUME" not in prompt and "MASTER RESUME" not in prompt
    assert '- "master"' not in prompt


def test_master_judge_maps_resume_lines_to_implied_with_evidence(skills, master):
    verdicts = _judge_master(skills, master, FakeClient(MASTER_JUDGE_REPLY))
    match = match_job(skills, to_plain_text(master), verdicts)

    collaboration = _result(match, "Cross-functional collaboration")
    assert collaboration.status == IMPLIED
    assert collaboration.evidence == [15]
    assert match.resume_lines[15].startswith("- Communicated with traffic engineers")
    assert (match.count(MATCHED), match.count(IMPLIED), match.count(DROPPED), match.count(ABSENT)) == (4, 9, 0, 4)


def test_master_judge_rejects_a_dropped_verdict_and_reasks(skills, master):
    dropped = _master_reply_with(lambda vs: _verdict(vs, 3).update(
        status="master", evidence=[], sources=["Connected Traffic Intelligence"],
    ))
    client = SequenceClient([dropped, MASTER_JUDGE_REPLY])
    verdicts = _judge_master(skills, master, client)

    assert "id 3: status 'master' is not one of ['resume', 'absent']" in client.prompts[1]
    assert verdicts[3].status == IMPLIED


def test_master_judge_gives_up_on_repeated_dropped_verdicts(skills, master):
    dropped = _master_reply_with(lambda vs: _verdict(vs, 8).update(status="master", sources=["Education"]))
    with pytest.raises(ValueError, match="id 8: status 'master' is not one of"):
        _judge_master(skills, master, SequenceClient([dropped] * JUDGE_ATTEMPTS))


def test_master_judge_rejects_sources_on_any_verdict(skills, master):
    cited = _master_reply_with(lambda vs: _verdict(vs, 8).update(sources=["Education"]))
    client = SequenceClient([cited, MASTER_JUDGE_REPLY])
    _judge_master(skills, master, client)

    assert "id 8: sources must be empty" in client.prompts[1]


def test_short_term_does_not_match_a_hyphenated_compound():
    assert _found("C", "briefed the C-suite") == []
    assert _found("Go", "Go-to-market plan") == []


def test_short_term_does_not_match_an_ampersand_compound():
    assert _found("R", "Led R&D team") == []


def test_short_term_still_matches_before_punctuation():
    assert _found("C", "Built in C and Python; C/C++ drivers") == ["C", "C"]
    assert _found("Go", "services in Go.") == ["Go"]


def test_language_named_only_by_a_c_suite_mention_goes_to_the_judge():
    assert unmatched_skills([Skill("C", "required", "technical")], "Presented to the C-suite") == [0]


def test_punctuation_only_alias_matches_nothing():
    assert term_pattern(("Kubernetes", "-")).search("Wrote docs. Shipped fixes.") is None


def _absent(skill_id: int) -> dict:
    return {"id": skill_id, "status": "absent", "evidence": [], "sources": [], "note": "Not in the resume"}


def test_judge_cache_written_under_older_literal_rules_is_rejudged(tmp_path, master):
    # Before short terms stopped matching inside "C-suite", C was a literal hit and the judge never saw it.
    skills = [Skill("C", "required", "technical"), Skill("Rust", "required", "technical")]
    resume = "Presented to the C-suite\n"
    cache = tmp_path / f"job{MATCH_SUFFIX}"
    cache.write_text(json.dumps({
        "key": match_key(skills, resume, master, TAILORED_JUDGE), "verdicts": [_absent(1)],
    }), encoding="utf-8")
    client = FakeClient(json.dumps({"verdicts": [_absent(0), _absent(1)]}))

    verdicts = load_or_judge_cached(cache, skills, resume, master, lambda: client, TAILORED_JUDGE, "job")

    assert {i: v.status for i, v in verdicts.items()} == {0: ABSENT, 1: ABSENT}
