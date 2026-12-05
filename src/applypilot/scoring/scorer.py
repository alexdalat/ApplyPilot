"""Job fit scoring: LLM-powered evaluation of candidate-job match quality.

Scores jobs on a 1-10 scale by comparing the user's resume against each
job description. All personal data is loaded at runtime from the user's
profile and resume file.
"""

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

from applypilot.config import MASTER_RESUME_PATH, load_profile
from applypilot.database import get_connection, get_jobs_by_stage, write_with_retry
from applypilot.llm import get_client
from applypilot.scoring.master_resume import load_master, to_plain_text

log = logging.getLogger(__name__)


# ── Scoring Prompt ────────────────────────────────────────────────────────

SCORE_PROMPT_TEMPLATE = """You are a job fit evaluator. Given a candidate's resume and a job description, score how well the candidate fits the role.

THE CANDIDATE: {candidate_summary}

⚠️ GEOGRAPHY CHECK — DO THIS FIRST, BEFORE ANYTHING ELSE:
The candidate is US-based and will relocate anywhere in the US, Canada, or Europe (including the UK).
A role located in, or restricted to, any other region (Asia, Latin America, Middle East, Africa, Oceania) is INELIGIBLE.
Read the FULL description for buried sentences like "This role will be remote and based in India".
A perfect tech stack on an ineligible-region role is still INELIGIBLE.

Output ELIGIBILITY: non_us_only when the role's hiring location is restricted to a region outside the
US, Canada and Europe, even if the role is remote. Output ELIGIBILITY: eligible otherwise
(US, Canada, Europe, global-remote, or no restriction).

Common signals for non_us_only:
- "based in (India|Singapore|Brazil|Australia|...)"
- "Remote — (APAC|LATAM|India|Australia)"
- IST / SGT / AEST timezone requirement
- A required spoken language other than English that the candidate doesn't list

If non_us_only, you MAY still produce a SCORE based on tech-stack fit (for audit), but the
eligibility tag is what determines whether the application proceeds.

SCORING CRITERIA:
The candidate is EARLY CAREER: a new grad with internship experience. The right roles are new grad, entry level, early career, junior, associate, or level I (e.g. "Software Engineer I", "SDE I"), and untitled roles asking for 0-2 years of experience.

- 10: Near-perfect match. An early-career software, ML, AI or data engineering role whose required skills are on the candidate's resume. The candidate would be a top-tier applicant with minimal gaps.
- 9: Excellent match. Early-career role with strong skills alignment and 1-2 gaps in secondary skills or a slightly different domain.
- 7-8: Good match. Early-career role where the candidate has most required skills. Minor gaps in specific frameworks or domain, easily bridged.
- 5-6: Moderate match. Engineering role with a different primary stack, or one asking for 3-4 years of experience.
- 3-4: Weak match. Role asking for 5+ years or titled Senior/Staff/Principal/Lead/level II+, a wrong specialization (frontend-only, mobile), or a non-engineering role with some technical overlap.
- 1-2: Poor match. Non-engineering role (recruiting, design, marketing, product management, sales), completely different field, OR a role restricted to a region outside the US, Canada and Europe.

ADDITIONAL RULES:
- Non-engineering roles (recruiters, designers, PMs, marketing, sales, executive search) score 1-2 MAX regardless of seniority or domain.
- Roles whose PRIMARY requirement is a language that is not on the candidate's resume score 4-6 max depending on transferability.
- Management, executive, solutions engineer/architect, and consulting roles score 1-3.
- Distinguish REQUIRED skills from NICE-TO-HAVE. Only penalize for missing required skills.
- Value transferable experience: internships, research, and projects count as real experience for an early-career role.

You MUST include all four lines below. Do not skip REASONING.

ELIGIBILITY: [eligible|non_us_only]
SCORE: [1-10]
KEYWORDS: [comma-separated ATS keywords from the job description that match or could match the candidate]
REASONING: [2-3 sentences explaining the score, what matched well, and any gaps. If non_us_only, name the country/region.]"""


