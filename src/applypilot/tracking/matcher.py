"""Match incoming emails to applied jobs using multi-signal scoring.

Signals and weights:
  - Sender domain matches company/application_url domain: 40
  - Company name appears in subject or body: 25
  - Job title keyword overlap in subject: 20
  - ATS sender pattern (noreply, greenhouse, lever...): 10
  - Temporal proximity (within 30 days of applied_at): 5
  - Company extracted from subject matches job company: 35

Threshold: 40 points minimum, and at least one company signal (domain,
company name, URL company, subject company) must fire. Title words plus an
ATS sender alone are shared by every "Software Engineer" email.

The score only finds the employer. Which application at that employer an email
belongs to is decided by the role title the email names, then by an application
sent minutes before a receipt; an email that could belong to several
applications is left unmatched rather than guessed (decision #93).
"""

import html
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlparse

log = logging.getLogger(__name__)

# Known ATS notification sender patterns
ATS_SENDER_PATTERNS = {
    "greenhouse.io", "lever.co", "icims.com", "myworkdayjobs.com",
    "jobvite.com", "smartrecruiters.com", "workable.com",
    "ashbyhq.com", "breezy.hr", "recruitee.com", "jazz.co",
}

ATS_SENDER_PREFIXES = {"noreply", "no-reply", "notifications", "careers", "jobs", "talent", "recruiting"}

MATCH_THRESHOLD = 40
COMPANY_SIGNALS = (
    "domain_match", "company_in_domain", "company_in_subject",
    "company_in_body", "url_company_in_subject", "subject_company",
)

# Regex patterns to extract company name from email subjects.
# Each pattern has one capture group for the company name.
_COMPANY_SUBJECT_PATTERNS = [
    # "Thank you for applying to Honor" / "applied at McGraw Hill"
    r"(?:applying|applied)\s+(?:to|at)\s+(.+?)(?:\s*[!.,]|\s+\b(?:has|have|had|was|is|are|will|would)\b|$)",
    # "position at TDS Telecom" / "role at Grafana" / "opportunity at Nova"
    r"(?:position|role|job|opportunity)\s+at\s+(.+?)(?:\s*[!.,]|\s+\b(?:has|have|had|was|is|are|will|would)\b|$)",
    # "application to Harness" / "application at Grafana Labs" / "interest in Nova"
    r"(?:application|interest)\s+(?:to|at|in|for)\s+(.+?)(?:\s*[!.,]|\s+\b(?:has|have|had|was|is|are|will|would)\b|$)",
    # "for your application to Openly" / "for your interest in ..."
    r"for\s+your\s+(?:application|interest)\s+(?:to|at|in)\s+(.+?)(?:\s*[!.,]|\s+\b(?:has|have|had|was|is|are|will|would)\b|$)",
    # "Security code for your application to Openly"
    r"security\s+code\s+for\s+your\s+application\s+to\s+(.+?)(?:\s*[!.,]|\s+\b(?:has|have|had|was|is|are)\b|$)",
    # "Important information about your application to Coinbase"
    r"information\s+about\s+your\s+application\s+to\s+(.+?)(?:\s*[!.,]|\s+\b(?:has|have|had|was|is|are)\b|$)",
    # "Thank you from Peach Finance"
    r"thank\s+you\s+from\s+(.+?)(?:\s*[!.,]|$)",
    # "Steer: Thank You for Your Application" / "ESO | We received your application"
    r"^(.+?)\s*[:|]\s+(?:thank\s+you|we\s+received|application|your\s+application)",
    # "SpaceX - In response to your application for ..."
    r"^(.+?)\s+[-\u2013]\s+(?:in\s+response\s+to|thank\s+you|we\s+received|your\s+application)",
]

# Words too generic to be a company name
_GENERIC_WORDS = {
    "us", "the", "you", "your", "we", "our", "it", "a", "an",
    "this", "that", "they", "their", "its",
}

