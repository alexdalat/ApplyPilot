"""A job pasted into the dashboard: lookup, tailoring through the master path, its letter, and the pipeline leaving it alone."""

import json
import os
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from applypilot import config, database, pasted_job
from applypilot.dashboard import cards
from applypilot.database import count_jobs_by_stage, get_jobs_by_stage, reset_by_category
from applypilot.enrichment.detail import count_pending_detail
from applypilot.pasted_job import NotTailored, PastedJob, link_candidates, parse_pasted_job, pasted_url
from applypilot.scoring import cover_letter as cl
from applypilot.scoring import pdf, tailor
from applypilot.scoring.master_resume import load_master
from applypilot.skill_match import SKILLS_SUFFIX, sibling, skills_current, skills_to_json
from test_cover_batch_failures import LETTER
from test_master_tailor import FIXTURE, FakeLLM, entry_json, needs_tex, reply

MASTER_MTIME = datetime(2026, 11, 29, 12, tzinfo=UTC).timestamp()
LATER_MASTER_MTIME = datetime(2026, 12, 6, 12, tzinfo=UTC).timestamp()
BEFORE_MASTER = "2026-11-27T22:57:35.123155+00:00"
AFTER_MASTER = "2026-11-29T13:00:00.000000+00:00"
PROFILE = {"personal": {"full_name": "Jane Doe"}}
DESCRIPTION = "Train PyTorch models on sensor data for a robotics team."
SHORT_LETTER = "Dear Hiring Manager,\n\nI like robots.\n\nJane"
LEVER_URL = "https://jobs.lever.co/northwind/5d1c2b3a-0000-4000-8000-000000000001"
LINKEDIN_URL = "https://www.linkedin.com/jobs/view/4012345678"
OLD_RESUME = "Jane Doe\nOld tailored resume text\n"
MIN_SCORE = 8


class QualityLLM:
    """Stands in for the quality-tier LLM client at the network boundary; always replies with one letter."""

    def __init__(self, letter: str):
        self.letter = letter

    def chat(self, messages, max_tokens=4096, temperature=0.0):
        return self.letter


@pytest.fixture
def env(tmp_db, tmp_path, monkeypatch):
    master = tmp_path / "master_resume.tex"
    shutil.copy(FIXTURE, master)
    os.utime(master, (MASTER_MTIME, MASTER_MTIME))
    profile = tmp_path / "profile.json"
    profile.write_text(json.dumps(PROFILE), encoding="utf-8")
    monkeypatch.setattr(config, "MASTER_RESUME_PATH", master)
    monkeypatch.setattr(tailor, "MASTER_RESUME_PATH", master)
    monkeypatch.setattr(config, "PROFILE_PATH", profile)
    monkeypatch.setattr(config, "RESUME_PDF_DIR", tmp_path / "resumes")
    monkeypatch.setattr(tailor, "TAILORED_DIR", tmp_path / "tailored_resumes")
    monkeypatch.setattr(cl, "COVER_LETTER_DIR", tmp_path / "cover_letters")
    monkeypatch.setattr(cl, "get_client", lambda quality=False: QualityLLM(LETTER))
    # The browser that prints the letter PDF is an external process.
    monkeypatch.setattr(pdf, "render_pdf", lambda html, output_path, metadata=None: Path(output_path).write_bytes(b"%PDF"))
    return tmp_db()


def _paste(title="Machine Learning Engineer", company="Northwind", link="", description=DESCRIPTION,
           cover_letter=False) -> PastedJob:
    return PastedJob(title=title, company=company, link=link, description=description, cover_letter=cover_letter)


def _approving_llm() -> FakeLLM:
    master = load_master(FIXTURE)
    return FakeLLM(reply(
        entry_json(master, "peregrine-technologies", [0, 1, 2]),
        entry_json(master, "path-tracer", [0, 1]),
    ))


def _failing_fit_llm() -> FakeLLM:
    # One bullet never reaches the minimum rendered lines, so the fit loop ends in failed_fit.
    return FakeLLM(reply(entry_json(load_master(FIXTURE), "ios-virtual-location", [1])))


def _use_llm(monkeypatch, llm) -> None:
    monkeypatch.setattr(tailor, "ClaudeCliClient", lambda: llm)


def _row(conn, url: str) -> dict | None:
    row = conn.execute("SELECT * FROM jobs WHERE url = ?", (url,)).fetchone()
    return dict(row) if row else None


