"""Tests for the pre-filter patterns in scorer.py.

Validated 2026-04-23 against 5,938 historical scored jobs. Any pattern
that rejects a job with LLM score >= 8 was either a clear LLM mis-score
(Junior/Intern roles scored high) or a dual-geography edge case.
"""

import pytest

from applypilot.scoring.scorer import _check_ineligible


def _job(title="Software Engineer", location="Remote", description="US-remote position."):
    return {"title": title, "location": location, "full_description": description}


# ── Seniority rejects ───────────────────────────────────────────────

def test_intern_title_rejected():
    assert _check_ineligible(_job(title="Platform Engineering Intern")) is not None


def test_internship_title_rejected():
    assert _check_ineligible(_job(title="Software Engineering Internship")) is not None


def test_coop_title_rejected():
    assert _check_ineligible(_job(title="Software Engineer Co-op")) is not None


@pytest.mark.parametrize("title", [
    "Senior Software Engineer",
    "Sr. Machine Learning Engineer",
    "Staff Software Engineer",
    "Principal Platform Engineer",
    "Lead Data Engineer",
    "Engineering Manager, ML Platform",
    "Associate Director of Engineering",
])
def test_above_new_grad_title_rejected(title):
    assert _check_ineligible(_job(title=title)) is not None


@pytest.mark.parametrize("title", [
    "Junior Software Engineer",
    "Software Engineer I - Entry Level",
    "New Grad Software Engineer",
    "Graduate Software Engineer",
    "Software Engineer Trainee",
    "Member of Technical Staff - Inference Optimization",
    "Associate Software Engineer, Robotics",
])
def test_early_career_title_not_rejected(title):
    assert _check_ineligible(_job(title=title)) is None


# ── Sales-adjacency rejects ─────────────────────────────────────────

def test_sales_engineer_rejected():
    assert _check_ineligible(_job(title="Senior Sales Engineer")) is not None


def test_solutions_engineer_rejected():
    assert _check_ineligible(_job(title="Solutions Engineer")) is not None


def test_solutions_architect_rejected():
    assert _check_ineligible(_job(title="Solutions Architect, AWSI - 2027")) is not None


def test_consulting_title_rejected():
    assert _check_ineligible(
        _job(title="National - Tech Consulting - Finance - EY.AI Finance - AI Forward Deployed Engineer")
    ) is not None


def test_consultant_title_rejected():
    assert _check_ineligible(_job(title="Technology Consultant")) is not None


# ── Level II and up (candidate is a new grad) ───────────────────────

@pytest.mark.parametrize("title", [
    "Software Engineer II, Payments",
    "SDE III",
    "AI Native Software Engineer II, Identity & Trust",
    "Software Engineer 2",
    "Data Scientist 3",
])
def test_level_two_and_up_rejected(title):
    assert _check_ineligible(_job(title=title)) is not None


@pytest.mark.parametrize("title", [
    "Software Engineer I",
    "Software Engineer 1",
    "Software Development Engineer, Early Career - 2027 (US)",
    "Software Engineer I - Ground Software",
])
def test_level_one_not_rejected(title):
    assert _check_ineligible(_job(title=title)) is None


def test_presales_rejected():
    assert _check_ineligible(_job(title="Senior Presales Engineer")) is not None


def test_customer_success_engineer_rejected():
    assert _check_ineligible(_job(title="Senior Customer Success Engineer")) is not None


# ── Additional safe patterns (validated 2026-04-23 round 2) ─────────

def test_recruiter_title_rejected():
    assert _check_ineligible(_job(title="Technical Recruiter")) is not None
    assert _check_ineligible(_job(title="Senior Talent Acquisition Partner")) is not None


def test_account_manager_title_rejected():
    assert _check_ineligible(_job(title="Senior Account Manager")) is not None
    assert _check_ineligible(_job(title="Enterprise Account Executive")) is not None


def test_designer_title_rejected():
    assert _check_ineligible(_job(title="Senior UX Designer")) is not None
    assert _check_ineligible(_job(title="Product Designer")) is not None
    assert _check_ineligible(_job(title="Graphic Designer")) is not None


def test_mobile_only_title_rejected():
    assert _check_ineligible(_job(title="Senior Android Engineer")) is not None
    assert _check_ineligible(_job(title="iOS Engineer")) is not None
    assert _check_ineligible(_job(title="Mobile Engineer")) is not None


def test_legacy_stack_title_rejected():
    assert _check_ineligible(_job(title="Salesforce Developer")) is not None
    assert _check_ineligible(_job(title="Apex Developer")) is not None
    assert _check_ineligible(_job(title="Mainframe Engineer (COBOL)")) is not None
    assert _check_ineligible(_job(title="Senior TIBCO Developer")) is not None


def test_backend_python_not_rejected():
    assert _check_ineligible(_job(title="Backend Engineer, Python")) is None
    assert _check_ineligible(_job(title="Platform Engineer - Go")) is None


# ── Regional sales tags ─────────────────────────────────────────────

def test_latam_in_title_rejected():
    assert _check_ineligible(_job(title="Software Engineer, LATAM")) is not None


def test_mena_in_title_rejected():
    assert _check_ineligible(_job(title="Software Engineer, MENA")) is not None


