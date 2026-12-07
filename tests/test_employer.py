"""The employer name a person sees for a job, and the file names its documents carry."""

import re

import pytest

from applypilot.employer import MAX_EMPLOYER_FILE_CHARS, document_employer, document_stem, employer_name

# The web app's document-name rule (web/lib/snapshot.ts isDocumentName).
DOCUMENT_NAME = re.compile(r"^[A-Za-z0-9][\w.-]*$", re.ASCII)


def _job(**fields) -> dict:
    return {"company": None, "site": "linkedin", "strategy": "jobspy", "application_url": None, **fields}


def test_stored_company_wins_in_its_stored_casing():
    job = _job(company="Eccalon, LLC", application_url="https://jobs.lever.co/eccalon/1")

    assert employer_name(job) == "Eccalon, LLC"


def test_a_direct_employer_scraper_names_the_employer_by_its_site():
    job = _job(site="Anduril Industries", strategy="greenhouse_api",
               application_url="https://job-boards.greenhouse.io/andurilindustries/jobs/1")

    assert employer_name(job) == "Anduril Industries"


def test_a_hacker_news_site_loses_its_source_prefix():
    assert employer_name(_job(site="HN: Proxima Fusion", strategy="hackernews")) == "Proxima Fusion"


def test_a_hacker_news_comment_with_no_company_has_no_employer():
    assert employer_name(_job(site="HN: Unknown Company", strategy="hackernews")) == ""


def test_a_builtin_card_names_its_employer_by_site():
    assert employer_name(_job(site="Jpmorgan Chase", strategy="builtin_html")) == "Jpmorgan Chase"


def test_a_builtin_card_with_no_company_link_is_not_named_builtin():
    assert employer_name(_job(site="BuiltIn", strategy="builtin_html")) == ""


def test_an_aggregator_listing_is_named_by_its_ats_tenant_made_readable():
    job = _job(application_url="https://job-boards.greenhouse.io/anduril-industries/jobs/4290103007")

    assert employer_name(job) == "Anduril Industries"


def test_a_workday_tenant_names_the_employer():
    job = _job(site="indeed", application_url="https://nvidia.wd5.myworkdayjobs.com/en-US/NVIDIAExternal/job/1")

    assert employer_name(job) == "Nvidia"


def test_a_job_board_row_with_no_other_signal_has_no_employer():
    job = _job(application_url="https://www.linkedin.com/jobs/view/123")

    assert employer_name(job) == ""


def test_an_aggregator_site_is_never_the_employer_even_for_a_smart_extract_board():
    assert employer_name(_job(site="WeWorkRemotely", strategy="css_selectors")) == ""


def _names(company: str) -> tuple[str, str]:
    return (f"{document_stem('Alex', 'Dalat', company, cover_letter=False)}.pdf",
            f"{document_stem('Alex', 'Dalat', company, cover_letter=True)}.pdf")


def test_documents_for_a_known_employer_carry_its_name():
    assert _names("Eccalon") == ("Alex_Dalat-Eccalon.pdf", "Alex_Dalat-Eccalon-Cover_Letter.pdf")


def test_documents_with_no_employer_say_what_they_are():
    assert _names("") == ("Alex_Dalat_Resume.pdf", "Alex_Dalat_Cover_Letter.pdf")


@pytest.mark.parametrize(("company", "part"), [
    ("Anduril Industries", "Anduril_Industries"),
    ("Eccalon, LLC", "Eccalon_LLC"),
    ("Société  Générale", "Societe_Generale"),
    ("AT&T", "ATT"),
    ("Uber Freight (acquired Convoy)", "Uber_Freight_acquired_Convoy"),
])
def test_the_company_part_is_ascii_with_underscores(company, part):
    assert _names(company)[0] == f"Alex_Dalat-{part}.pdf"


def test_a_company_with_no_ascii_letters_counts_as_unknown():
    assert _names("株式会社") == ("Alex_Dalat_Resume.pdf", "Alex_Dalat_Cover_Letter.pdf")


@pytest.mark.parametrize("company", ["Eccalon, LLC", "", "../etc", ".hidden", "Société Générale", "a..b"])
def test_every_document_name_passes_the_web_document_rule(company):
    for name in _names(company):
        assert DOCUMENT_NAME.match(name)
        assert ".." not in name


def test_an_accented_candidate_name_is_folded_too():
    assert document_stem("Zoë", "Núñez", "Grist", cover_letter=False) == "Zoe_Nunez-Grist"


def test_a_profile_with_no_name_cannot_name_a_document():
    with pytest.raises(ValueError, match="name"):
        document_stem("", "", "Grist", cover_letter=False)


def test_a_document_names_the_stored_company():
    assert document_employer(_job(company="Eccalon, LLC", application_url="https://jobs.lever.co/eccalon/1")) == \
        "Eccalon, LLC"


def test_a_document_names_a_direct_employer_site():
    assert document_employer(_job(site="Anduril Industries", strategy="greenhouse_api")) == "Anduril Industries"


@pytest.mark.parametrize("application_url", [
    "https://bah.wd1.myworkdayjobs.com/en-US/BAH_Jobs/job/1",
    "https://job-boards.greenhouse.io/mdtkangaroo/jobs/1",
])
def test_a_document_never_names_an_employer_known_only_by_its_ats_tenant(application_url):
    # "Bah" is Booz Allen Hamilton: a slug made readable is fine on screen and wrong on an uploaded file.
    assert document_employer(_job(application_url=application_url)) == ""


def test_a_very_long_company_is_cut_at_a_word_in_the_file_name():
    company = "Confidential established Saudi engineering and industrial services group " * 4

    resume, letter = _names(company)

    employer = resume.removeprefix("Alex_Dalat-").removesuffix(".pdf")
    assert 0 < len(employer) <= MAX_EMPLOYER_FILE_CHARS
    assert company.replace(" ", "_").startswith(employer + "_")
    assert letter == f"Alex_Dalat-{employer}-Cover_Letter.pdf"


def test_a_long_single_word_company_is_cut_to_the_limit():
    assert _names("A" * 300)[0] == f"Alex_Dalat-{'A' * MAX_EMPLOYER_FILE_CHARS}.pdf"