def _files() -> dict[Path, bytes]:
    dirs = (tailor.TAILORED_DIR, config.RESUME_PDF_DIR, cl.COVER_LETTER_DIR)
    return {p: p.read_bytes() for d in dirs if d.exists() for p in d.iterdir()}


@pytest.fixture
def tailored_row(env, seed_job):
    """A job with a master-era resume on disk; `tailored_at` decides whether the master is newer."""

    def _seed(suffix: str, tailored_at: str = AFTER_MASTER, **overrides) -> dict:
        url = overrides.pop("url", f"https://example.com/job/{suffix}")
        tailor.TAILORED_DIR.mkdir(exist_ok=True)
        txt = tailor.TAILORED_DIR / f"Jane_Doe_{suffix}.txt"
        txt.write_text(OLD_RESUME, encoding="utf-8")
        row = {"url": url, "title": "Machine Learning Engineer", "company": "Northwind", "full_description": DESCRIPTION,
               "state": "ready_to_apply", "tailored_resume_path": str(txt), "tailored_at": tailored_at,
               "cover_letter_path": None, "application_url": LEVER_URL, "fit_score": 9}
        row.update(overrides)
        return seed_job(env, url_suffix=suffix, **row)

    return _seed


# ── input ────────────────────────────────────────────────────────────────


def _payload(**overrides) -> dict:
    data = {"title": " Machine Learning Engineer ", "company": "Northwind ", "link": "",
            "description": f"\n{DESCRIPTION}\n", "coverLetter": True}
    data.update(overrides)
    return data


def test_parse_pasted_job_strips_the_text_fields():
    assert parse_pasted_job(_payload()) == _paste(cover_letter=True)


def test_parse_pasted_job_puts_the_title_and_company_on_one_line():
    # A tab or line break would end up in the resume's file name, which the web app refuses to serve.
    job = parse_pasted_job(_payload(title="Machine\tLearning\n Engineer", company="North\x1fwind\r\nLabs"))

    assert (job.title, job.company) == ("Machine Learning Engineer", "North wind Labs")


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"title": "  "}, "title"),
        ({"company": ""}, "company"),
        ({"description": "\n\n"}, "description"),
        ({"link": "linkedin.com/jobs/view/1"}, "link"),
        ({"link": "https:///jobs/1"}, "link"),
        ({"coverLetter": "yes"}, "coverLetter"),
        ({"title": 7}, "title"),
    ],
)
def test_parse_pasted_job_names_the_bad_field(overrides, field):
    with pytest.raises(ValueError, match=field):
        parse_pasted_job(_payload(**overrides))


@pytest.mark.parametrize("change", [{"extra": 1}, {"coverLetter": None}], ids=["unknown-key", "missing-key"])
def test_parse_pasted_job_requires_exactly_the_contract_keys(change):
    data = {k: v for k, v in _payload(**change).items() if v is not None}

    with pytest.raises(ValueError, match="keys"):
        parse_pasted_job(data)


# ── url ──────────────────────────────────────────────────────────────────


def test_a_linkless_paste_keeps_its_url_across_whitespace_and_case_changes():
    first = pasted_url("ML Engineer", "Northwind", "Train  models.\nShip them.")

    assert first.startswith("pasted://")
    assert first == pasted_url(" ml engineer", "NORTHWIND ", "Train models. Ship them.")
    assert first != pasted_url("ML Engineer", "Northwind", "Train models.")


def _find(conn, link: str) -> str | None:
    row = pasted_job.find_job(conn, _paste(link=link))
    return row["url"] if row else None


def test_a_link_with_a_trailing_slash_query_and_fragment_finds_the_stored_job(env, seed_job):
    seed_job(env, url=LEVER_URL)

    assert _find(env, f"{LEVER_URL}/?utm_source=linkedin#apply") == LEVER_URL


def test_a_link_equal_to_a_stored_application_url_finds_that_job(env, seed_job):
    seed_job(env, url=LINKEDIN_URL, application_url=LEVER_URL)

    assert _find(env, LEVER_URL) == LINKEDIN_URL


def test_a_greenhouse_embed_link_finds_the_job_stored_under_its_canonical_url(env, seed_job):
    canonical = "https://job-boards.greenhouse.io/stripe/jobs/7012345"
    seed_job(env, url=canonical, application_url=canonical)

    assert _find(env, "https://stripe.com/jobs/search?gh_jid=7012345") == canonical


