"""The employer named by an application URL, as the tracking matcher reads it."""

import pytest

from applypilot.database import extract_company


@pytest.mark.parametrize("url,company", [
    ("https://paypal.eightfold.ai/careers/job/274923558924", "paypal"),
    ("https://wd1.myworkdaysite.com/recruiting/paypal/jobs/job/San-Jose/Engineer_R1", "paypal"),
    ("https://wd5.myworkdaysite.com/en-US/recruiting/chewy/External/job/Bellevue/Engineer_R2", "chewy"),
    ("https://www.careers.ford.com/en/job/dearborn/ai-engineer/48560/1037", "ford"),
    ("https://jobs.twilio.com/careers/job/123", "twilio"),
    ("https://www.kentik.com/careers/engineer", "kentik"),
])
def test_employer_is_read_from_the_application_url(url, company):
    assert extract_company(url) == company


@pytest.mark.parametrize("url", [
    "https://app.eightfold.ai/careers/job/446722320189",
    "https://apply.workable.com/j/C836D09262",
    "https://wd5.myworkdaysite.com/recruiting",
    "https://careers.com/job/1",
])
def test_url_that_names_no_employer_gives_none(url):
    assert extract_company(url) is None
