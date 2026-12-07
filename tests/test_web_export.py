"""JSON export behind the web app: pipeline paging and filters, skill-match index and per-job blocks."""

import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from applypilot import config, database, llm, skill_dashboard, web_export
from applypilot.scoring.master_resume import load_master, to_plain_text
from applypilot.scoring.master_tailor import extract_json
from applypilot.skill_dashboard import PREVIEW_PREFIX, preview_dir, preview_stem
from applypilot.skill_match import (
    MATCH_SUFFIX,
    SKILLS_SUFFIX,
    parse_skills,
    sibling,
    skills_to_json,
)

FIXTURES = Path(__file__).parent / "fixtures"
MASTER = FIXTURES / "master_resume_sample.tex"
TRIO = FIXTURES / "skill_match"
STEM = "Jane_Doe_Software_Engineer_c2db09a6"
LLM_REPLY = (TRIO / "llm_skills_response.json").read_text(encoding="utf-8")
JUDGE_REPLY = (TRIO / "llm_judge_response.json").read_text(encoding="utf-8")
MASTER_JUDGE_REPLY = (TRIO / "llm_master_judge_response.json").read_text(encoding="utf-8")
COVER_LETTER = (TRIO / f"{STEM}_CL.txt").read_text(encoding="utf-8")
JD_TEXT = (TRIO / f"{STEM}_JOB.txt").read_text(encoding="utf-8").partition("\n\n")[2].strip()
GAP_NAMES = ("Software architecture", "Product design", "Cross-functional collaboration",
             "Technical documentation", "Production support", "Problem solving")
CANON_REPLY = json.dumps({"labels": {name: name for name in GAP_NAMES}})
MASTER_MTIME = datetime(2026, 11, 29, 12, tzinfo=UTC).timestamp()
BEFORE_MASTER = "2026-11-27T22:57:35.123155+00:00"
AFTER_MASTER = "2026-11-29T13:00:00.000000+00:00"
PLAIN = {"tailored_resume_path": None, "cover_letter_path": None}
# An applied job is listed however long ago it was posted, so any fixed posted_at reaches the card.
APPLIED = {"applied_at": "2026-08-10T12:00:00+00:00", "apply_status": "applied"}
REPLY_BY_PROMPT_START = {"Decide which job-description skills": JUDGE_REPLY, "Group skill names": CANON_REPLY}


class FakeClient:
    """Answers extraction, judge and gap-grouping prompts with the fixture reply for that prompt."""

    def __init__(self):
        self.prompts: list[str] = []

    def ask(self, prompt: str, **_) -> str:
        self.prompts.append(prompt)
        reply = next((reply for start, reply in REPLY_BY_PROMPT_START.items() if prompt.startswith(start)), LLM_REPLY)
        if reply is JUDGE_REPLY and "TAILORED RESUME" not in prompt:
            return MASTER_JUDGE_REPLY
        return reply


PROFILE = {"personal": {"full_name": "Jane Doe"}}


@pytest.fixture
def conn(tmp_db, monkeypatch, tmp_path):
    profile = tmp_path / "profile.json"
    profile.write_text(json.dumps(PROFILE), encoding="utf-8")
    monkeypatch.setattr(config, "PROFILE_PATH", profile)
    master = tmp_path / MASTER.name
    shutil.copy(MASTER, master)
    os.utime(master, (MASTER_MTIME, MASTER_MTIME))
    monkeypatch.setattr(config, "MASTER_RESUME_PATH", master)
    monkeypatch.setattr(config, "RESUME_PDF_DIR", tmp_path / "resumes")
    return tmp_db()


def _pdf(path: Path, label: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"%PDF-1.4 " + label.encode())
    return path


def _copy_trio(directory: Path, stem: str, with_skills: bool) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    for path in TRIO.glob(f"{STEM}*"):
        shutil.copy(path, directory / path.name.replace(STEM, stem))
    tailored = directory / f"{stem}.txt"
    _pdf(config.tailored_document(tailored, "pdf"), f"resume {stem}")
    if with_skills:
        skills = skills_to_json(parse_skills(extract_json(LLM_REPLY)))
        sibling(tailored, SKILLS_SUFFIX).write_text(json.dumps(skills), encoding="utf-8")
    return tailored


@pytest.fixture
def tailored_jobs(conn, seed_job, tmp_path):
    cached = _copy_trio(tmp_path / "tr", STEM, with_skills=True)
    uncached = _copy_trio(tmp_path / "tr", "Jane_Doe_Backend_Engineer_0badf00d", with_skills=False)
    seed_job(conn, url_suffix="cached", title="Software Engineer", company="Grist",
             tailored_resume_path=str(cached), tailored_at=AFTER_MASTER, fit_score=9, state="ready_to_apply",
             cover_letter_path=str(_pdf(cached.parent / f"{STEM}_CL.pdf", "letter")))
    seed_job(conn, url_suffix="uncached", title="Backend Engineer", company="Plover",
             tailored_resume_path=str(uncached), tailored_at=AFTER_MASTER, fit_score=8, state="tailored",
             cover_letter_path=None)
    return cached, uncached


def _card(snapshot: dict, title: str) -> dict:
    return next(job for job in snapshot["jobs"] if job["title"] == title)


def test_pipeline_snapshot_lists_jobs_best_fit_first(conn, seed_job):
    for score in (5, None, 9):
        seed_job(conn, title=f"Fit {score}", fit_score=score, **PLAIN)

    titles = [job["title"] for job in web_export.pipeline_snapshot()["jobs"]]

    assert titles == ["Fit 9", "Fit 5", "Fit None"]


def test_pipeline_snapshot_classifies_stage_and_tab(conn, seed_job):
    seed_job(conn, title="Strong", fit_score=8, **PLAIN)
    seed_job(conn, title="Weak", fit_score=4, **PLAIN)

    snapshot = web_export.pipeline_snapshot()

    assert (_card(snapshot, "Strong")["stage"], _card(snapshot, "Strong")["tab"]) == ("scored_high", "active")
    assert (_card(snapshot, "Weak")["stage"], _card(snapshot, "Weak")["tab"]) == ("scored", "archive")