@pytest.mark.parametrize("link", [
    "https://www.linkedin.com/jobs/view/machine-learning-engineer-at-northwind-4012345678?trk=public_jobs",
    "https://www.linkedin.com/jobs/view/4012345678/?refId=abc#top",
    "https://www.linkedin.com/jobs/collections/recommended/?currentJobId=4012345678",
    "https://ca.linkedin.com/jobs/search/?currentJobId=4012345678&keywords=ml",
])
def test_a_linkedin_link_in_any_copied_form_finds_the_stored_listing(env, seed_job, link):
    seed_job(env, url=LINKEDIN_URL)

    assert _find(env, link) == LINKEDIN_URL


def test_a_new_linkedin_link_is_stored_under_the_listing_url():
    assert link_candidates("https://www.linkedin.com/jobs/search/?currentJobId=4012345678")[0] == LINKEDIN_URL


def test_a_lookup_prefers_the_row_stored_under_the_link_itself(env, seed_job):
    seed_job(env, url=LINKEDIN_URL, application_url=LEVER_URL, tailored_resume_path="/r/a.txt")
    seed_job(env, url=LEVER_URL, application_url=LEVER_URL, tailored_resume_path=None)

    assert _find(env, LEVER_URL) == LEVER_URL


# ── tailoring ────────────────────────────────────────────────────────────


@needs_tex
def test_a_new_linkless_paste_stores_a_manual_application_with_its_resume_files(env, monkeypatch):
    _use_llm(monkeypatch, _approving_llm())

    result = pasted_job.tailor_pasted_job(_paste())

    url = pasted_url("Machine Learning Engineer", "Northwind", DESCRIPTION)
    row = _row(env, url)
    assert {k: row[k] for k in ("title", "company", "site", "full_description", "state", "apply_status",
                                "apply_category", "application_url", "fit_score")} == {
        "title": "Machine Learning Engineer", "company": "Northwind", "site": "pasted",
        "full_description": DESCRIPTION, "state": "manual_only", "apply_status": "manual",
        "apply_category": None, "application_url": None, "fit_score": None,
    }
    assert row["detail_scraped_at"] is not None
    txt = Path(row["tailored_resume_path"])
    assert result == {"url": url, "stem": txt.stem, "coverError": None}
    assert "Monte Carlo path tracer" in txt.read_text(encoding="utf-8")
    assert config.tailored_document(txt, "pdf").read_bytes().startswith(b"%PDF")
    assert txt.with_suffix(".tex").exists()
    assert not [p for p in _files() if p.name.endswith(tailor.STAGING_SUFFIX)]


@needs_tex
def test_a_paste_with_the_box_checked_also_writes_the_cover_letter(env, monkeypatch):
    _use_llm(monkeypatch, _approving_llm())

    result = pasted_job.tailor_pasted_job(_paste(cover_letter=True))

    letter_pdf = Path(_row(env, result["url"])["cover_letter_path"])
    assert result["coverError"] is None
    assert letter_pdf.name == f"{result['stem']}_CL.pdf"
    assert letter_pdf.with_suffix(".txt").read_text(encoding="utf-8") == LETTER


@needs_tex
def test_pasting_the_link_of_a_discovered_job_tailors_that_row_in_place(env, seed_job, monkeypatch):
    seed_job(env, url=LINKEDIN_URL, title="ML Eng", company="", full_description="Short scraped text.",
             state="scored", fit_score=6, application_url=None, apply_category="manual_only", apply_status="manual",
             tailored_resume_path=None, cover_letter_path=None, detail_error="timeout",
             detail_error_category="retriable")
    _use_llm(monkeypatch, _approving_llm())

    result = pasted_job.tailor_pasted_job(_paste(link=f"{LINKEDIN_URL}/?trk=flagship"))

    row = _row(env, LINKEDIN_URL)
    assert result["url"] == LINKEDIN_URL
    assert env.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1
    assert {k: row[k] for k in ("title", "company", "full_description", "site", "fit_score", "state",
                                "apply_status", "apply_category", "detail_error_category")} == {
        "title": "Machine Learning Engineer", "company": "Northwind", "full_description": DESCRIPTION,
        "site": "linkedin", "fit_score": 6, "state": "manual_only", "apply_status": "manual",
        "apply_category": None, "detail_error_category": None,
    }
    assert count_pending_detail(env) == 0