# ── Rule-based pre-filter (catches obvious ineligible before LLM call) ─────
#
# Patterns validated 2026-04-23 against 5,938 historical scored jobs.
# Any pattern that would reject more than 1-2 jobs scored >=8 is omitted
# (those rare false positives tend to be LLM mis-scores anyway — jobs
# titled "Junior" / "Intern" don't belong in a Senior/Staff queue).

# Patterns that make a job ineligible regardless of tech stack.
# Checked against title + location field only (not full description, to avoid
# false positives from US companies mentioning global offices).
_INELIGIBLE_TITLE_PATTERNS = re.compile(
    # Regions outside the US, Canada and Europe
    r'\bAPAC\b'
    r'|\bLATAM\b'
    r'|\bMENA\b'
    r'|\bTOLA\b'                    # sales region: Texas/Oklahoma/Louisiana/Arkansas
    r'|\bANZ\b'                     # Australia/New Zealand
    # Seniority mismatches: the candidate is a new grad looking for full-time work.
    r'|\bIntern(ship)?\b'
    r'|\bCo-?op\b'
    r'|\b(Senior|Sr\.?|Principal|Lead|Manager|Director|Head of|VP)\b'
    r'|(?<!Technical )\bStaff\b'
    r'|\b(II|III|IV)\b'
    r'|\b(Engineer|Developer|Scientist|SDE)\s+[2-5]\b'
    # Sales-adjacency and consulting (not IC engineering)
    r'|\bSales Engineer\b'
    r'|\bSolutions? (Engineer|Architect)\b'
    r'|\bConsult(ing|ant)\b'
    r'|\bPre[- ]?[Ss]ales\b'
    r'|\bCustomer Success Engineer\b'
    # Retail / warehouse / service roles (filter out Costco + similar noise)
    r'|\bCashier\b|\bBaker\b|\bCake Decorator\b|\bButcher\b|\bMeat Cutter\b'
    r'|\bGas Station Attendant\b|\bPharmacy Technician\b|\bHearing Aid Dispenser\b'
    r'|\bStocker\b|\bForklift\b|\bWarehouse Associate\b|\bTruck Driver\b'
    r'|\bBakery Clerk\b|\bDeli Clerk\b|\bProduce Clerk\b|\bMember Service\b'
    r'|\bOptician\b|\bOptical\b'
    # Non-engineering roles
    r'|\bRecruiter\b'
    r'|\bTalent Acquisition\b|\bTalent Scout\b|\bTalent Sourcer\b'
    r'|\bAccount Manager\b|\bAccount Executive\b'
    r'|\bUX Designer\b|\bUI Designer\b|\bProduct Designer\b|\bGraphic Designer\b'
    # Specialist IC roles outside the target stack (mobile, legacy enterprise)
    r'|\bAndroid Engineer\b|\biOS Engineer\b|\bMobile Engineer\b'
    r'|\bSalesforce Developer\b|\bApex Developer\b'
    r'|\bMainframe Engineer\b|\bCOBOL Developer\b|\bTIBCO\b',
    re.IGNORECASE,
)

# Patterns checked against the location field specifically.
# Location field names a country outside the US, Canada and Europe → ineligible.
_INELIGIBLE_LOCATION_PATTERNS = re.compile(
    # Regions outside the US, Canada and Europe
    r'\bAPAC\b'
    # Asia
    r'|\bIndia\b|\bSingapore\b|\bJapan\b|\bVietnam\b|\bThailand\b'
    r'|\bPhilippines\b|\bIndonesia\b|\bKorea\b|\bTaiwan\b|\bHong Kong\b'
    r'|\bChina\b|\bPakistan\b|\bBangladesh\b|\bMalaysia\b'
    # Latin America
    r'|\bBrazil\b|\bBrasil\b|(?<!New )\bMexico\b|\bMéxico\b|\bArgentina\b'
    r'|\bChile\b|\bColombia\b|\bPeru\b|\bUruguay\b'
    # Middle East / Africa
    r'|\bEgypt\b|\bNigeria\b|\bKenya\b|\bSouth Africa\b|\bIsrael\b'
    r'|\bTurkey\b|\bTürkiye\b|\bUAE\b|\bSaudi Arabia\b'
    # Oceania
    r'|\bAustralia\b|\bNew Zealand\b',
    re.IGNORECASE,
)