def test_pipeline_snapshot_flags_post_scoring_jobs_as_exempt_from_the_score_gate(conn, seed_job):
    seed_job(conn, title="Ready", fit_score=2, cover_letter_path=str(TRIO / f"{STEM}_CL.pdf"))
    seed_job(conn, title="Scored", fit_score=9, **PLAIN)

    snapshot = web_export.pipeline_snapshot()

    assert _card(snapshot, "Ready")["alwaysShown"] is True
    assert _card(snapshot, "Scored")["alwaysShown"] is False


def test_pipeline_snapshot_splits_reasoning_into_keywords_and_summary(conn, seed_job):
    seed_job(conn, title="Reasoned", score_reasoning="python, sql\nStrong backend overlap.", **PLAIN)

    card = _card(web_export.pipeline_snapshot(), "Reasoned")

    assert (card["keywords"], card["reasoning"]) == ("python, sql", "Strong backend overlap.")


def test_pipeline_snapshot_funnel_counts_stages(conn, seed_job):
    seed_job(conn, fit_score=8, **PLAIN)
    seed_job(conn, fit_score=None, full_description=None, **PLAIN)

    funnel = {step["label"]: step["count"] for step in web_export.pipeline_snapshot()["funnel"]}

    assert (funnel["Discovered"], funnel["Enriched"], funnel["Scored"]) == (2, 1, 1)


def test_pipeline_card_names_a_direct_scraper_employer_by_its_site(conn, seed_job):
    seed_job(conn, title="Direct", company=None, site="Anduril Industries", strategy="greenhouse_api", **PLAIN)

    assert _card(web_export.pipeline_snapshot(), "Direct")["company"] == "Anduril Industries"


def test_pipeline_card_of_a_board_listing_with_no_employer_signal_names_none(conn, seed_job):
    seed_job(conn, title="Board", company=None, site="linkedin", strategy="jobspy",
             application_url="https://www.linkedin.com/jobs/view/1", **PLAIN)

    assert _card(web_export.pipeline_snapshot(), "Board")["company"] == ""


def _unnamed_cached_job(conn) -> None:
    """The cached tailored job as a LinkedIn listing with no stored company, applying through Eccalon's Lever board."""
    conn.execute("UPDATE jobs SET company = NULL, site = 'linkedin', strategy = 'jobspy', application_url = ? "
                 "WHERE title = 'Software Engineer'", ("https://jobs.lever.co/eccalon/abc",))
    conn.commit()


def test_skill_index_and_page_name_the_employer_and_never_the_job_board(tailored_jobs, conn, tmp_path):
    _unnamed_cached_job(conn)
    out = tmp_path / "web_data"

    web_export.write_snapshot(out, FakeClient())

    index_row = next(job for job in _read(out / web_export.SKILL_INDEX_FILE)["jobs"] if job["stem"] == STEM)
    assert index_row["company"] == "Eccalon"
    assert _read(out / "skills" / f"{STEM}.json")["company"] == "Eccalon"
    assert _card(_read(out / web_export.PIPELINE_FILE), "Software Engineer")["company"] == "Eccalon"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2026-08-07", "2026-08-07"),
        ("August 20, 2026", "2026-08-20"),
        ("August  4, 2026", "2026-08-04"),
        ("2026-06-29T19:11:45-04:00", "2026-06-29T23:11:45+00:00"),
        ("2026-07-30T17:58:58.496+00:00", "2026-07-30T17:58:58.496000+00:00"),
    ],
)
def test_pipeline_card_normalizes_each_scraper_posted_at_format(conn, seed_job, raw, expected):
    seed_job(conn, title="Posted", posted_at=raw, **APPLIED, **PLAIN)

    assert _card(web_export.pipeline_snapshot(), "Posted")["postedAt"] == expected


DASHBOARD_HOST_TZ = "America/New_York"


@pytest.fixture
def host_tz(monkeypatch):
    """The dashboard host's local timezone, which decides the calendar day a job was announced on."""
    monkeypatch.setenv("TZ", DASHBOARD_HOST_TZ)
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.mark.parametrize(
    ("posted_at", "discovered_at", "announced"),
    [
        ("2026-08-01", "2026-08-07T10:00:00+00:00", "2026-08-01"),
        (None, "2026-08-07T10:00:00+00:00", "2026-08-07"),
        ("2026-09-01", "2026-08-07T10:00:00+00:00", "2026-08-07"),
        ("1994-03-02", "2026-08-07T10:00:00+00:00", "1994-03-02"),
        # 21:00 in New York on the 29th is the 30th in UTC; the host sees the 29th.
        ("2026-06-29T21:00:00-04:00", "2026-08-07T10:00:00+00:00", "2026-06-29"),
        # Found at 21:30 New York time on the 6th, already the 7th in UTC.
        (None, "2026-08-07T01:30:00+00:00", "2026-08-06"),
        (None, "2026-08-07T04:30:00+00:00", "2026-08-07"),
        # A bare posting date is the day as written, even when discovery's local day is earlier.
        ("2026-08-07", "2026-08-07T02:00:00+00:00", "2026-08-06"),
        ("2026-08-06", "2026-08-07T12:00:00+00:00", "2026-08-06"),
    ],
    ids=["posted-first", "no-posted", "posted-after-found", "junk-1994", "posted-offset-local-day",
         "found-before-local-midnight", "found-after-local-midnight", "found-local-evening-before-posted-day",
         "bare-posted-day"],
)
def test_pipeline_card_carries_the_local_day_the_job_was_announced(
        conn, seed_job, host_tz, posted_at, discovered_at, announced):
    seed_job(conn, title="Dated", posted_at=posted_at, discovered_at=discovered_at, **APPLIED, **PLAIN)

    assert _card(web_export.pipeline_snapshot(), "Dated")["announcedOn"] == announced


def test_a_named_month_posting_is_announced_on_its_day_once_stored_dates_are_normalized(conn, seed_job, host_tz):
    seed_job(conn, title="Amazon", posted_at="May  7, 2026", discovered_at="2026-08-07T10:00:00+00:00",
             **APPLIED, **PLAIN)

    database.normalize_posted_dates(conn)

    assert _card(web_export.pipeline_snapshot(), "Amazon")["announcedOn"] == "2026-05-07"