@needs_tex
def test_a_new_paste_that_fails_the_fit_rules_writes_nothing(env, monkeypatch):
    _use_llm(monkeypatch, _failing_fit_llm())

    with pytest.raises(NotTailored, match=r"^Not tailored: failed_fit: "):
        pasted_job.tailor_pasted_job(_paste())

    assert env.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
    assert _files() == {}


@needs_tex
def test_a_retailor_that_fails_the_fit_rules_keeps_the_previous_resume_and_row(env, tailored_row, monkeypatch):
    job = tailored_row("outdated", tailored_at=BEFORE_MASTER)
    before_files, before_row = _files(), _row(env, job["url"])
    _use_llm(monkeypatch, _failing_fit_llm())

    with pytest.raises(NotTailored, match="failed_fit"):
        pasted_job.tailor_pasted_job(_paste(link=job["url"]))

    assert _files() == before_files
    assert _row(env, job["url"]) == before_row


def test_the_failed_fit_reason_has_no_newlines(env, monkeypatch):
    bad = FakeLLM(reply({"id": "no-such-entry", "relevance": 8, "bullets": [{"index": 0, "text": "Made it up."}]}))
    _use_llm(monkeypatch, bad)

    with pytest.raises(NotTailored) as caught:
        pasted_job.tailor_pasted_job(_paste())

    assert "\n" not in str(caught.value)
    assert "no-such-entry" in str(caught.value)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"applied_at": AFTER_MASTER, "apply_status": "applied", "state": "applied"}, "Already applied: "),
        ({"state": "interview"}, "Already applied: "),
        ({"apply_status": "in_progress", "state": "applying"}, "Already applied: "),
        ({"apply_status": "in_progress", "state": "ready_to_apply"}, "Apply in progress: "),
    ],
    ids=["applied", "interview", "applying", "in-progress"],
)
def test_a_job_applied_to_or_being_applied_to_is_refused_untouched(env, tailored_row, monkeypatch, overrides, message):
    job = tailored_row("taken", tailored_at=BEFORE_MASTER, **overrides)
    before = _row(env, job["url"])
    llm = _approving_llm()
    _use_llm(monkeypatch, llm)

    with pytest.raises(NotTailored, match=f"^{message}{job['url']}$"):
        pasted_job.tailor_pasted_job(_paste(link=job["url"]))

    assert _row(env, job["url"]) == before
    assert llm.prompts == []


def test_a_posting_applied_to_through_another_listing_is_refused_untouched(env, tailored_row, monkeypatch):
    listing = tailored_row("a-listing", tailored_at=BEFORE_MASTER)
    applied = tailored_row("z-applied", applied_at=AFTER_MASTER, apply_status="applied", state="applied")
    before = _row(env, listing["url"])
    llm = _approving_llm()
    _use_llm(monkeypatch, llm)

    with pytest.raises(NotTailored, match=f"^Already applied: {applied['url']}$"):
        pasted_job.tailor_pasted_job(_paste(link=LEVER_URL))

    assert _row(env, listing["url"]) == before
    assert llm.prompts == []


class ObservingLLM:
    """Delegates to a FakeLLM and runs `on_call` before each reply, i.e. during the LLM phase."""

    def __init__(self, inner: FakeLLM, on_call):
        self.inner = inner
        self.on_call = on_call

    def chat(self, messages, temperature=0.0, max_tokens=4096):
        self.on_call()
        return self.inner.chat(messages, temperature=temperature, max_tokens=max_tokens)


@needs_tex
def test_a_job_apply_takes_during_the_llm_phase_keeps_its_row_and_files(env, tailored_row, monkeypatch, tmp_path):
    job = tailored_row("raced", tailored_at=BEFORE_MASTER)
    before_files, before_row = _files(), _row(env, job["url"])

    def acquire():
        apply_conn = sqlite3.connect(tmp_path / "applypilot.db")
        apply_conn.execute("UPDATE jobs SET apply_status='in_progress', agent_id='worker-0' WHERE url=?", (job["url"],))
        apply_conn.commit()
        apply_conn.close()

    _use_llm(monkeypatch, ObservingLLM(_approving_llm(), acquire))

    with pytest.raises(NotTailored, match=f"^Apply took this job meanwhile: {job['url']}$"):
        pasted_job.tailor_pasted_job(_paste(link=job["url"]))

    after = _row(env, job["url"])
    assert {k: after[k] for k in ("state", "tailored_at", "tailored_resume_path")} == {
        k: before_row[k] for k in ("state", "tailored_at", "tailored_resume_path")}
    assert _files() == before_files