# Description-level region patterns. Patterns intentionally narrow — must
# explicitly RESTRICT to a region outside the US, Canada and Europe, not merely
# mention global offices. The stored eligibility value stays 'non_us_only' so
# existing rows and downstream filters keep working.
_INELIGIBLE_DESC_PATTERNS = re.compile(
    r'Remote\s*[\(\-—–]\s*(APAC|LATAM|India|Brazil|Mexico|Argentina|Colombia|Australia|New\s+Zealand|Singapore|Philippines)'
    r'|APAC\s*(only|region|remote|based)'
    r'|based\s+in\s+(the\s+)?(India|Brazil|Mexico|Argentina|Colombia|Australia|New\s+Zealand|Singapore|Japan|Israel|South\s+Africa|Philippines|Vietnam|China)'
    r'|will\s+be\s+remote\s+and\s+based\s+in\s+(the\s+)?(India|Brazil|Mexico|Australia|Singapore|Philippines)'
    r'|right\s+to\s+work\s+in\s+(India|Australia|New\s+Zealand|Singapore)'
    # Timezone restrictions
    r'|IST\s+timezone'
    r'|(SGT|AEST|AEDT)\s+timezone',
    re.IGNORECASE,
)

# Window scanned for description-level patterns. Bumped from 800 to 6000 chars
# 2026-04-30 — Twilio buried a region restriction in a paragraph below the
# requirements list, past the 800-char head.
_DESC_SCAN_CHARS = 6000


def _check_ineligible(job: dict) -> str | None:
    """Return an ineligibility reason for an obviously out-of-scope title or region, else None.

    Checked before the LLM call to save tokens and ensure consistency.
    Scans title, location field, and the first ``_DESC_SCAN_CHARS`` of the
    description.
    """
    title = job.get("title") or ""
    location = job.get("location") or ""
    desc_head = (job.get("full_description") or "")[:_DESC_SCAN_CHARS]

    if _INELIGIBLE_TITLE_PATTERNS.search(title):
        return f"excluded title: {title}"
    if location and _INELIGIBLE_LOCATION_PATTERNS.search(location):
        return f"out-of-region location: {location}"
    m = _INELIGIBLE_DESC_PATTERNS.search(desc_head)
    if m:
        return f"out-of-region description: {m.group(0)[:80]}"
    return None


def _parse_score_response(response: str) -> dict:
    """Parse the LLM's score response into structured data.

    Args:
        response: Raw LLM response text.

    Returns:
        {"score": int, "keywords": str, "reasoning": str, "eligibility": str}
        eligibility is one of: 'eligible' | 'non_us_only'.
        Older models that omit ELIGIBILITY default to 'eligible' (preserves
        prior behavior; new prompt requires the line so absence is rare).

    Raises:
        ValueError: the reply has no SCORE line with a number.
    """
    score = None
    keywords = ""
    reasoning = response
    eligibility = "eligible"

    for line in response.split("\n"):
        line = line.strip().replace("**", "")
        if line.startswith("ELIGIBILITY:"):
            value = line.replace("ELIGIBILITY:", "").strip().lower()
            value = re.sub(r"[\[\]\s]+", "_", value).strip("_")
            if "non" in value and "us" in value:
                eligibility = "non_us_only"
            else:
                eligibility = "eligible"
        elif line.startswith("SCORE:"):
            number = re.search(r"\d+", line)
            if number:
                score = max(1, min(10, int(number.group())))
        elif line.startswith("KEYWORDS:"):
            keywords = line.replace("KEYWORDS:", "").strip()
        elif line.startswith("REASONING:"):
            reasoning = line.replace("REASONING:", "").strip()

    if score is None:
        raise ValueError(f"no SCORE line with a number in reply: {response[:200]!r}")
    return {"score": score, "keywords": keywords, "reasoning": reasoning,
            "eligibility": eligibility}