# Words that indicate a job title was captured instead of a company name
_JOB_TITLE_WORDS = {
    "engineer", "developer", "manager", "director", "analyst", "scientist",
    "architect", "designer", "consultant", "specialist", "coordinator",
    "senior", "junior", "staff", "principal", "associate", "lead", "head",
    "vp", "vice", "president", "officer", "cto", "ceo", "cfo", "coo",
}

# Legal suffixes to strip when normalizing
_LEGAL_SUFFIXES = re.compile(
    r"\s*,?\s+(?:inc|llc|ltd|corp|co|plc|gmbh|ag|sa|bv|nv|pty|pte|srl|sas|sro)\.?\s*$",
    re.IGNORECASE,
)


def extract_company_from_subject(subject: str) -> str | None:
    """Extract a company name from a job-related email subject line.

    Tries a series of patterns like "applying to {Company}" and returns
    the first non-trivial match. Returns None if nothing found.
    """
    s = subject.strip()
    for pattern in _COMPANY_SUBJECT_PATTERNS:
        m = re.search(pattern, s, re.IGNORECASE)
        if not m:
            continue
        candidate = m.group(1).strip().strip("!.,")
        if not candidate or len(candidate) < 2:
            continue
        if candidate.lower() in _GENERIC_WORDS:
            continue
        # Skip if it looks like a sentence (>5 words) — probably not a company name
        if len(candidate.split()) > 5:
            continue
        # Skip if it looks like a job title rather than a company name
        candidate_words = set(candidate.lower().split())
        if candidate_words & _JOB_TITLE_WORDS:
            continue
        return candidate
    return None


def _extract_company_from_snippet(snippet: str) -> str | None:
    """Extract company name from an email snippet (first ~100 chars of body).

    Covers patterns like "Thank you for applying to the SWE role at Oracle."
    """
    if not snippet:
        return None
    patterns = [
        r"at\s+([A-Z][A-Za-z0-9 &'.,-]{1,40}?)(?:\s*[.,!]|\s+we\b|\s+for\b|\s+is\b|$)",
        r"from\s+([A-Z][A-Za-z0-9 &'.,-]{1,40}?)(?:\s*[.,!]|\s+team\b|\s+recruiting\b|$)",
    ]
    for pattern in patterns:
        m = re.search(pattern, snippet)
        if m:
            candidate = m.group(1).strip().strip(".,!")
            if candidate and len(candidate) >= 2 and candidate.lower() not in _GENERIC_WORDS:
                return candidate
    return None


def normalize_company(name: str) -> str:
    """Normalize a company name for comparison: lowercase, strip legal suffixes and punctuation."""
    if not name:
        return ""
    n = _LEGAL_SUFFIXES.sub("", name)
    n = re.sub(r"[^\w\s]", "", n)  # strip punctuation
    return n.lower().strip()


def _slug(name: str) -> str:
    """Slug-normalize: remove all non-alphanumeric chars for URL-slug vs human-name matching.

    Handles cases like 'grafanalabs' (URL slug) == 'Grafana Labs' (email subject).
    """
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _extract_domain(address: str) -> str:
    """Extract domain from email address or URL."""
    if "@" in address:
        return address.split("@")[-1].strip().lower()
    try:
        parsed = urlparse(address)
        host = parsed.hostname or ""
        return host.lower()
    except Exception:
        return address.lower()


def _domain_root(domain: str) -> str:
    """Get the root domain (last two parts): mail.kentik.com -> kentik.com."""
    parts = domain.split(".")
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return domain


def _extract_company_from_url(url: str | None) -> str | None:
    """Extract company name from an application URL (simplified)."""
    if not url:
        return None
    from applypilot.database import extract_company
    return extract_company(url)


def _title_keywords(title: str | None) -> set[str]:
    """Extract significant keywords from a job title."""
    if not title:
        return set()
    stops = {"the", "a", "an", "and", "or", "at", "in", "for", "of", "to", "with", "is", "are", "we"}
    words = re.findall(r'[a-z]+', title.lower())
    return {w for w in words if len(w) > 2 and w not in stops}