@needs_tex
def test_a_posting_apply_takes_through_another_listing_during_the_llm_phase_writes_nothing(
        env, seed_job, monkeypatch, tmp_path):
    listing = seed_job(env, url=LINKEDIN_URL, application_url=LEVER_URL, apply_status=None, state="scored",
                       tailored_resume_path=None, cover_letter_path=None)
    twin = seed_job(env, url_suffix="twin", application_url=LEVER_URL, apply_status=None, state="ready_to_apply")

    def acquire():
        apply_conn = sqlite3.connect(tmp_path / "applypilot.db")
        apply_conn.execute("UPDATE jobs SET apply_status='in_progress', agent_id='worker-0' WHERE url=?", (twin["url"],))
        apply_conn.commit()
        apply_conn.close()

    _use_llm(monkeypatch, ObservingLLM(_approving_llm(), acquire))

    before = _row(env, listing["url"])

    with pytest.raises(NotTailored, match=f"^Apply took this job meanwhile: {twin['url']}$"):
        pasted_job.tailor_pasted_job(_paste(link=LINKEDIN_URL))

    assert _row(env, listing["url"]) == before
    assert _files() == {}


def test_a_resubmit_with_a_current_resume_and_the_same_description_reuses_it(env, tailored_row, monkeypatch):
    job = tailored_row("current", title="ML Engineer II", application_url=None, state="manual_only",
                       apply_status="manual")
    llm = _approving_llm()
    _use_llm(monkeypatch, llm)

    result = pasted_job.tailor_pasted_job(_paste(link=job["url"], title="Renamed", description=f"  {DESCRIPTION} "))

    row = _row(env, job["url"])
    assert result == {"url": job["url"], "stem": Path(job["tailored_resume_path"]).stem, "coverError": None}
    assert llm.prompts == []
    assert (row["title"], row["tailored_at"], row["state"]) == ("ML Engineer II", AFTER_MASTER, "manual_only")
    assert Path(job["tailored_resume_path"]).read_text(encoding="utf-8") == OLD_RESUME


def test_reusing_a_pipeline_resume_takes_the_job_out_of_auto_apply(env, tailored_row):
    job = tailored_row("queued", apply_category="blocked_auth", apply_status="failed", apply_error="login")

    pasted_job.tailor_pasted_job(_paste(link=job["url"]))

    row = _row(env, job["url"])
    assert (row["state"], row["apply_status"], row["apply_category"], row["apply_error"]) == (
        "manual_only", "manual", None, None)


def test_a_reuse_apply_takes_between_the_check_and_the_write_leaves_the_job_with_apply(
        env, tailored_row, monkeypatch, tmp_path):
    job = tailored_row("reuse-raced")
    real_master_changed_at = tailor.master_changed_at

    def acquire_then_read(path):
        # The master's mtime is read after the first check; apply acquiring here is the race.
        apply_conn = sqlite3.connect(tmp_path / "applypilot.db")
        apply_conn.execute("UPDATE jobs SET apply_status='in_progress', agent_id='worker-0' WHERE url=?", (job["url"],))
        apply_conn.commit()
        apply_conn.close()
        return real_master_changed_at(path)

    monkeypatch.setattr(tailor, "master_changed_at", acquire_then_read)

    with pytest.raises(NotTailored, match=f"^Apply took this job meanwhile: {job['url']}$"):
        pasted_job.tailor_pasted_job(_paste(link=job["url"]))

    row = _row(env, job["url"])
    assert (row["state"], row["apply_status"], row["agent_id"]) == ("ready_to_apply", "in_progress", "worker-0")