def test_anz_in_title_rejected():
    assert _check_ineligible(_job(title="DevOps Engineer, ANZ")) is not None


# ── Regions outside the US, Canada and Europe ───────────────────────

@pytest.mark.parametrize("loc", [
    "Brazil Remote Work",
    "Remote — São Paulo, Brazil",
    "Mexico City, Mexico",
    "Buenos Aires, Argentina",
    "Vietnam",
    "Remote - Japan",
    "Thailand",
    "Philippines",
    "Jakarta, Indonesia",
    "Seoul, Korea",
    "Taipei, Taiwan",
    "Bengaluru, India",
    "Cairo, Egypt",
    "Nairobi, Kenya",
    "Johannesburg, South Africa",
    "Tel Aviv, Israel",
    "Istanbul, Turkey",
    "Sydney, Australia",
])
def test_out_of_region_location_rejected(loc):
    assert _check_ineligible(_job(location=loc)) is not None


@pytest.mark.parametrize("loc", [
    "Remote (US)",
    "Toronto, ON, Canada",
    "Vancouver, British Columbia",
    "London, United Kingdom",
    "Dublin, Ireland",
    "Berlin, Germany",
    "Amsterdam, Netherlands",
    "Lisbon, Portugal",
    "Stockholm, Sweden",
    "Zurich, Switzerland",
    "Bucharest, Romania",
    "Remote - EMEA",
    "Europe",
])
def test_us_canada_europe_location_not_rejected(loc):
    assert _check_ineligible(_job(location=loc)) is None


@pytest.mark.parametrize("title", [
    "Software Engineer (m/f/d)",
    "Machine Learning Engineer - Nordics",
    "Software Engineer, EMEA",
])
def test_european_title_markers_not_rejected(title):
    assert _check_ineligible(_job(title=title)) is None


def test_global_office_mention_not_rejected():
    """The description pre-filter needs an explicit restriction, not a casual office mention."""
    desc = "We're a US-based company with offices in San Francisco, Bangalore, and Tokyo. "
    desc += "This role is US-remote. You'll work on distributed systems."
    assert _check_ineligible(_job(description=desc)) is None


# ── Buried-in-description region restrictions ──────────────────────
#
# Restrictions are often buried past the first paragraph, so the description
# scan covers 6000 chars.

def test_india_remote_buried_in_description_rejected():
    desc = (
        "We are looking for an exceptional Software Engineer to join our team. " * 30
        + "This role will be remote and based in India."
    )
    result = _check_ineligible(_job(location="Remote", description=desc))
    assert result is not None
    assert "out-of-region description" in result


def test_based_in_australia_rejected():
    desc = "We are a global team. " * 50 + "Candidates must be based in Australia."
    assert _check_ineligible(_job(description=desc)) is not None


def test_ist_timezone_rejected():
    desc = "Engineering role. " * 50 + "Candidates must work IST timezone hours."
    assert _check_ineligible(_job(description=desc)) is not None


@pytest.mark.parametrize("sentence", [
    "This role will be remote and based in the UK.",
    "This role will be remote and based in Ontario, British Columbia or Alberta, Canada.",
    "You must have the right to work in the United Kingdom.",
    "Candidates must be based in Germany.",
    "Must work CET timezone hours.",
])
def test_canada_and_europe_restrictions_not_rejected(sentence):
    desc = "Engineering role. " * 50 + sentence
    assert _check_ineligible(_job(location="Remote", description=desc)) is None


# ── _parse_score_response: ELIGIBILITY field extraction ─────────────

def test_parser_extracts_eligibility_eligible():
    from applypilot.scoring.scorer import _parse_score_response
    response = """ELIGIBILITY: eligible
SCORE: 9
KEYWORDS: Python, Go, Kubernetes
REASONING: Strong stack match, US remote role."""
    parsed = _parse_score_response(response)
    assert parsed["score"] == 9
    assert parsed["eligibility"] == "eligible"


def test_parser_extracts_eligibility_non_us_only():
    from applypilot.scoring.scorer import _parse_score_response
    response = """ELIGIBILITY: non_us_only
SCORE: 8
KEYWORDS: backend
REASONING: UK-only remote role."""
    parsed = _parse_score_response(response)
    assert parsed["eligibility"] == "non_us_only"


def test_parser_eligibility_with_brackets():
    """The prompt template shows [eligible|non_us_only] — make sure
    ``ELIGIBILITY: [non_us_only]`` (the LLM keeping the brackets) parses."""
    from applypilot.scoring.scorer import _parse_score_response
    response = "ELIGIBILITY: [non_us_only]\nSCORE: 7\nKEYWORDS: foo\nREASONING: bar"
    parsed = _parse_score_response(response)
    assert parsed["eligibility"] == "non_us_only"


def test_parser_missing_eligibility_defaults_to_eligible():
    """Older models that omit the field — default to eligible (no false bans)."""
    from applypilot.scoring.scorer import _parse_score_response
    response = "SCORE: 8\nKEYWORDS: foo\nREASONING: bar"
    parsed = _parse_score_response(response)
    assert parsed["eligibility"] == "eligible"
