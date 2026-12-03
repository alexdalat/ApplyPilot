"""Gap ranking across jobs: canonical-label merging, its persisted map, and required-weighted ordering."""

import json

import pytest

from applypilot import skill_dashboard
from applypilot.skill_dashboard import CANON_ATTEMPTS, JobView, gap_ranking
from applypilot.skill_match import ABSENT, DROPPED, Skill, Verdict, match_job

RESUME = "Jane Doe\n- Wrote a TypeScript REST API\n"


class FakeClient:
    def __init__(self, *replies: str):
        self.replies = list(replies)
        self.prompts: list[str] = []

    def ask(self, prompt: str, **_) -> str:
        self.prompts.append(prompt)
        return self.replies.pop(0)


class NoClient:
    def ask(self, prompt: str, **_) -> str:
        raise AssertionError("LLM must not be called when every name is already mapped")


def _view(gaps: list[tuple[Skill, str]]) -> JobView:
    """A job whose resume shows only TypeScript, with each listed skill judged as the given gap status."""
    skills = [Skill("TypeScript", "required", "technical"), *(skill for skill, _ in gaps)]
    verdicts = {
        i: Verdict(status, (), ("Path Tracer",) if status == DROPPED else (), "not shown")
        for i, (_, status) in enumerate(gaps, start=1)
    }
    match = match_job(skills, RESUME, verdicts)
    return JobView(job={}, stem="job", jd_text="", match=match)


def _labels(mapping: dict[str, str]) -> str:
    return json.dumps({"labels": mapping})


COLLAB = Skill("Cross-functional collaboration", "required", "soft")
TEAMWORK = Skill("Teamwork", "preferred", "soft")
COLLABORATION = Skill("Collaboration", "preferred", "soft")
K8S = Skill("Kubernetes", "required", "technical")
MERGE_REPLY = _labels({
    "Cross-functional collaboration": "Collaboration", "Teamwork": "Collaboration",
    "Collaboration": "Collaboration", "Kubernetes": "Kubernetes",
})


def test_synonym_gaps_from_different_jobs_merge_into_one_row(tmp_path):
    views = [
        _view([(COLLAB, ABSENT), (K8S, ABSENT)]),
        _view([(TEAMWORK, DROPPED)]),
        _view([(COLLABORATION, ABSENT), (TEAMWORK, ABSENT)]),
    ]

    gaps = {g.name: g for g in gap_ranking(views, FakeClient(MERGE_REPLY), tmp_path / "canon.json")}

    collab = gaps["Collaboration"]
    assert (collab.kind, collab.dropped, collab.absent, collab.required) == ("soft", 1, 2, 1)
    assert collab.variants == ["Teamwork", "Collaboration", "Cross-functional collaboration"]
    assert set(gaps) == {"Collaboration", "Kubernetes"}


def test_canonical_map_is_persisted_and_only_new_names_are_sent(tmp_path):
    path = tmp_path / "canon.json"
    first = _labels({"Cross-functional collaboration": "Collaboration", "Kubernetes": "Kubernetes"})
    gap_ranking([_view([(COLLAB, ABSENT), (K8S, ABSENT)])], FakeClient(first), path)

    assert gap_ranking([_view([(COLLAB, DROPPED)])], NoClient(), path)[0].name == "Collaboration"
    client = FakeClient(_labels({"Teamwork": "Collaboration"}))
    gap_ranking([_view([(COLLAB, ABSENT), (TEAMWORK, ABSENT)])], client, path)

    names_sent = client.prompts[0].split("NAMES:")[1]
    existing = client.prompts[0].split("EXISTING LABELS:")[1].split("NAMES:")[0]
    assert json.loads(names_sent) == ["Teamwork"]
    assert json.loads(existing) == ["Collaboration", "Kubernetes"]


def test_canon_reply_missing_a_name_is_reasked_then_raises(tmp_path):
    partial = _labels({"Cross-functional collaboration": "Collaboration"})
    client = FakeClient(*[partial] * CANON_ATTEMPTS)

    with pytest.raises(ValueError, match=r"skill canon: names \['Kubernetes'\] have no label"):
        gap_ranking([_view([(COLLAB, ABSENT), (K8S, ABSENT)])], client, tmp_path / "canon.json")
    assert "names ['Kubernetes'] have no label" in client.prompts[1]
    assert not (tmp_path / "canon.json").exists()


def _identity(*skills: Skill) -> FakeClient:
    return FakeClient(_labels({s.name: s.name for s in skills}))


def test_required_gaps_outrank_preferred_ones_seen_as_often(tmp_path):
    rust = Skill("Rust", "preferred", "technical")
    go = Skill("Go", "required", "technical")
    views = [_view([(rust, ABSENT), (go, ABSENT)])]

    ranked = gap_ranking(views, _identity(rust, go), tmp_path / "canon.json")

    assert [g.name for g in ranked] == ["Go", "Rust"]


def test_a_gap_in_more_jobs_outranks_a_rarer_required_gap(tmp_path):
    rust = Skill("Rust", "preferred", "technical")
    go = Skill("Go", "required", "technical")
    views = [_view([(rust, ABSENT), (go, ABSENT)]), _view([(rust, ABSENT)]), _view([(rust, DROPPED)])]

    ranked = gap_ranking(views, _identity(rust, go), tmp_path / "canon.json")

    assert [(g.name, g.required) for g in ranked] == [("Rust", 0), ("Go", 1)]


def test_ranking_keeps_at_most_top_gaps_per_kind(tmp_path, monkeypatch):
    monkeypatch.setattr(skill_dashboard, "TOP_GAPS", 1)
    rust = Skill("Rust", "preferred", "technical")
    go = Skill("Go", "required", "technical")
    mentoring = Skill("Mentoring", "preferred", "soft")
    views = [_view([(rust, ABSENT), (go, ABSENT), (mentoring, ABSENT)])]

    ranked = gap_ranking(views, _identity(rust, go, mentoring), tmp_path / "canon.json")

    assert [(g.name, g.kind) for g in ranked] == [("Go", "technical"), ("Mentoring", "soft")]


def test_one_job_counts_once_for_labels_differing_only_in_case(tmp_path):
    ml = Skill("ML", "required", "technical")
    ml_experience = Skill("Machine learning experience", "required", "technical")
    path = tmp_path / "canon.json"
    path.write_text(_labels({"ml": "Machine Learning", "machine learning experience": "Machine learning"}))

    ranked = gap_ranking([_view([(ml, ABSENT), (ml_experience, ABSENT)])], NoClient(), path)

    assert [(g.name.casefold(), g.absent, g.required) for g in ranked] == [("machine learning", 1, 1)]