def test_pipeline_snapshot_raises_for_an_unreadable_discovery_time(conn, seed_job):
    seed_job(conn, posted_at=None, discovered_at="sometime", **APPLIED, **PLAIN)

    with pytest.raises(ValueError, match="sometime"):
        web_export.pipeline_snapshot()


def test_pipeline_snapshot_raises_for_a_discovery_time_with_no_timezone(conn, seed_job):
    seed_job(conn, posted_at=None, discovered_at="2026-08-07T10:00:00", **APPLIED, **PLAIN)

    with pytest.raises(ValueError, match="no timezone"):
        web_export.pipeline_snapshot()


def test_pipeline_card_without_posted_at_carries_discovered_at(conn, seed_job):
    row = seed_job(conn, title="Unposted", posted_at=None, **PLAIN)

    card = _card(web_export.pipeline_snapshot(), "Unposted")

    assert (card["postedAt"], card["discoveredAt"]) == (None, row["discovered_at"])


@pytest.mark.parametrize("raw", ["3 days ago", "2026-06-29T19:11:45"])
def test_pipeline_snapshot_raises_on_an_unrecognized_posted_at(conn, seed_job, raw):
    seed_job(conn, posted_at=raw, **APPLIED, **PLAIN)

    with pytest.raises(ValueError, match="posted_at"):
        web_export.pipeline_snapshot()


def test_pipeline_card_links_a_tailored_job_only_to_a_skill_page_on_disk(tailored_jobs):
    stems = {job["title"]: job["skillStem"] for job in web_export.pipeline_snapshot({STEM})["jobs"]}

    assert stems == {"Software Engineer": STEM, "Backend Engineer": None}


def test_pipeline_card_of_a_tailored_job_with_cached_skills_but_no_page_has_no_link(tailored_jobs):
    stems = {job["title"]: job["skillStem"] for job in web_export.pipeline_snapshot()["jobs"]}

    assert stems == {"Software Engineer": None, "Backend Engineer": None}


def _skill_job(stem: str = STEM) -> dict:
    views, _ = web_export.skill_views(FakeClient())
    return web_export.skill_job(next(v for v in views if v.stem == stem), web_export.master_changed_at(config.MASTER_RESUME_PATH))


def test_pipeline_card_carries_the_cover_letter_text(tailored_jobs):
    snapshot = web_export.pipeline_snapshot()

    assert _card(snapshot, "Software Engineer")["coverLetter"] == COVER_LETTER
    assert _card(snapshot, "Backend Engineer")["coverLetter"] is None


def test_pipeline_card_of_a_legacy_docx_cover_letter_has_no_text(conn, seed_job):
    seed_job(conn, title="Old", fit_score=8, tailored_resume_path=None, cover_letter_path="/gone/Old_CL.docx")

    assert _card(web_export.pipeline_snapshot(), "Old")["coverLetter"] is None


def test_skill_job_carries_the_cover_letter_text(tailored_jobs):
    assert _skill_job()["coverLetter"] == COVER_LETTER


def test_skill_job_carries_when_it_was_tailored(tailored_jobs):
    assert _skill_job()["tailoring"] == {"at": AFTER_MASTER, "outdated": False, "retailorable": True}


def test_skill_job_tailored_before_the_master_changed_is_outdated(tailored_jobs, conn):
    conn.execute("UPDATE jobs SET tailored_at = ? WHERE title = 'Software Engineer'", (BEFORE_MASTER,))
    conn.commit()

    assert _skill_job()["tailoring"]["outdated"] is True


def test_skill_job_of_an_applied_job_cannot_be_retailored(tailored_jobs, conn):
    conn.execute("UPDATE jobs SET state = 'applied' WHERE title = 'Software Engineer'")
    conn.commit()

    assert _skill_job()["tailoring"]["retailorable"] is False


def test_skill_index_lists_cached_jobs_and_counts_pending(tailored_jobs):
    index = web_export.skill_index(*web_export.skill_views(FakeClient()), FakeClient())

    assert [job["stem"] for job in index["jobs"]] == [STEM]
    assert index["pending"] == 1
    assert {gap["name"] for gap in index["gaps"]} == set(GAP_NAMES)


def test_skill_index_gap_rows_follow_the_web_contract(tailored_jobs):
    gaps = web_export.skill_index(*web_export.skill_views(FakeClient()), FakeClient())["gaps"]

    collaboration = next(gap for gap in gaps if gap["name"] == "Cross-functional collaboration")
    assert collaboration == {
        "name": "Cross-functional collaboration", "kind": "soft", "dropped": 1, "absent": 0,
        "required": 1, "variants": ["Cross-functional collaboration"],
    }


def test_skill_index_counts_add_up_to_total(tailored_jobs):
    job = web_export.skill_index(*web_export.skill_views(FakeClient()), FakeClient())["jobs"][0]

    assert sum(job["counts"].values()) == job["total"]
    matched = job["counts"]["matched"] + job["counts"]["implied"]
    assert job["matchPercent"] == round(100 * matched / job["total"])


def test_skill_job_resume_blocks_rebuild_the_tailored_resume(tailored_jobs):
    cached, _ = tailored_jobs
    data = _skill_job()

    lines = [line.strip() for line in cached.read_text(encoding="utf-8").splitlines() if line.strip()]
    rebuilt = []
    for block in data["resume"]:
        text = "".join(run["text"] for run in block["runs"])
        prefix = "- " if block["kind"] == "li" else ""
        suffix = f" | {block['right']}" if block["right"] else ""
        rebuilt.append(prefix + text + suffix)
    assert rebuilt == lines


def test_skill_job_colours_a_skill_the_same_in_jd_and_resume(tailored_jobs):
    data = _skill_job()
    index = next(i for i, s in enumerate(data["skills"]) if s["name"] == "TypeScript")

    def colours(blocks):
        return {run["cls"] for block in blocks for run in block["runs"] if run["text"] == "TypeScript" and index in run["skills"]}

    assert colours(data["jd"]) == colours(data["resume"]) == {data["skills"][index]["cls"]}