def _score_jobs(email: dict, applied_jobs: list[dict]) -> list[dict]:
    """Every applied job the email's signals point at: {job, score, signals}, best first."""
    from applypilot.scoring.tailor import resolve_company_key

    sender = email.get("sender", "")
    sender_domain = _extract_domain(sender)
    sender_root = _domain_root(sender_domain)
    sender_local = sender.split("@")[0].lower() if "@" in sender else ""
    subject = (email.get("subject") or "").lower()
    body = (email.get("body") or "").lower()
    email_date_str = email.get("date", "")

    email_dt = None
    if email_date_str:
        try:
            email_dt = datetime.fromisoformat(email_date_str.replace("Z", "+00:00"))
        except (ValueError, TypeError):
            pass

    # Signal 6 pre-computation: extract company from subject once, before the job loop
    subject_company_raw = extract_company_from_subject(email.get("subject") or "")
    subject_company_norm = normalize_company(subject_company_raw) if subject_company_raw else ""

    candidates = []

    for job in applied_jobs:
        score = 0
        signals = []

        job_url = job["url"]
        app_url = job.get("application_url") or ""
        # jobs.company is NULL on most aggregator rows; the ATS tenant in
        # application_url (or a direct-employer site) still names the employer.
        company = resolve_company_key(job) or ""
        title = job.get("title") or ""

        # Bonus for real pipeline jobs (not manual:// stubs) — breaks ties in favour of
        # the job the pipeline actually applied to over a stub created from an email.
        is_pipeline_job = not job_url.startswith("manual://")
        score = 20 if is_pipeline_job else 0

        # --- Signal 1: Sender domain matches company domain (40 pts) ---
        app_domain = _extract_domain(app_url) if app_url else ""
        app_root = _domain_root(app_domain) if app_domain else ""

        if sender_root and app_root and sender_root == app_root:
            score += 40
            # Every employer on an ATS shares its host (jobs.lever.co / hire.lever.co),
            # so a match there says nothing about the company.
            kind = "ats_domain_match" if sender_root in ATS_SENDER_PATTERNS else "domain_match"
            signals.append(f"{kind}:{sender_root}")
        elif company and sender_root and len(company) > 3:
            # Require >3 chars to avoid short strings like "us" matching inside "greenhouse"
            if company in sender_root or sender_root.split(".")[0] == company:
                score += 40
                signals.append(f"company_in_domain:{company}")

        # --- Signal 2: Company name in subject/body (25 pts) ---
        if company and len(company) > 2:
            if company in subject:
                score += 25
                signals.append(f"company_in_subject:{company}")
            elif company in body[:2000]:
                score += 15
                signals.append(f"company_in_body:{company}")

        url_company = _extract_company_from_url(app_url)
        # Skip if Signal 2 already fired from direct company name match (avoid double-count).
        # But DO check when company slug != human name: "grafanalabs" vs "Grafana Labs".
        _sig2_fired = company and len(company) > 2 and company in subject
        if url_company and len(url_company) > 2 and not _sig2_fired:
            # Also try slug comparison: "grafanalabs" matches "Grafana Labs" in subject
            if url_company in subject or _slug(url_company) in _slug(subject):
                score += 25
                signals.append(f"url_company_in_subject:{url_company}")

        # --- Signal 3: Job title keyword overlap (20 pts) ---
        title_kw = _title_keywords(title)
        if title_kw:
            subject_words = set(re.findall(r'[a-z]+', subject))
            overlap = title_kw & subject_words
            if len(overlap) >= 2:
                score += 20
                signals.append(f"title_overlap:{','.join(overlap)}")
            elif len(overlap) == 1:
                score += 10
                signals.append(f"title_partial:{','.join(overlap)}")

        # --- Signal 4: ATS sender pattern (10 pts) ---
        is_ats = (
            any(ats in sender_domain for ats in ATS_SENDER_PATTERNS)
            or sender_local in ATS_SENDER_PREFIXES
        )
        if is_ats:
            score += 10
            signals.append("ats_sender")

        # --- Signal 5: Temporal proximity (5 pts) ---
        if email_dt and job.get("applied_at"):
            try:
                applied_dt = datetime.fromisoformat(
                    job["applied_at"].replace("Z", "+00:00")
                )
                delta_days = abs((email_dt - applied_dt).days)
                if delta_days <= 30:
                    score += 5
                    signals.append(f"temporal:{delta_days}d")
            except (ValueError, TypeError):
                pass

        # --- Signal 6: Company extracted from subject matches job company (35 pts) ---
        # Fixes ATS relay emails (Greenhouse, Lever) where sender domain ≠ company domain.
        # "Thank you for applying to Honor" → subject_company="honor" matches job.company="honor".
        # Also uses slug comparison: "grafanalabs" (URL slug) == "Grafana Labs" (subject).
        if subject_company_norm and company and len(subject_company_norm) > 2:
            job_company_norm = normalize_company(company)
            subj_slug = _slug(subject_company_norm)
            job_slug = _slug(job_company_norm) if job_company_norm else ""
            if job_company_norm and (
                subject_company_norm == job_company_norm
                or subject_company_norm in job_company_norm
                or job_company_norm in subject_company_norm
                or (subj_slug and job_slug and (subj_slug == job_slug
                    or subj_slug in job_slug or job_slug in subj_slug))
            ):
                score += 35
                signals.append(f"subject_company:{subject_company_raw}")

        has_company_signal = any(sig.split(":", 1)[0] in COMPANY_SIGNALS for sig in signals)
        if has_company_signal and score >= MATCH_THRESHOLD:
            candidates.append({"job": job, "score": score, "signals": signals})

    return sorted(candidates, key=lambda c: -c["score"])