@needs_tex
def test_a_resubmit_after_the_master_changed_retailors_and_clears_the_letter(env, tailored_row, monkeypatch):
    job = tailored_row("stale", tailored_at=BEFORE_MASTER, cover_letter_path="/old/letter_CL.pdf",
                       cover_letter_at=BEFORE_MASTER, cover_attempts=2)
    _use_llm(monkeypatch, _approving_llm())

    pasted_job.tailor_pasted_job(_paste(link=job["url"]))

    row = _row(env, job["url"])
    assert row["tailored_at"] > AFTER_MASTER
    assert (row["cover_letter_path"], row["cover_letter_at"], row["cover_attempts"]) == (None, None, 0)
    assert "Monte Carlo path tracer" in Path(row["tailored_resume_path"]).read_text(encoding="utf-8")


@needs_tex
def test_a_resubmit_with_a_new_description_retailors_for_that_text(env, tailored_row, monkeypatch):
    job = tailored_row("edited", title="ML Engineer II")
    _use_llm(monkeypatch, _approving_llm())
    edited = DESCRIPTION + " Also ship the data pipeline."

    pasted_job.tailor_pasted_job(_paste(link=job["url"], description=edited))

    row = _row(env, job["url"])
    assert (row["full_description"], row["title"]) == (edited, "Machine Learning Engineer")
    assert row["tailored_at"] > AFTER_MASTER


@needs_tex
def test_a_new_description_drops_the_job_skills_extracted_from_the_old_one(env, monkeypatch):
    _use_llm(monkeypatch, _approving_llm())
    first = pasted_job.tailor_pasted_job(_paste(link=LEVER_URL))
    txt = Path(_row(env, first["url"])["tailored_resume_path"])
    sibling(txt, SKILLS_SUFFIX).write_text(json.dumps(skills_to_json([])), encoding="utf-8")
    _use_llm(monkeypatch, _approving_llm())

    pasted_job.tailor_pasted_job(_paste(link=LEVER_URL, description=DESCRIPTION + " Also ship the data pipeline."))

    assert not skills_current(txt)


@needs_tex
def test_a_retailor_for_the_same_description_keeps_the_extracted_job_skills(env, monkeypatch):
    _use_llm(monkeypatch, _approving_llm())
    first = pasted_job.tailor_pasted_job(_paste(link=LEVER_URL))
    txt = Path(_row(env, first["url"])["tailored_resume_path"])
    sibling(txt, SKILLS_SUFFIX).write_text(json.dumps(skills_to_json([])), encoding="utf-8")
    os.utime(config.MASTER_RESUME_PATH, (datetime.now(UTC).timestamp() + 60,) * 2)
    _use_llm(monkeypatch, _approving_llm())

    pasted_job.tailor_pasted_job(_paste(link=LEVER_URL))

    assert skills_current(txt)


# ── cover letter ─────────────────────────────────────────────────────────


def test_a_reused_resume_gets_its_missing_letter(env, tailored_row):
    job = tailored_row("letter")

    result = pasted_job.tailor_pasted_job(_paste(link=job["url"], cover_letter=True))

    letter_pdf = Path(_row(env, job["url"])["cover_letter_path"])
    assert result["coverError"] is None
    assert letter_pdf.with_suffix(".txt").read_text(encoding="utf-8") == LETTER


def test_a_rejected_letter_is_reported_and_keeps_the_resume(env, tailored_row, monkeypatch):
    job = tailored_row("rejected")
    monkeypatch.setattr(cl, "get_client", lambda quality=False: QualityLLM(SHORT_LETTER))

    result = pasted_job.tailor_pasted_job(_paste(link=job["url"], cover_letter=True))

    row = _row(env, job["url"])
    assert result["coverError"].startswith("validation failed: ")
    assert (row["state"], row["tailored_resume_path"], row["cover_letter_path"]) == (
        "manual_only", job["tailored_resume_path"], None)


def test_an_unchecked_box_writes_no_letter(env, tailored_row):
    job = tailored_row("no-letter")

    pasted_job.tailor_pasted_job(_paste(link=job["url"], cover_letter=False))

    assert _row(env, job["url"])["cover_letter_path"] is None


# ── the pipeline leaves a pasted job alone ───────────────────────────────


@pytest.fixture
def pasted(env, tailored_row):
    """A job pasted over a pipeline row that every stage would otherwise take: scored high, with an apply URL."""
    job = tailored_row("pasted", fit_score=9, eligibility="eligible", discovered_at=AFTER_MASTER,
                       detail_scraped_at=AFTER_MASTER)
    pasted_job.tailor_pasted_job(_paste(link=job["url"]))
    return job["url"]