def test_skill_job_marks_implied_bullets(tailored_jobs):
    data = _skill_job()
    index = next(i for i, s in enumerate(data["skills"]) if s["name"] == "Code review")

    implied = [b for b in data["resume"] if index in b["implied"]]
    assert any("merging 5 pull requests" in "".join(r["text"] for r in b["runs"]) for b in implied)


def test_skill_job_gap_sources_name_master_entries(tailored_jobs):
    skills = {s["name"]: s for s in _skill_job()["skills"]}

    assert skills["Cross-functional collaboration"]["status"] == "dropped"
    assert skills["Cross-functional collaboration"]["sources"] == ["Connected Traffic Intelligence"]
    assert skills["Production support"] == {**skills["Production support"], "status": "absent", "sources": []}


def test_skill_job_entries_carry_kind_evidence_and_note(tailored_jobs):
    skills = {s["name"]: s for s in _skill_job()["skills"]}

    assert {k: skills["TypeScript"][k] for k in ("kind", "status", "evidence", "note")} == {
        "kind": "technical", "status": "matched", "evidence": [], "note": "",
    }
    assert {k: skills["Software testing"][k] for k in ("status", "evidence", "note")} == {
        "status": "implied", "evidence": [14, 20], "note": "Authored automated test suites run in CI",
    }
    assert skills["Cross-functional collaboration"]["kind"] == "soft"


def test_extract_pending_skills_caches_them_for_the_index(tailored_jobs):
    _, uncached = tailored_jobs

    assert web_export.extract_pending_skills(FakeClient()) == 1
    assert sibling(uncached, SKILLS_SUFFIX).exists()
    assert web_export.skill_views(FakeClient())[1] == 0


def test_stale_skills_cache_counts_as_pending(tailored_jobs):
    cached, _ = tailored_jobs
    sibling(cached, SKILLS_SUFFIX).write_text(json.dumps({"skills": []}), encoding="utf-8")

    assert web_export.skill_views(FakeClient())[1] == 2


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_refresh_writes_the_snapshot_files(tailored_jobs, tmp_path):
    out = tmp_path / "web_data"

    web_export.refresh(out, FakeClient())

    index = _read(out / web_export.SKILL_INDEX_FILE)
    assert index["pending"] == 0
    assert {job["stem"] for job in index["jobs"]} == {STEM, "Jane_Doe_Backend_Engineer_0badf00d"}
    assert _read(out / "skills" / f"{STEM}.json")["stem"] == STEM
    assert len(_read(out / web_export.PIPELINE_FILE)["jobs"]) == 2
    assert not list(out.rglob("*.tmp"))


class LlmDown:
    def ask(self, prompt: str, **_) -> str:
        raise ConnectionError("LLM unreachable")


class JudgeDown(FakeClient):
    """Extracts skills, then fails the judge call, as an export killed after extraction leaves things."""

    def ask(self, prompt: str, **kwargs) -> str:
        if prompt.startswith(JUDGE_PROMPT_START):
            raise ConnectionError("LLM unreachable")
        return super().ask(prompt, **kwargs)


JUDGE_PROMPT_START = next(start for start, reply in REPLY_BY_PROMPT_START.items() if reply is JUDGE_REPLY)


def _stems_in(path: Path) -> dict[str, str | None]:
    return {job["title"]: job["skillStem"] for job in _read(path)["jobs"]}


def test_refresh_writes_the_job_list_before_the_skill_work(tailored_jobs, tmp_path):
    out = tmp_path / "web_data"

    with pytest.raises(ConnectionError):
        web_export.refresh(out, LlmDown())

    assert {job["title"] for job in _read(out / web_export.PIPELINE_FILE)["jobs"]} == {
        "Software Engineer", "Backend Engineer",
    }


def test_refresh_links_no_job_whose_skill_page_it_has_not_written(tailored_jobs, tmp_path):
    out = tmp_path / "web_data"

    with pytest.raises(ConnectionError):
        web_export.refresh(out, JudgeDown())

    assert _stems_in(out / web_export.PIPELINE_FILE) == {"Software Engineer": None, "Backend Engineer": None}
    assert not list((out / "skills").glob("*.json"))


def test_refresh_links_every_tailored_job_to_the_page_it_wrote(tailored_jobs, tmp_path):
    out = tmp_path / "web_data"
    cached, uncached = tailored_jobs

    web_export.refresh(out, FakeClient())

    assert _stems_in(out / web_export.PIPELINE_FILE) == {
        "Software Engineer": cached.stem, "Backend Engineer": uncached.stem,
    }
    assert (out / "skills" / f"{cached.stem}.json").exists()
    assert (out / "skills" / f"{uncached.stem}.json").exists()


def test_refresh_with_nothing_new_links_the_pages_already_on_disk_before_the_skill_work(tailored_jobs, tmp_path):
    out = tmp_path / "web_data"
    cached, uncached = tailored_jobs
    web_export.refresh(out, FakeClient())
    (out / web_export.PIPELINE_FILE).unlink()
    config.tailored_document(cached, "pdf").unlink()

    with pytest.raises(FileNotFoundError):
        web_export.refresh(out, FakeClient())

    assert _stems_in(out / web_export.PIPELINE_FILE) == {
        "Software Engineer": cached.stem, "Backend Engineer": uncached.stem,
    }


class CanonDown(FakeClient):
    """Extracts and judges skills, then fails the gap-grouping call that comes after every page is written."""

    def ask(self, prompt: str, **kwargs) -> str:
        if prompt.startswith(CANON_PROMPT_START):
            raise ConnectionError("LLM unreachable")
        return super().ask(prompt, **kwargs)


CANON_PROMPT_START = next(start for start, reply in REPLY_BY_PROMPT_START.items() if reply is CANON_REPLY)