# A receipt names the application sent just before it; applied_at is written once the agent
# finishes, so a receipt can land a few minutes before it.
RECEIPT_WINDOW = timedelta(minutes=30)
APPLIED_AT_LAG = timedelta(minutes=10)
# Containment between slugs ("grafana" in "grafanalabs") only counts at this length; shorter
# names hide inside unrelated ones.
MIN_CONTAINED_SLUG = 5
BODY_SCAN_CHARS = 4000

# A title fragment that names a role has one of these words; "employment" or "the team" does not.
ROLE_WORDS = {
    "engineer", "engineering", "developer", "scientist", "analyst", "intern", "internship", "manager",
    "designer", "architect", "researcher", "specialist", "technician", "programmer", "administrator",
    "consultant", "associate", "fellow", "coordinator", "swe", "sre", "devops",
}
_ROLE_STOP_WORDS = {"the", "a", "an", "and", "of", "for", "to", "in", "at", "with", "position", "role"}
# Requisition numbers ("AI Engineer - 74499", "R0012345"): a year such as 2027 stays.
_REQUISITION_TOKEN = re.compile(r"[a-z]{0,3}\d{5,}")
# A role ends before "position", a trailing "at Pinterest" / "with Ford", a clause, or the end of the line.
_ROLE_END = (r"(?=\s+(?:position|role|opening|job)\b|\s+(?:at|with)\s|,\s+(?:as|which|and|but|we|because)\b"
             r"|\s*$|[.!?\n])")
_ROLE_PATTERNS = [
    re.compile(p, re.IGNORECASE) for p in (
        # "In response to your application for Data Engineer, Hardware Reliability (Starlink)"
        r"\bapplication\s+for\s+(?:the\s+|our\s+|an?\s+)?(?P<role>[^\n.!?]{3,120}?)" + _ROLE_END,
        # "apply for the GNC Software Engineer (Starship) position", "applying to the AI Engineer role with Ford"
        r"\bappl(?:y|ying|ied)\s+(?:for|to)\s+(?:the|our|an?)\s+(?P<role>[^\n.!?]{3,120}?)"
        r"\s+(?:position|role|opening|job)\b",
        r"\binterest\s+in\s+(?:the|our)\s+(?P<role>[^\n.!?]{3,120}?)\s+(?:position|role|opening)\b",
    )
]

