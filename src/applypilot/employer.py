"""The employer behind a job, as a person reads it, and the file names documents for it carry."""

import re
import unicodedata

# Strategies whose `site` column holds the employer itself (not an aggregator).
DIRECT_EMPLOYER_STRATEGIES = frozenset({
    "greenhouse_api", "workday_api", "lever_api", "ashby_api",
    "amazon_jobs", "microsoft_careers", "apple_jobs", "google_careers",
    "meta_careers", "twilio_greenhouse",
})

# The Hacker News scraper stores `HN: <company>` as the site, with this placeholder when the comment named none.
HN_SITE_PREFIX = "HN: "
HN_UNKNOWN_EMPLOYER = "Unknown Company"

# Scrapers that store the employer as the site although they are not in DIRECT_EMPLOYER_STRATEGIES,
# which also decides the per-company caps.
SITE_EMPLOYER_STRATEGIES = DIRECT_EMPLOYER_STRATEGIES | {"hackernews", "builtin_html", "costco_careers"}

# Job boards that appear as a listing's source; none of them is ever shown as the employer. BuiltIn stores
# the employer as the site, or "BuiltIn" when the card named none.
JOB_BOARDS = frozenset({
    "linkedin", "indeed", "glassdoor", "ziprecruiter", "builtin", "simplyhired", "weworkremotely",
    "startupjobs", "workingnomads", "powertofly", "talentcom", "wellfound", "dice", "jobgether", "nodesk",
    "4dayweek", "hackernewsjobs", "techstarsjobs", "jobspresso", "topstartups",
})

_ATS_TENANT_PATTERNS = (
    re.compile(r"(?:job-)?boards(?:\.eu)?\.greenhouse\.io/([a-z0-9-]+)/"),
    re.compile(r"jobs\.lever\.co/([a-z0-9-]+)/"),
    re.compile(r"jobs\.ashbyhq\.com/([a-z0-9-]+)/"),
    re.compile(r"https?://([a-z0-9-]+)\.wd[0-9]+\.myworkdayjobs\.com/"),
)

RESUME_LABEL = "Resume"
# Longest employer part of a document file name, cut at a word: a JobSpy company can be a sentence.
MAX_EMPLOYER_FILE_CHARS = 60
COVER_LETTER_LABEL = "Cover_Letter"


def ats_tenant(application_url: str | None) -> str | None:
    """Lowercase tenant slug of a Greenhouse, Lever, Ashby or Workday application URL."""
    url = (application_url or "").lower()
    for pattern in _ATS_TENANT_PATTERNS:
        match = pattern.search(url)
        if match:
            return match.group(1)
    return None


def is_job_board(name: str) -> bool:
    return re.sub(r"[^a-z0-9]", "", name.casefold()) in JOB_BOARDS


def _site_employer(job: dict) -> str:
    if (job.get("strategy") or "").lower() not in SITE_EMPLOYER_STRATEGIES:
        return ""
    site = (job.get("site") or "").strip()
    site = site.removeprefix(HN_SITE_PREFIX).strip()
    if site == HN_UNKNOWN_EMPLOYER or is_job_board(site):
        return ""
    return site


def document_employer(job: dict) -> str:
    """The employer a document file name carries: a name a source wrote (company or employer site), else ''.

    An ATS tenant made readable is a slug ("Bah" for Booz Allen Hamilton), so it never reaches a recruiter.
    """
    company = (job.get("company") or "").strip()
    return company or _site_employer(job)


def employer_name(job: dict) -> str:
    """The employer to show a person: stored company, employer site, readable ATS tenant, else ''."""
    written = document_employer(job)
    if written:
        return written
    tenant = ats_tenant(job.get("application_url"))
    if tenant:
        return " ".join(word.capitalize() for word in tenant.split("-") if word)
    return ""


def _file_name_part(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    underscored = re.sub(r"\s+", "_", folded.strip())
    return re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9_]", "", underscored)).strip("_")


def document_stem(first: str, last: str, company: str, cover_letter: bool) -> str:
    """`First_Last-Company` (resume) or `First_Last-Company-Cover_Letter`; `First_Last_Resume` and
    `First_Last_Cover_Letter` with no usable employer name."""
    person = "_".join(part for part in map(_file_name_part, (first, last)) if part)
    if not person:
        raise ValueError("profile has no name to put in a document file name")
    employer = _file_name_part(company)
    if len(employer) > MAX_EMPLOYER_FILE_CHARS:
        cut = employer[:MAX_EMPLOYER_FILE_CHARS + 1].rsplit("_", 1)[0]
        employer = cut if cut and len(cut) <= MAX_EMPLOYER_FILE_CHARS else employer[:MAX_EMPLOYER_FILE_CHARS]
    if not employer:
        return f"{person}_{COVER_LETTER_LABEL if cover_letter else RESUME_LABEL}"
    return f"{person}-{employer}-{COVER_LETTER_LABEL}" if cover_letter else f"{person}-{employer}"