def _build_candidate_summary(profile: dict) -> str:
    """Build a candidate summary string from profile for the scoring prompt."""
    exp = profile["experience"]
    boundary = profile["skills_boundary"]
    parts = [
        f"New grad ({exp['education_level']}, available {profile['availability']['earliest_start_date']}), "
        f"most recently {exp['current_title']}, {exp['years_of_experience_total']} year(s) of experience.",
        f"Languages: {', '.join(boundary['programming_languages'])}.",
        f"Frameworks: {', '.join(boundary['frameworks'])}.",
    ]
    return " ".join(parts)


def score_job(resume_text: str, job: dict, profile: dict | None = None) -> dict:
    """Score a single job against the resume.

    Args:
        resume_text: The candidate's full resume text.
        job: Job dict with keys: title, site, location, full_description.

    Returns:
        {"score": int, "keywords": str, "reasoning": str}
    """
    if profile is None:
        profile = load_profile()

    # Rule-based pre-filter: catch obvious non-US ineligible jobs before LLM call.
    # Tags eligibility=non_us_only so downstream stages skip the job; the score
    # is still recorded so audit views can see the original LLM-style severity.
    ineligible_reason = _check_ineligible(job)
    if ineligible_reason:
        log.info("Pre-filter INELIGIBLE (non_us_only): %s — %s", (job.get("title") or "?")[:60], ineligible_reason)
        return {
            "score": 2,
            "keywords": "",
            "reasoning": f"Ineligible: {ineligible_reason}.",
            "eligibility": "non_us_only",
        }

    from applypilot.scoring.tailor import display_company

    try:
        candidate_summary = _build_candidate_summary(profile)
        score_prompt = SCORE_PROMPT_TEMPLATE.format(candidate_summary=candidate_summary)

        job_text = (
            f"TITLE: {job['title']}\n"
            f"COMPANY: {display_company(job) or 'unknown (aggregator listing; employer may be named in the description)'}\n"
            f"LOCATION: {job.get('location', 'N/A')}\n\n"
            f"DESCRIPTION:\n{(job.get('full_description') or '')[:6000]}"
        )

        messages = [
            {"role": "system", "content": score_prompt},
            {"role": "user", "content": f"RESUME:\n{resume_text}\n\n---\n\nJOB POSTING:\n{job_text}"},
        ]

        client = get_client()
        response = client.chat(messages, max_tokens=8192, temperature=0.2)
        return _parse_score_response(response)
    except Exception as e:
        log.error("LLM error scoring job '%s': %s", (job or {}).get("title") or "?", e)
        return {"score": None, "keywords": "", "reasoning": "", "eligibility": None,
                "error": f"LLM error: {e}"}


MAX_SCORE_RETRIES = 5
# States a score decides. A rescore also visits jobs past these (tailored, applied, archived);
# later stages own their state, so a refused transition there is expected and left alone.
SCORE_DRIVEN_STATES = frozenset({"discovered", "enriched", "enrich_failed", "score_failed", "scored", "low_score"})
# A scraper API can store the description at discovery, so a scorable job may never have
# passed through the enrich stage. Scoring records that missing step first.
UNENRICHED_STATES = frozenset({"discovered", "enrich_failed"})


def _score_backoff_minutes(retry_count: int) -> int:
    """Exponential backoff for scoring retries: 5, 20, 80 min, ~5h."""
    return min(5 * (4 ** retry_count), 24 * 60)