# Words a sender display name adds around the employer: "Ford Careers", "Acme Recruiting Team".
_SENDER_NAME_NOISE = {
    "careers", "career", "recruiting", "recruitment", "recruiter", "talent", "acquisition", "team", "jobs",
    "hr", "hiring", "people", "noreply", "no", "reply", "notifications", "the", "via", "university",
}
# Hosts that send mail for many employers, so their name says nothing about the employer.
_SHARED_SENDER_ROOTS = ATS_SENDER_PATTERNS | {
    "greenhouse-mail.io", "myworkday.com", "workday.com", "successfactors.com", "taleo.net", "oraclecloud.com",
    "eightfold.ai", "avature.net", "vssend.com", "bamboohr.com", "paylocity.com", "ultipro.com", "adp.com",
    "workablemail.com", "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "yahoo.com", "icloud.com",
    "indeed.com", "indeedemail.com", "linkedin.com", "ziprecruiter.com", "glassdoor.com", "builtin.com",
}
_BODY_EMPLOYER = re.compile(
    r"\b(?:role|position|job|opportunity|career|future|team)\s+(?:with|at)\s+"
    r"(?P<name>[A-Z][\w&'-]*(?:\s+[A-Z][\w&'-]*){0,3})"
)
_HTML_DROP = re.compile(r"<(style|script)\b.*?</\1>|<!--.*?-->", re.IGNORECASE | re.DOTALL)
_HTML_TAG = re.compile(r"<[^>]+>")


def plain_text(body: str) -> str:
    """An email body as plain text: HTML tags, styles and comments removed, whitespace collapsed."""
    text = _HTML_TAG.sub(" ", _HTML_DROP.sub(" ", body or ""))
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _role_tokens(title: str) -> frozenset[str]:
    words = re.findall(r"[a-z0-9+#]+", title.lower())
    return frozenset(w for w in words if w not in _ROLE_STOP_WORDS and not _REQUISITION_TOKEN.fullmatch(w))


def role_key(title: str) -> str:
    """A role title reduced to its words, so two spellings of one role compare equal."""
    return " ".join(sorted(_role_tokens(title)))


def same_role(a: str, b: str) -> bool:
    """Two titles name the same role: the same words, ignoring order, punctuation and requisition numbers."""
    tokens = _role_tokens(a)
    return bool(tokens) and tokens == _role_tokens(b)


def extract_role_title(email: dict) -> str | None:
    """The role an email is about, from its subject, else the start of its body; None when it names none."""
    for text in (email.get("subject") or "", plain_text(email.get("body") or "")[:BODY_SCAN_CHARS]):
        for pattern in _ROLE_PATTERNS:
            for m in pattern.finditer(text):
                role = re.sub(r"\s+", " ", m.group("role")).strip(" ,:-")
                if _role_tokens(role) & ROLE_WORDS:
                    return role
    return None


@dataclass(frozen=True)
class EmailEmployer:
    """Who sent an email: `name` as written (for a person to read), `keys` as slugs (for comparing).

    `confirmed` is set when two sources agree on the name (the subject and the
    sending domain, say), the bar for writing it into a job's company column.
    """
    name: str | None
    names: tuple[str, ...]
    keys: frozenset[str]
    confirmed: bool


# Leading labels of a relay host that name no employer (us.greenhouse-mail.io, talent.icims.com).
_GENERIC_HOST_LABELS = {
    "us", "eu", "mail", "email", "talent", "msg", "workflow", "candidates", "hire", "jobs", "careers", "career",
    "noreply", "no-reply", "notifications", "system", "app", "www", "recruiting", "apply",
}