def _missing_pages(out: Path) -> set[str]:
    """Tailored skill pages the job list or the skill index links that are not on disk."""
    linked = {job["skillStem"] for job in _read(out / web_export.PIPELINE_FILE)["jobs"]}
    linked |= {job["stem"] for job in _read(out / web_export.SKILL_INDEX_FILE)["jobs"]}
    tailored = {stem for stem in linked if stem and not stem.startswith(PREVIEW_PREFIX)}
    return {stem for stem in tailored if not (out / "skills" / f"{stem}.json").exists()}


def test_a_refresh_failing_after_the_pages_leaves_no_link_to_a_page_it_removed(conn, tailored_jobs, tmp_path):
    out = tmp_path / "web_data"
    cached, _ = tailored_jobs
    web_export.refresh(out, FakeClient())
    conn.execute("UPDATE jobs SET tailored_resume_path = NULL WHERE tailored_resume_path = ?", (str(cached),))
    conn.commit()
    skill_dashboard.canon_path().unlink()

    with pytest.raises(ConnectionError):
        web_export.refresh(out, CanonDown())

    assert _missing_pages(out) == set()


def test_a_skill_page_is_written_only_once_its_documents_are_published(tailored_jobs, tmp_path):
    out = tmp_path / "web_data"
    _, uncached = tailored_jobs
    config.tailored_document(uncached, "pdf").unlink()

    with pytest.raises(FileNotFoundError):
        web_export.refresh(out, FakeClient())

    pages = [_read(page) for page in (out / "skills").glob("*.json")]
    documents = {pdf.name for pdf in (out / "documents").glob("*.pdf")}
    assert {name for page in pages for name in (page["resumePdf"], page["coverLetterPdf"]) if name} <= documents
    assert uncached.stem not in {page["stem"] for page in pages}


def test_write_snapshot_removes_pages_of_jobs_no_longer_tailored(tailored_jobs, tmp_path):
    out = tmp_path / "web_data"
    stale = out / "skills" / "Gone_Job_deadbeef.json"
    stale.parent.mkdir(parents=True)
    stale.write_text("{}", encoding="utf-8")

    web_export.write_snapshot(out, FakeClient())

    assert sorted(p.name for p in (out / "skills").iterdir()) == [f"{STEM}.json"]


LOCK_WAIT_S = 0.5
EXPORT_TIMEOUT_S = 30


class Background:
    """Runs `target` in a thread and keeps what it returned or raised."""

    def __init__(self, target):
        self.result = self.error = None
        self._thread = threading.Thread(target=self._run, args=(target,))
        self._thread.start()

    def _run(self, target):
        try:
            self.result = target()
        except BaseException as error:
            self.error = error

    def finished_within(self, seconds: float) -> bool:
        self._thread.join(seconds)
        return not self._thread.is_alive()


@pytest.mark.parametrize("export", [web_export.refresh, web_export.write_snapshot])
def test_an_export_writes_nothing_while_another_holds_the_snapshot_lock(tailored_jobs, tmp_path, export):
    out = tmp_path / "web_data"

    with web_export.snapshot_lock(out):
        run = Background(lambda: export(out, FakeClient()))
        assert not run.finished_within(LOCK_WAIT_S)
        assert [p.name for p in out.iterdir() if not p.name.startswith(".")] == []

    assert run.finished_within(EXPORT_TIMEOUT_S)
    assert run.error is None
    assert _stems_in(out / web_export.PIPELINE_FILE)["Software Engineer"] == STEM
    assert (out / web_export.SKILL_INDEX_FILE).exists()


def test_a_skill_preview_does_not_wait_for_the_snapshot_lock(untailored, tmp_path):
    with web_export.snapshot_lock(tmp_path / "web_data"):
        run = Background(lambda: _preview(tmp_path, FakeClient()))
        assert run.finished_within(EXPORT_TIMEOUT_S)

    assert run.error is None
    assert run.result["stem"] == preview_stem(PREVIEW_URL)


PREVIEW_URL = "https://example.com/job/untailored"


@pytest.fixture
def untailored(conn, seed_job):
    return seed_job(conn, url_suffix="untailored", title="Software Engineer", company="Grist",
                    full_description=JD_TEXT, fit_score=8, **PLAIN)


def test_preview_stem_is_stable_per_url_and_prefixed():
    stem = preview_stem(PREVIEW_URL)

    assert stem == preview_stem(PREVIEW_URL)
    assert stem != preview_stem(PREVIEW_URL + "?ref=2")
    assert stem.startswith(PREVIEW_PREFIX) and not STEM.startswith(PREVIEW_PREFIX)


def test_pipeline_card_links_untailored_scored_jobs_to_their_preview(conn, seed_job, untailored):
    seed_job(conn, title="Unscored", fit_score=None, **PLAIN)
    seed_job(conn, title="No description", full_description=None, fit_score=8, **PLAIN)

    stems = {job["title"]: job["skillStem"] for job in web_export.pipeline_snapshot()["jobs"]}

    assert stems == {"Software Engineer": preview_stem(PREVIEW_URL), "Unscored": None, "No description": None}


def _preview(tmp_path, client) -> dict:
    return _read(web_export.write_skill_preview(tmp_path / "web_data", PREVIEW_URL, client))


def test_skill_preview_matches_against_the_master_resume(untailored, tmp_path):
    data = _preview(tmp_path, FakeClient())

    assert (data["stem"], data["resumeSource"], data["title"]) == (preview_stem(PREVIEW_URL), "master", "Software Engineer")
    assert data["counts"] == {"matched": 4, "implied": 9, "dropped": 0, "absent": 4}
    collaboration = next(s for s in data["skills"] if s["name"] == "Cross-functional collaboration")
    assert (collaboration["status"], collaboration["evidence"]) == ("implied", [15])


def test_skill_preview_has_no_tailoring(untailored, tmp_path):
    assert _preview(tmp_path, FakeClient())["tailoring"] is None


def test_skill_preview_resume_blocks_rebuild_the_master_plain_text(untailored, tmp_path):
    data = _preview(tmp_path, FakeClient())

    lines = [line.strip() for line in to_plain_text(load_master(MASTER)).splitlines() if line.strip()]
    rebuilt = []
    for block in data["resume"]:
        text = "".join(run["text"] for run in block["runs"])
        prefix = "- " if block["kind"] == "li" else ""
        suffix = f" | {block['right']}" if block["right"] else ""
        rebuilt.append(prefix + text + suffix)
    assert rebuilt == lines