def _flush_score_batch(conn, batch: list[dict], now: str) -> None:
    """Write a batch of scoring results to the DB.

    On success (score is not None): writes fit_score, clears score_error.
    On failure (score is None): leaves fit_score NULL, writes score_error + backoff.
    The failure that reaches MAX_SCORE_RETRIES moves the job to score_failed.
    """
    from applypilot.database import current_state, transition_state
    from applypilot.config import DEFAULTS as _cfg_DEFAULTS
    _min_score = _cfg_DEFAULTS["min_score"]

    for r in batch:
        if r["score"] is not None:
            eligibility = r.get("eligibility") or "eligible"
            stored_eligibility, tailored_path, applied_at = conn.execute(
                "SELECT eligibility, tailored_resume_path, applied_at FROM jobs WHERE url = ?",
                (r["url"],)
            ).fetchone()
            conn.execute(
                "UPDATE jobs SET fit_score = ?, score_reasoning = ?, scored_at = ?, "
                "eligibility = ?, "
                "score_error = NULL, score_attempts = 0, score_next_retry_at = NULL "
                "WHERE url = ?",
                (r["score"], f"{r['keywords']}\n{r['reasoning']}", now, eligibility,
                 r["url"]),
            )
            # Eligibility-driven state transition. Non-US roles go straight to
            # `archived` (terminal) so tailor/cover/apply never pick them up,
            # bypassing the scored→tailored→ready_to_apply chain entirely.
            if eligibility == "non_us_only":
                transition_state(conn, r["url"], "archived",
                                 reason="non_us_only employer/role",
                                 metadata={"score": r["score"],
                                           "eligibility": eligibility},
                                 force=True)
            else:
                to_state = "scored" if r["score"] >= _min_score else "low_score"
                state = current_state(conn, r["url"])
                # Only the eligibility archive above is undone by a new verdict, and only for a job
                # that never got past scoring; other archives stay terminal.
                if (state == "archived" and stored_eligibility == "non_us_only"
                        and tailored_path is None and applied_at is None):
                    transition_state(conn, r["url"], to_state,
                                     reason=f"rescored eligible {r['score']}/10",
                                     metadata={"score": r["score"],
                                               "eligibility": eligibility},
                                     force=True)
                    continue
                if state in UNENRICHED_STATES:
                    transition_state(conn, r["url"], "enriched",
                                     reason="description already stored when scored")
                moved = transition_state(conn, r["url"], to_state,
                                         reason=f"scored {r['score']}/10",
                                         metadata={"score": r["score"],
                                                   "eligibility": eligibility})
                from_state = current_state(conn, r["url"])
                if not moved and from_state in SCORE_DRIVEN_STATES:
                    raise ValueError(
                        f"illegal scoring transition {from_state} -> {to_state} for {r['url']}"
                    )
        else:
            # LLM failure — keep fit_score NULL so it stays in pending_score
            row = conn.execute(
                "SELECT COALESCE(score_attempts, 0) FROM jobs WHERE url = ?", (r["url"],)
            ).fetchone()
            retry_count = row[0] if row else 0
            # pending_score stops selecting a job at MAX_SCORE_RETRIES attempts,
            # so the failure that reaches the limit is the last one we will see.
            if retry_count + 1 >= MAX_SCORE_RETRIES:
                # Give up — write score_error but don't schedule another retry
                conn.execute(
                    "UPDATE jobs SET score_error = ?, score_attempts = ?, "
                    "score_next_retry_at = NULL, scored_at = ? WHERE url = ?",
                    (r["error"], retry_count + 1, now, r["url"]),
                )
                transition_state(conn, r["url"], "score_failed",
                                 reason=f"LLM failed after {retry_count+1} attempts",
                                 metadata={"error": r["error"]})
            else:
                delay = _score_backoff_minutes(retry_count)
                next_retry = (
                    datetime.now(timezone.utc) + timedelta(minutes=delay)
                ).isoformat()
                conn.execute(
                    "UPDATE jobs SET score_error = ?, score_attempts = ?, "
                    "score_next_retry_at = ?, scored_at = ? WHERE url = ?",
                    (r["error"], retry_count + 1, next_retry, now, r["url"]),
                )
                log.info("  score retry %d/%d scheduled in %d min for %s",
                         retry_count + 1, MAX_SCORE_RETRIES, delay, r["url"][:60])