def _sender_display_employer(sender_name: str) -> str | None:
    # "Applied Systems, Inc. @ icims", "Acme via Greenhouse": the relay's name follows.
    sender_name = re.split(r"\s+(?:@|via)\s+", sender_name, maxsplit=1)[0]
    words = sender_name.split()
    kept = [w for w in words if w.lower().strip(",.") not in _SENDER_NAME_NOISE]
    return " ".join(kept) if kept else None


def _host_key(host: str) -> str:
    """The employer a sending host names: its domain (ford.com), or a relay's tenant label
    (lockheedmartin.vssend.com); '' for a relay with no tenant label."""
    root = _domain_root(host)
    if root not in _SHARED_SENDER_ROOTS:
        return root.split(".")[0]
    label = host.split(".")[0]
    return "" if host == root or label in _GENERIC_HOST_LABELS else _slug(label)


def email_employer(email: dict) -> EmailEmployer:
    """The employer an email comes from, read from its subject, sender and body."""
    sender = email.get("sender") or ""
    host = _extract_domain(sender) if "@" in sender else ""
    domain_key = _host_key(host) if host else ""

    named = [extract_company_from_subject(email.get("subject") or "")]
    sender_name = (email.get("sender_name") or "").strip().strip('"')
    if re.fullmatch(r"[\w-]+(?:\.[\w-]+)+", sender_name):
        # A display name that is a host ("jobs.cshs.org") names the employer the way a domain does.
        host_name_key = _host_key(sender_name.lower())
        domain_key = domain_key or host_name_key
    else:
        display = _sender_display_employer(sender_name)
        # A bare display name from an employer's own domain is a person ("Paul Weaver") unless it is
        # that domain; from a shared ATS relay it is the employer the relay sends for.
        if display and (display != sender_name or _slug(display) == domain_key or not domain_key):
            named.append(display)
    body = _BODY_EMPLOYER.search(plain_text(email.get("body") or "")[:BODY_SCAN_CHARS])
    if body:
        named.append(body.group("name"))
    names = tuple(dict.fromkeys(n for n in named if n and len(_slug(n)) >= 2 and not _is_job_board(n)))

    # A name counts once the sending domain or another source agrees with it, so a
    # recruiter's own name or a stray capitalized phrase does not become the employer.
    keys = {domain_key} if domain_key else set()
    agreed = [n for n in names
              if _slugs_agree(_slug(n), domain_key or "-") or sum(_slug(n) == _slug(m) for m in names) > 1]
    trusted = agreed or names[:1]
    keys |= {_slug(n) for n in trusted}
    return EmailEmployer(name=trusted[0] if trusted else None, names=tuple(trusted), keys=frozenset(keys),
                         confirmed=bool(agreed))


def _is_job_board(name: str) -> bool:
    from applypilot.employer import is_job_board
    return is_job_board(name)


def _slugs_agree(a: str, b: str) -> bool:
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    return len(short) >= MIN_CONTAINED_SLUG and short in long_


def job_employer_keys(job: dict) -> frozenset[str]:
    """Slugs naming the job's employer: company column or ATS tenant, employer site, employer apply host."""
    from applypilot.employer import employer_name
    from applypilot.scoring.tailor import resolve_company_key

    url_company = _extract_company_from_url(job.get("application_url"))
    names = (resolve_company_key(job), employer_name(job),
             None if url_company and _is_job_board(url_company) else url_company)
    return frozenset(s for s in (_slug(n or "") for n in names) if len(s) >= 2)


def _at_employer(job: dict, employer: EmailEmployer) -> bool:
    return any(_slugs_agree(k, e) for k in job_employer_keys(job) for e in employer.keys)


def _description_names(job: dict, employer: EmailEmployer) -> bool:
    """The job's description names the email's employer ("Serko Ltd" or "Serko")."""
    description = job.get("full_description") or ""
    names = {variant for n in employer.names for variant in (n, normalize_company(n)) if len(variant) >= 3}
    return any(re.search(rf"\b{re.escape(n)}\b", description, re.IGNORECASE) for n in names)


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _sent_before(job: dict, sent: datetime | None, lag: timedelta) -> bool:
    applied = _parse_time(job.get("applied_at"))
    return sent is None or applied is None or applied <= sent + lag


