"""Content of the apply-agent prompt: employer name, location guidance, dates."""

import json
from datetime import datetime

import pytest
import yaml

_PROFILE = {
    "personal": {
        "full_name": "Test User",
        "preferred_name": "Test",
        "email": "test@example.com",
        "password": "",
        "phone": "555-000-0000",
        "address": "1 Main St",
        "city": "Ann Arbor",
        "province_state": "MI",
        "country": "USA",
        "postal_code": "48104",
    },
    "work_authorization": {
        "legally_authorized": True,
        "needs_sponsorship": False,
        "citizenships": ["United States"],
    },
    "availability": {"earliest_start_date": "Immediately"},
    "compensation": {"salary_expectation": "120000", "salary_currency": "USD"},
    "experience": {"years_of_experience_total": "1", "current_job_title": "Software Engineer"},
    "eeo_voluntary": {},
    "skills_boundary": {},
    "resume_facts": {},
    "site_credentials": {},
    "files": {},
}

_SEARCH = {
    "location": {"accept_patterns": [", mi", "canada", "remote"]},
    "queries": [{"query": "software engineer", "tier": 1}],
}


@pytest.fixture
def render(tmp_path, monkeypatch, tmp_db):
    """Return a callable rendering build_prompt for a job dict against temp config."""
    from applypilot import config
    from applypilot.apply import successful_paths

    tmp_db()
    profile_path = tmp_path / "profile.json"
    profile_path.write_text(json.dumps(_PROFILE), encoding="utf-8")
    search_path = tmp_path / "searches.yaml"
    search_path.write_text(yaml.safe_dump(_SEARCH), encoding="utf-8")
    worker_dir = tmp_path / "apply-workers"
    monkeypatch.setattr(config, "PROFILE_PATH", profile_path)
    monkeypatch.setattr(config, "SEARCH_CONFIG_PATH", search_path)
    monkeypatch.setattr(config, "APPLY_WORKER_DIR", worker_dir)
    monkeypatch.setattr(config, "RESUME_PDF_DIR", tmp_path / "resumes")
    monkeypatch.setattr(successful_paths, "PATHS_DIR", tmp_path / "successful_paths")

    resume_txt = tmp_path / "tailored" / "Test_User_engineer_abc.txt"
    resume_txt.parent.mkdir()
    resume_txt.write_text("Test User\nSoftware Engineer\n", encoding="utf-8")
    pdf = config.tailored_document(resume_txt, "pdf")
    pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.write_bytes(b"%PDF-fake")

    def _render(**job_fields) -> str:
        from applypilot.apply.prompt import build_prompt

        job = {
            "url": "https://www.indeed.com/viewjob?jk=1",
            "title": "Software Engineer",
            "site": "indeed",
            "company": None,
            "application_url": "https://jobs.lever.co/acme/123",
            "fit_score": 9,
            "tailored_resume_path": str(resume_txt),
            "cover_letter_path": None,
            **job_fields,
        }
        return build_prompt(job, tailored_resume="Resume text")

    return _render


def _job_block(prompt: str) -> str:
    return prompt.split("== JOB ==", 1)[1].split("== FILES ==", 1)[0]


def test_job_block_names_ats_tenant_as_company_for_aggregator_listing(render):
    block = _job_block(render())
    assert "Company: acme" in block
    assert "indeed" not in block.lower().replace("indeed.com", "")


def test_job_block_prefers_company_column(render):
    block = _job_block(render(company="Acme Robotics"))
    assert "Company: Acme Robotics" in block


def test_job_block_marks_company_unknown_when_nothing_identifies_it(render):
    block = _job_block(render(application_url="https://careers.example.org/jobs/9"))
    company_line = next(ln for ln in block.splitlines() if ln.startswith("Company:"))
    assert company_line.startswith("Company: unknown")
    assert "indeed" not in company_line.lower()


def test_prompt_has_no_hard_coded_seattle_area_offices(render):
    prompt = render()
    for city in ("Seattle", "Bellevue", "Kirkland", "Redmond", "Everett", "Tacoma"):
        assert city not in prompt


def test_prompt_never_appends_wa_to_the_candidate_location(render):
    prompt = render()
    assert ", WA" not in prompt
    assert "Washington" not in prompt


def test_office_selector_does_not_reject_non_us_offices(render):
    assert "non-US city" not in render()


def test_office_selector_does_not_render_accept_pattern_fragments(render):
    prompt = render()
    assert ", mi, canada" not in prompt
    assert "Selection priority order: , mi" not in prompt


def test_location_autocomplete_offers_candidate_city_state_country(render):
    assert "Ann Arbor, MI, USA" in render()


def test_today_is_only_offered_for_signature_or_application_date_fields(render):
    prompt = render()
    today = datetime.now().strftime("%m/%d/%Y")
    assert not any(ln.startswith("- Date fields:") for ln in prompt.splitlines())
    today_lines = [ln for ln in prompt.splitlines() if today in ln]
    assert len(today_lines) == 1
    assert "signature" in today_lines[0].lower()