def test_skill_preview_caches_sidecars_and_reuses_them(untailored, tmp_path):
    first = FakeClient()
    _preview(tmp_path, first)
    second = FakeClient()
    _preview(tmp_path, second)

    stem = preview_stem(PREVIEW_URL)
    assert (preview_dir() / f"{stem}{SKILLS_SUFFIX}").exists() and (preview_dir() / f"{stem}{MATCH_SUFFIX}").exists()
    assert (len(first.prompts), second.prompts) == (2, [])


def test_skill_preview_of_a_job_without_description_raises(conn, seed_job, tmp_path):
    seed_job(conn, url_suffix="untailored", full_description="  ", fit_score=8, **PLAIN)

    with pytest.raises(ValueError, match="has no description"):
        _preview(tmp_path, FakeClient())
    assert not (tmp_path / "web_data" / "skills").exists()


def test_skill_preview_of_an_unknown_job_raises(conn, tmp_path):
    with pytest.raises(LookupError, match="no job with url"):
        _preview(tmp_path, FakeClient())


def test_skill_previews_stay_out_of_the_gap_index(tailored_jobs, untailored, tmp_path):
    _preview(tmp_path, FakeClient())

    web_export.write_snapshot(tmp_path / "web_data", FakeClient())

    index = _read(tmp_path / "web_data" / web_export.SKILL_INDEX_FILE)
    assert {job["stem"] for job in index["jobs"]} == {STEM}
    assert sum(gap["dropped"] + gap["absent"] for gap in index["gaps"]) == 6


def test_cli_skill_job_writes_the_preview_page(untailored, tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "get_client", lambda quality: FakeClient())

    web_export.main([str(tmp_path / "web_data"), "--skill-job", PREVIEW_URL])

    page = tmp_path / "web_data" / "skills" / f"{preview_stem(PREVIEW_URL)}.json"
    assert _read(page)["resumeSource"] == "master"


DOCUMENTS = "documents"


def test_write_snapshot_publishes_the_resume_and_letter_pdfs_named_on_the_page(tailored_jobs, tmp_path):
    cached, _ = tailored_jobs
    out = tmp_path / "web_data"

    web_export.write_snapshot(out, FakeClient())

    page = _read(out / "skills" / f"{STEM}.json")
    assert (page["resumePdf"], page["coverLetterPdf"]) == (f"{STEM}.pdf", f"{STEM}_CL.pdf")
    resume_source = config.tailored_document(cached, "pdf")
    assert (out / DOCUMENTS / page["resumePdf"]).read_bytes() == resume_source.read_bytes()
    assert (out / DOCUMENTS / page["coverLetterPdf"]).samefile(cached.parent / f"{STEM}_CL.pdf")


def test_published_documents_are_links_to_the_sources(tailored_jobs, tmp_path):
    cached, _ = tailored_jobs
    out = tmp_path / "web_data"

    web_export.write_snapshot(out, FakeClient())

    assert (out / DOCUMENTS / f"{STEM}.pdf").samefile(config.tailored_document(cached, "pdf"))


def test_a_replaced_resume_pdf_is_published_again(tailored_jobs, tmp_path):
    cached, _ = tailored_jobs
    out = tmp_path / "web_data"
    web_export.write_snapshot(out, FakeClient())
    source = config.tailored_document(cached, "pdf")
    newer = _pdf(source.with_name("newer.pdf"), "re-tailored")
    os.replace(newer, source)

    web_export.write_snapshot(out, FakeClient())

    assert (out / DOCUMENTS / f"{STEM}.pdf").read_bytes() == b"%PDF-1.4 re-tailored"


def test_a_job_with_a_docx_letter_publishes_only_its_resume(tailored_jobs, conn, tmp_path):
    conn.execute("UPDATE jobs SET cover_letter_path = ? WHERE tailored_resume_path = ?",
                 (str(tmp_path / f"{STEM}_CL.docx"), str(tailored_jobs[0])))
    conn.commit()
    out = tmp_path / "web_data"

    web_export.write_snapshot(out, FakeClient())

    assert _read(out / "skills" / f"{STEM}.json")["coverLetterPdf"] is None
    assert sorted(p.name for p in (out / DOCUMENTS).iterdir()) == [f"{STEM}.pdf"]


def test_write_snapshot_removes_documents_no_page_offers(tailored_jobs, tmp_path):
    out = tmp_path / "web_data"
    _pdf(out / DOCUMENTS / "Gone_Job_deadbeef.pdf", "gone")

    web_export.write_snapshot(out, FakeClient())

    assert sorted(p.name for p in (out / DOCUMENTS).iterdir()) == [f"{STEM}.pdf", f"{STEM}_CL.pdf"]


def test_write_snapshot_raises_when_a_tailored_resume_has_no_pdf(tailored_jobs, tmp_path):
    config.tailored_document(tailored_jobs[0], "pdf").unlink()

    with pytest.raises(FileNotFoundError):
        web_export.write_snapshot(tmp_path / "web_data", FakeClient())


def test_skill_preview_offers_no_documents(untailored, tmp_path):
    data = _preview(tmp_path, FakeClient())

    assert (data["resumePdf"], data["coverLetterPdf"]) == (None, None)
    assert (data["resumeDownloadName"], data["coverLetterDownloadName"]) == (None, None)


def _download_names(page: dict) -> tuple[str | None, str | None]:
    return page["resumeDownloadName"], page["coverLetterDownloadName"]


def test_skill_page_downloads_are_named_for_the_candidate_and_employer(tailored_jobs, tmp_path):
    out = tmp_path / "web_data"

    web_export.write_snapshot(out, FakeClient())

    page = _read(out / "skills" / f"{STEM}.json")
    assert _download_names(page) == ("Jane_Doe-Grist.pdf", "Jane_Doe-Grist-Cover_Letter.pdf")
    assert (page["resumePdf"], page["coverLetterPdf"]) == (f"{STEM}.pdf", f"{STEM}_CL.pdf")