def _urls(conn, stage: str) -> set[str]:
    return {j["url"] for j in get_jobs_by_stage(conn, stage, min_score=0, max_age_days=0)}


@needs_tex
def test_enrichment_does_not_fetch_a_new_pasted_job(env, monkeypatch):
    _use_llm(monkeypatch, _approving_llm())

    pasted_job.tailor_pasted_job(_paste())

    assert count_pending_detail(env) == 0


def test_scoring_does_not_select_an_unscored_pasted_job(env, pasted):
    env.execute("UPDATE jobs SET fit_score = NULL, score_error = NULL WHERE url = ?", (pasted,))
    env.commit()

    assert pasted not in _urls(env, "pending_score")


@pytest.mark.parametrize("stage", ["pending_tailor", "pending_cover"])
def test_tailor_and_cover_stages_do_not_select_a_pasted_job(env, pasted, stage):
    assert count_jobs_by_stage(env, stage, min_score=0, max_age_days=0) == 0


def test_bulk_retailor_skips_a_pasted_job_after_the_master_changes(env, pasted):
    os.utime(config.MASTER_RESUME_PATH, (LATER_MASTER_MTIME, LATER_MASTER_MTIME))

    assert tailor._retailor_jobs(env, None) == []


def test_apply_resets_leave_a_pasted_job_alone(env, pasted):
    from applypilot.apply.launcher import reset_failed

    before = _row(env, pasted)

    assert (reset_by_category("manual_only", env), reset_failed()) == (0, 0)
    assert _row(env, pasted) == before


def test_auto_apply_never_takes_a_pasted_job_or_its_twin_listing(env, pasted, seed_job, monkeypatch):
    from applypilot.apply.launcher import acquire_job

    monkeypatch.setattr(config, "get_company_limit", lambda key: (-1, 30), raising=False)
    seed_job(env, url_suffix="twin", application_url=pasted, fit_score=10, company="other-employer")

    assert acquire_job(min_score=0, max_age_days=0) is None


def test_the_dashboard_lists_a_pasted_job_as_apply_manually_with_its_letter(env, tailored_row):
    job = tailored_row("shown")
    pasted_job.tailor_pasted_job(_paste(link=job["url"], cover_letter=True))

    card = next(c for c in cards.pipeline_snapshot()["jobs"] if c["url"] == job["url"])

    assert (card["stage"], card["tab"], card["alwaysShown"], card["coverLetter"]) == (
        "apply_manually", "active", True, LETTER)


# ── mark applied ─────────────────────────────────────────────────────────


def test_marking_a_manual_application_applied_records_it(env, pasted):
    pasted_job.mark_manual_applied(pasted)

    row = _row(env, pasted)
    assert (row["state"], row["apply_status"]) == ("applied", "applied")
    assert row["applied_at"] is not None
    assert database.get_applied_jobs(env)[0]["url"] == pasted


@pytest.mark.parametrize("state", ["scored", "tailored"])
def test_marking_a_pipeline_job_applied_records_it(env, seed_job, state):
    job = seed_job(env, state=state, apply_status=None)

    pasted_job.mark_manual_applied(job["url"])

    row = _row(env, job["url"])
    assert (row["state"], row["apply_status"]) == ("applied", "applied")
    assert row["applied_at"] is not None


@pytest.mark.parametrize(
    ("overrides", "state"),
    [
        ({"state": "ready_to_apply", "apply_status": "in_progress"}, "ready_to_apply"),
        ({"state": "applied", "apply_status": "applied", "applied_at": AFTER_MASTER}, "applied"),
        ({"state": "responded", "apply_status": "applied", "applied_at": AFTER_MASTER}, "responded"),
    ],
    ids=["apply-in-progress", "applied", "responded"],
)
def test_marking_a_job_apply_holds_or_already_sent_is_refused_untouched(env, seed_job, overrides, state):
    job = seed_job(env, **overrides)
    before = _row(env, job["url"])

    with pytest.raises(ValueError, match=f"^Not markable: {state}$"):
        pasted_job.mark_manual_applied(job["url"])

    assert _row(env, job["url"]) == before


def test_marking_an_unknown_job_is_refused(env):
    with pytest.raises(LookupError, match="no job with url 'pasted://0000'"):
        pasted_job.mark_manual_applied("pasted://0000")