def run_scoring(limit: int = 0, rescore: bool = False, workers: int = 1,
                max_age_days: int | None = None) -> dict:
    """Score unscored jobs that have full descriptions.

    Args:
        limit: Maximum number of jobs to score in this run.
        rescore: If True, re-score all jobs (not just unscored ones).
        workers: Parallel LLM threads (default 1 = sequential).

    Returns:
        {"scored": int, "errors": int, "elapsed": float, "distribution": list}
    """
    resume_text = to_plain_text(load_master(MASTER_RESUME_PATH))
    conn = get_connection()

    if rescore:
        query = "SELECT * FROM jobs WHERE full_description IS NOT NULL"
        if limit > 0:
            query += f" LIMIT {limit}"
        jobs = conn.execute(query).fetchall()
    else:
        # Note: get_jobs_by_stage now applies a 14-day discovered_at filter by
        # default (config.DEFAULTS["max_job_age_days"]). Pass max_age_days=0
        # to disable.
        jobs = get_jobs_by_stage(conn=conn, stage="pending_score",
                                 max_age_days=max_age_days, limit=limit)

    if not jobs:
        log.info("No unscored jobs with descriptions found.")
        return {"scored": 0, "errors": 0, "elapsed": 0.0, "distribution": []}

    # Convert sqlite3.Row to dicts if needed
    if jobs and not isinstance(jobs[0], dict):
        columns = jobs[0].keys()
        jobs = [dict(zip(columns, row)) for row in jobs]

    log.info("Scoring %d jobs (workers=%d)...", len(jobs), workers)
    t0 = time.time()
    completed = 0
    errors = 0
    batch_size = 25  # Commit every N jobs so downstream stages see results sooner
    batch: list[dict] = []

    def _score_one(job: dict) -> dict:
        try:
            result = score_job(resume_text, job)
            result["url"] = job["url"]
        except Exception as e:
            log.error("Unexpected error scoring '%s': %s", (job or {}).get("title") or "?", e)
            result = {
                "score": None, "keywords": "", "reasoning": "",
                "error": f"Unexpected: {e}", "url": (job or {}).get("url", ""),
            }
        return result

    def _flush_and_log(batch: list[dict], completed: int) -> list[dict]:
        now = datetime.now(timezone.utc).isoformat()
        try:
            write_with_retry(conn, _flush_score_batch, conn, batch, now)
        except Exception as flush_err:
            log.exception("Batch flush failed (batch of %d): %s", len(batch), flush_err)
        log.info("Committed batch of %d scores to DB (%d/%d total)", len(batch), completed, len(jobs))
        return []

    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_score_one, job): job for job in jobs}
            for future in as_completed(futures):
                job = futures[future]
                result = future.result()
                completed += 1
                if result["score"] is None:
                    errors += 1
                batch.append(result)
                log.info(
                    "[%d/%d] score=%s  %s",
                    completed, len(jobs),
                    result["score"] if result["score"] is not None else "ERR",
                    (job.get("title") or "")[:60],
                )
                if len(batch) >= batch_size:
                    batch = _flush_and_log(batch, completed)
    else:
        for job in jobs:
            result = _score_one(job)
            completed += 1
            if result["score"] is None:
                errors += 1
            batch.append(result)
            log.info(
                "[%d/%d] score=%s  %s",
                completed, len(jobs),
                result["score"] if result["score"] is not None else "ERR",
                (job.get("title") or "")[:60],
            )
            if len(batch) >= batch_size:
                batch = _flush_and_log(batch, completed)

    # Flush remaining
    if batch:
        now = datetime.now(timezone.utc).isoformat()
        try:
            write_with_retry(conn, _flush_score_batch, conn, batch, now)
        except Exception as flush_err:
            log.exception("Final batch flush failed (batch of %d): %s", len(batch), flush_err)

    elapsed = time.time() - t0
    log.info("Done: %d scored in %.1fs (%.1f jobs/sec)", completed, elapsed, completed / elapsed if elapsed > 0 else 0)

    # Score distribution
    try:
        dist = conn.execute("""
            SELECT fit_score, COUNT(*) FROM jobs
            WHERE fit_score IS NOT NULL
            GROUP BY fit_score ORDER BY fit_score DESC
        """).fetchall()
        distribution = [(row[0], row[1]) for row in dist]
    except Exception as dist_err:
        log.exception("Distribution query failed: %s", dist_err)
        distribution = []

    return {
        "scored": completed,
        "errors": errors,
        "elapsed": elapsed,
        "distribution": distribution,
    }