def test_skill_page_downloads_with_no_known_employer_say_what_they_are(tailored_jobs, conn, tmp_path):
    conn.execute("UPDATE jobs SET company = NULL, site = 'linkedin', strategy = 'jobspy', application_url = NULL "
                 "WHERE title = 'Software Engineer'")
    conn.commit()
    out = tmp_path / "web_data"

    web_export.write_snapshot(out, FakeClient())

    page = _read(out / "skills" / f"{STEM}.json")
    assert _download_names(page) == ("Jane_Doe_Resume.pdf", "Jane_Doe_Cover_Letter.pdf")


def test_skill_page_downloads_for_an_employer_known_only_by_its_ats_tenant_say_what_they_are(
        tailored_jobs, conn, tmp_path):
    conn.execute("UPDATE jobs SET company = NULL, site = 'indeed', strategy = 'jobspy', "
                 "application_url = 'https://job-boards.greenhouse.io/mdtkangaroo/jobs/1' WHERE title = 'Software Engineer'")
    conn.commit()
    out = tmp_path / "web_data"

    web_export.write_snapshot(out, FakeClient())

    page = _read(out / "skills" / f"{STEM}.json")
    assert page["company"] == "Mdtkangaroo"
    assert _download_names(page) == ("Jane_Doe_Resume.pdf", "Jane_Doe_Cover_Letter.pdf")


def test_a_job_with_no_letter_pdf_offers_no_letter_download_name(tailored_jobs, conn, tmp_path):
    conn.execute("UPDATE jobs SET cover_letter_path = ? WHERE tailored_resume_path = ?",
                 (str(tmp_path / f"{STEM}_CL.docx"), str(tailored_jobs[0])))
    conn.commit()
    out = tmp_path / "web_data"

    web_export.write_snapshot(out, FakeClient())

    assert _download_names(_read(out / "skills" / f"{STEM}.json")) == ("Jane_Doe-Grist.pdf", None)


PASTE_URL = "https://example.com/job/paste-cli"


@pytest.fixture
def paste_env(conn, seed_job, tmp_path, monkeypatch):
    """A job whose current resume matches the pasted text, so a paste reuses it with no tailoring call."""
    monkeypatch.setattr(config, "load_env", lambda: None)
    monkeypatch.setattr(llm, "get_client", lambda quality=False: FakeClient())
    tailored = _copy_trio(tmp_path / "tr", STEM, with_skills=True)
    seed_job(conn, url=PASTE_URL, title="Software Engineer", company="Grist", full_description=JD_TEXT,
             tailored_resume_path=str(tailored), tailored_at=AFTER_MASTER, fit_score=9, state="ready_to_apply",
             cover_letter_path=None)
    return tmp_path / "web_data"


def _stdin(monkeypatch, payload: dict) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))


def _paste_payload(**overrides) -> dict:
    return {"title": "Software Engineer", "company": "Grist", "link": PASTE_URL, "description": JD_TEXT,
            "coverLetter": False, **overrides}


def test_cli_paste_prints_the_result_as_its_last_line_and_writes_the_page(paste_env, monkeypatch, capsys):
    _stdin(monkeypatch, _paste_payload())

    web_export.main([str(paste_env), "--paste"])

    last = [line for line in capsys.readouterr().out.splitlines() if line.strip()][-1]
    assert json.loads(last) == {"url": PASTE_URL, "stem": STEM, "coverError": None}
    page = _read(paste_env / "skills" / f"{STEM}.json")
    assert (page["state"], page["resumePdf"]) == ("manual_only", f"{STEM}.pdf")
    assert _card(_read(paste_env / web_export.PIPELINE_FILE), "Software Engineer")["stage"] == "apply_manually"


def test_cli_paste_of_an_applied_job_exits_with_the_reason(paste_env, conn, monkeypatch):
    conn.execute("UPDATE jobs SET applied_at = ?, apply_status = 'applied', state = 'applied'", (AFTER_MASTER,))
    conn.commit()
    _stdin(monkeypatch, _paste_payload())

    with pytest.raises(SystemExit) as exited:
        web_export.main([str(paste_env), "--paste"])

    assert exited.value.code == f"Already applied: {PASTE_URL}"


def test_cli_mark_applied_records_the_application_and_rewrites_the_snapshot(paste_env, monkeypatch):
    _stdin(monkeypatch, _paste_payload())
    web_export.main([str(paste_env), "--paste"])

    web_export.main([str(paste_env), f"--mark-applied={PASTE_URL}"])

    card = _card(_read(paste_env / web_export.PIPELINE_FILE), "Software Engineer")
    assert (card["stage"], card["tab"]) == ("applied", "applied")


def test_cli_mark_applied_refuses_a_job_that_is_not_a_manual_application(paste_env):
    with pytest.raises(ValueError, match="^Not a manual application: ready_to_apply$"):
        web_export.main([str(paste_env), f"--mark-applied={PASTE_URL}"])


def test_cli_mark_applied_with_an_empty_url_looks_up_no_job_instead_of_refreshing(paste_env):
    with pytest.raises(LookupError, match="^no job with url ''$"):
        web_export.main([str(paste_env), "--mark-applied="])

    assert not (paste_env / web_export.PIPELINE_FILE).exists()


def _run_cli(app_dir: Path, stdin: str, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "APPLYPILOT_DIR": str(app_dir), "PYTHONPATH": str(Path(web_export.__file__).parents[1])}
    return subprocess.run([sys.executable, "-m", "applypilot.web_export", str(app_dir / "web_data"), *args],
                          input=stdin, capture_output=True, text=True, env=env, cwd=app_dir, timeout=120)


def _last_line(text: str) -> str:
    return [line for line in text.splitlines() if line.strip()][-1]


@pytest.fixture
def cli_app_dir(paste_env, conn, tmp_path):
    """The paste_env job under an APPLYPILOT_DIR of its own, for a real `python -m` run."""
    shutil.copy(MASTER, tmp_path / "master_resume.tex")
    return tmp_path


