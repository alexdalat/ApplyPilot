"""How a cover-letter batch records jobs whose PDF render or resume read fails."""

import pytest

from applypilot.scoring import cover_letter as cl
from applypilot.scoring import pdf

TAILORED = "tailored"
READY = "ready_to_apply"
FAILED = "cover_failed"
PROFILE = {"personal": {"full_name": "Jane Doe", "preferred_name": "Jane"}}

_SENT = (
    "At Acme I ran the build platform for fifty engineering teams, "
    "moving billions of operations across regions every single day with measured uptime. "
)


def _para(n: int) -> str:
    return (_SENT * n).strip()


LETTER = "\n\n".join(["Dear Hiring Manager,", _para(4), _para(6), _para(4), _para(2), "Jane"])


@pytest.fixture
def env(tmp_db, tmp_path, monkeypatch):
    monkeypatch.setattr(cl, "COVER_LETTER_DIR", tmp_path / "cover_letters")
    monkeypatch.setattr(cl, "load_profile", lambda: PROFILE)
    monkeypatch.setattr(
        cl, "generate_cover_letter",
        lambda *a, **kw: (LETTER, {"passed": True, "errors": [], "warnings": []}),
    )
    return tmp_db()


@pytest.fixture
def tailored_job(env, seed_job, tmp_path):
    def _seed(suffix: str, resume_exists: bool = True) -> str:
        resume = tmp_path / f"{suffix}_resume.txt"
        if resume_exists:
            resume.write_text("Jane Doe\nTailored resume\n", encoding="utf-8")
        return seed_job(env, url_suffix=suffix, company=f"employer-{suffix}", title="Software Engineer",
                        state=TAILORED, tailored_resume_path=str(resume), cover_letter_path=None)["url"]

    return _seed


def _row(conn, url: str) -> dict:
    return dict(conn.execute("SELECT state, cover_letter_path FROM jobs WHERE url = ?", (url,)).fetchone())


def _stub_pdf(monkeypatch):
    monkeypatch.setattr(pdf, "render_pdf", lambda html, output_path, metadata=None: open(output_path, "wb").close())


def test_pdf_render_failure_parks_the_job_as_cover_failed(env, tailored_job, monkeypatch):
    url = tailored_job("render")

    def broken_render(html, output_path, metadata=None):
        raise RuntimeError("chromium missing")

    monkeypatch.setattr(pdf, "render_pdf", broken_render)

    result = cl.run_cover_letters(workers=1)

    assert _row(env, url) == {"state": FAILED, "cover_letter_path": None}
    assert result["generated"] == 0


def test_missing_tailored_resume_fails_only_that_job_in_a_parallel_batch(env, tailored_job, monkeypatch):
    _stub_pdf(monkeypatch)
    good = tailored_job("good")
    missing = tailored_job("missing", resume_exists=False)

    result = cl.run_cover_letters(workers=2)

    good_row = _row(env, good)
    assert good_row["state"] == READY
    assert good_row["cover_letter_path"].endswith("_CL.pdf")
    assert _row(env, missing) == {"state": FAILED, "cover_letter_path": None}
    assert result["generated"] == 1
