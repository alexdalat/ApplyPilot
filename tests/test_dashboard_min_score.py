"""Dashboard --min-score: low-scoring cards are dropped from the HTML, not hidden."""

import re

import pytest

from applypilot import view


def _card_scores(html: str) -> list[int]:
    return [int(m) for m in re.findall(r'class="job-card"[^>]*data-score="(\d+)"', html)]


@pytest.fixture
def dashboard(tmp_db, seed_job, tmp_path):
    conn = tmp_db()

    def _render(jobs: list[dict], **kwargs) -> str:
        for job in jobs:
            seed_job(conn, **job)
        out = tmp_path / "dashboard.html"
        view.generate_dashboard(str(out), **kwargs)
        return out.read_text(encoding="utf-8")

    return _render


PLAIN = {"tailored_resume_path": None, "cover_letter_path": None}


def test_renders_every_job_by_default(dashboard):
    html = dashboard([
        {"url_suffix": "high", "fit_score": 8, **PLAIN},
        {"url_suffix": "low", "fit_score": 3, **PLAIN},
        {"url_suffix": "unscored", "fit_score": None, **PLAIN},
    ])

    assert sorted(_card_scores(html)) == [0, 3, 8]


def test_min_score_omits_lower_scoring_cards(dashboard):
    html = dashboard(
        [
            {"url_suffix": "high", "fit_score": 8, **PLAIN},
            {"url_suffix": "low", "fit_score": 3, **PLAIN},
        ],
        min_score=7,
    )

    assert _card_scores(html) == [8]


def test_min_score_omits_unscored_jobs(dashboard):
    html = dashboard([{"url_suffix": "unscored", "fit_score": None, **PLAIN}], min_score=7)

    assert _card_scores(html) == []


def test_post_scoring_stages_survive_the_score_gate(dashboard):
    """A low-scoring job that already has a cover letter is still actionable."""
    html = dashboard(
        [{"url_suffix": "ready", "fit_score": 2, "cover_letter_path": "/tmp/cover.pdf"}],
        min_score=7,
    )

    assert _card_scores(html) == [2]
    assert 'data-stage="cover_ready"' in html


def test_omitted_count_is_reported_in_the_page(dashboard):
    html = dashboard(
        [{"url_suffix": f"low-{i}", "fit_score": 1, **PLAIN} for i in range(3)],
        min_score=7,
    )

    assert "3 jobs scoring below 7" in html


def test_no_omitted_note_when_nothing_is_dropped(dashboard):
    html = dashboard([{"url_suffix": "high", "fit_score": 9, **PLAIN}], min_score=7)

    assert '<div class="omitted-note">' not in html


def test_tab_counts_reflect_rendered_cards_only(dashboard):
    html = dashboard(
        [
            {"url_suffix": "high", "fit_score": 8, **PLAIN},
            {"url_suffix": "low", "fit_score": 3, **PLAIN},
        ],
        min_score=7,
    )

    # score 3 classifies as stage 'scored' -> archive tab, and is not rendered.
    assert re.search(r"Archive<span class=\"tab-count\">0</span>", html)
    assert re.search(r"Active Pipeline<span class=\"tab-count\">1</span>", html)