def _latest_sent_just_before(jobs: list[dict], sent: datetime | None) -> dict | None:
    if sent is None:
        return None
    recent = [j for j in jobs if _parse_time(j.get("applied_at"))
              and timedelta(0) <= sent - _parse_time(j["applied_at"]) <= RECEIPT_WINDOW]
    return max(recent, key=lambda j: _parse_time(j["applied_at"])) if recent else None


def _pick_application(email: dict, known: list[dict], unnamed: list[dict]) -> tuple[dict | None, str]:
    """The one application an email belongs to, or (None, why) when it is not certain which.

    `known` are the applications at the email's employer; `unnamed` have no
    employer of their own and a description naming it, so they need the role or
    the timing to agree. (None, "") means none of them fits.
    """
    sent = _parse_time(email.get("date"))
    known = [j for j in known if _sent_before(j, sent, APPLIED_AT_LAG)]
    unnamed = [j for j in unnamed if _sent_before(j, sent, APPLIED_AT_LAG)]
    role = extract_role_title(email)
    if role:
        fits = [j for j in known + unnamed if same_role(role, j.get("title") or "")]
        if len(fits) == 1:
            return fits[0], f"role:{role}"
        if not fits:
            return None, ""
        just_before = _latest_sent_just_before(fits, sent)
        if just_before:
            return just_before, "sent_just_before"
        return None, f"{len(fits)} applications for {role}"
    # A receipt names no role but follows its application within minutes.
    just_before = _latest_sent_just_before(known, sent) or _latest_sent_just_before(unnamed, sent)
    if just_before:
        return just_before, "sent_just_before"
    if len(known) == 1:
        return known[0], "only_application"
    if known:
        return None, f"{len(known)} applications could be this email's"
    return None, ""


def match_email_to_job(email: dict, applied_jobs: list[dict]) -> dict | None:
    """Match an email to the one application it is about.

    Returns None when no application at the email's employer fits (a stub job is
    made for it), {job_url: None, ...} when several could and the email does not
    say which, else {job_url, score, signals, company}; `company` is the employer
    as the email writes it, set when the job's company column is empty, it shows
    no other employer name, and two sources in the email agree on that name.
    """
    employer = email_employer(email)
    scored = {c["job"]["url"]: c for c in _score_jobs(email, applied_jobs)}

    known = [j for j in applied_jobs if employer.keys and _at_employer(j, employer)]
    # Aggregator rows often carry no employer, or one spelled differently ("gs" for Goldman
    # Sachs); their description still names it.
    unnamed = [j for j in applied_jobs if employer.names and j not in known and _description_names(j, employer)]
    if not known and not unnamed and scored:
        best = next(iter(scored.values()))["job"]
        best_keys = job_employer_keys(best)
        known = [best] + [j for j in applied_jobs if j is not best and best_keys
                          and any(_slugs_agree(a, b) for a in best_keys for b in job_employer_keys(j))]

    job, why = _pick_application(email, known, unnamed)
    if job is None:
        if not why:
            return None
        log.info("Email '%s' left unmatched: %s", (email.get("subject") or "")[:50], why)
        return {"job_url": None, "score": 0, "signals": [why], "company": None}

    from applypilot.employer import employer_name

    candidate = scored.get(job["url"], {"score": 0, "signals": []})
    company = None
    # Only a job showing no employer, or the same one in other casing ("Spacex"): a different
    # spelling ("Anduril" for the tenant "andurilindustries") would move it to another cap bucket.
    shown = _slug(employer_name(job))
    if not (job.get("company") or "").strip() and employer.confirmed and shown in ("", _slug(employer.name)):
        company = employer.name
    log.debug("Matched %s (score %d, %s)", job["url"][:60], candidate["score"], why)
    return {"job_url": job["url"], "score": candidate["score"], "signals": [*candidate["signals"], why],
            "company": company}