def test_cli_paste_refusal_exits_1_with_the_reason_as_the_last_stderr_line(cli_app_dir, conn):
    conn.execute("UPDATE jobs SET apply_status = 'in_progress'")
    conn.commit()

    done = _run_cli(cli_app_dir, json.dumps(_paste_payload()), "--paste")

    assert (done.returncode, _last_line(done.stderr)) == (1, f"Apply in progress: {PASTE_URL}")


def test_cli_paste_with_an_unknown_key_exits_1_with_a_value_error(cli_app_dir):
    done = _run_cli(cli_app_dir, json.dumps(_paste_payload(extra=1)), "--paste")

    assert done.returncode == 1
    assert _last_line(done.stderr).startswith("ValueError: paste must have exactly the keys")


def test_cli_mark_applied_of_an_unknown_job_exits_1_with_a_lookup_error(cli_app_dir):
    done = _run_cli(cli_app_dir, "", "--mark-applied=pasted://0000")

    assert (done.returncode, _last_line(done.stderr)) == (1, "LookupError: no job with url 'pasted://0000'")

PASTE_STATE = {"state": "manual_only", "apply_status": "manual", "application_url": None, "cover_letter_path": None}


def _ago(days: int) -> str:
    return (datetime.now(UTC) - timedelta(days=days)).isoformat()


def _long_date(days: int) -> str:
    """A posted_at in the 'Month D, YYYY' form some scrapers store, which SQLite cannot read."""
    return (datetime.now(UTC) - timedelta(days=days)).strftime("%B %d, %Y")


def _listed_titles() -> set[str]:
    return {job["title"] for job in web_export.pipeline_snapshot()["jobs"]}


def test_export_drops_a_job_announced_31_days_ago_and_keeps_one_announced_29_days_ago(conn, seed_job, posting_retention):
    seed_job(conn, title="Old", discovered_at=_ago(31), **PLAIN)
    seed_job(conn, title="Recent", discovered_at=_ago(29), **PLAIN)

    assert _listed_titles() == {"Recent"}


def test_an_applied_job_announced_a_year_ago_stays_on_the_applied_tab(conn, seed_job, posting_retention):
    seed_job(conn, title="Sent", discovered_at=_ago(365), posted_at=_ago(370)[:10], applied_at=_ago(360),
             apply_status="applied", state="applied", **PLAIN)

    card = web_export.pipeline_snapshot()["jobs"][0]

    assert (card["title"], card["tab"]) == ("Sent", "applied")


def test_a_job_found_last_week_but_posted_three_months_ago_is_dropped(conn, seed_job, posting_retention):
    seed_job(conn, title="Reposted", discovered_at=_ago(7), posted_at=_ago(90)[:10], **PLAIN)
    seed_job(conn, title="Fresh", discovered_at=_ago(7), posted_at=_ago(8)[:10], **PLAIN)

    assert _listed_titles() == {"Fresh"}


def test_an_unreadable_posted_at_falls_back_to_discovered_at(conn, seed_job, posting_retention):
    seed_job(conn, title="Found long ago", discovered_at=_ago(40), posted_at=_long_date(3), **PLAIN)
    seed_job(conn, title="Found lately", discovered_at=_ago(3), posted_at=_long_date(100), **PLAIN)

    assert _listed_titles() == {"Found lately"}


def test_a_hand_application_ages_from_its_tailoring(conn, seed_job, posting_retention):
    seed_job(conn, title="Pasted today", discovered_at=_ago(90), tailored_at=_ago(0), **PASTE_STATE)
    seed_job(conn, title="Pasted last month", discovered_at=_ago(90), tailored_at=_ago(31), **PASTE_STATE)

    snapshot = web_export.pipeline_snapshot()

    assert [(job["title"], job["stage"]) for job in snapshot["jobs"]] == [("Pasted today", "apply_manually")]


def test_the_funnel_counts_the_jobs_the_list_holds(conn, seed_job, posting_retention):
    seed_job(conn, title="Discovered", full_description=None, fit_score=None, **PLAIN)
    seed_job(conn, title="Scored", fit_score=6, **PLAIN)
    seed_job(conn, title="Expired scored", fit_score=9, discovered_at=_ago(60), **PLAIN)
    seed_job(conn, title="Expired tailored", discovered_at=_ago(60), tailored_resume_path="/tmp/old.txt",
             cover_letter_path=None)
    seed_job(conn, title="Applied", discovered_at=_ago(200), applied_at=_ago(150), apply_status="applied", **PLAIN)

    snapshot = web_export.pipeline_snapshot()

    funnel = {step["label"]: step["count"] for step in snapshot["funnel"]}
    assert len(snapshot["jobs"]) == 3
    assert funnel == {"Discovered": 3, "Enriched": 2, "Scored": 2, "Tailored": 0, "Cover Letter": 0, "Applied": 1}


def test_an_expired_tailored_job_loses_its_page_index_row_and_documents(conn, tailored_jobs, tmp_path, posting_retention):
    out = tmp_path / "web_data"
    web_export.write_snapshot(out, FakeClient())
    assert (out / "skills" / f"{STEM}.json").exists()
    conn.execute("UPDATE jobs SET discovered_at = ? WHERE tailored_resume_path = ?", (_ago(31), str(tailored_jobs[0])))
    conn.commit()

    web_export.write_snapshot(out, FakeClient())

    index = _read(out / web_export.SKILL_INDEX_FILE)
    pipeline = _read(out / web_export.PIPELINE_FILE)
    assert STEM not in {job["stem"] for job in index["jobs"]}
    assert not (out / "skills" / f"{STEM}.json").exists()
    assert not [doc.name for doc in (out / DOCUMENTS).iterdir() if doc.name.startswith(STEM)]
    assert [job["title"] for job in pipeline["jobs"]] == ["Backend Engineer"]


def test_retention_zero_lists_every_job(conn, seed_job, monkeypatch):
    monkeypatch.setitem(config.DEFAULTS, "posting_retention_days", 0)
    seed_job(conn, title="Ancient", discovered_at=_ago(400), **PLAIN)

    assert _listed_titles() == {"Ancient"}
