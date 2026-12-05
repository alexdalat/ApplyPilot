"""Location accept patterns match on letter boundaries in every scraper."""

import pytest

from applypilot.discovery import greenhouse, hackernews, jobspy, smartextract, workday
from applypilot.discovery.location_match import matches_any

STATE_CODES = [", wa", ", ca", ", in", ", ne", ", co", ", ma", ", me", ", ar", ", ny", ", on", ", ut", ", de"]
COUNTRIES = ["united states", "usa", "canada", "united kingdom", "germany", "czech", "switzerland"]
PATTERNS = STATE_CODES + COUNTRIES


@pytest.mark.parametrize("location", [
    "Bangalore, India",
    "Sydney, New South Wales, Australia",
    "Bogota, Colombia",
    "Penang, Malaysia",
    "Mexico City, Mexico",
    "Buenos Aires, Argentina",
    "Auckland, New Zealand",
])
def test_rejects_foreign_location_that_only_shares_a_state_code_prefix(location):
    assert not matches_any(location, PATTERNS)


@pytest.mark.parametrize("location", [
    "Seattle, WA",
    "Seattle, WA, US",
    "Toronto, ON, CA",
    "Utrecht, UT, NL",
    "Berlin, BE, DE",
])
def test_accepts_two_letter_code_at_a_letter_boundary(location):
    assert matches_any(location, PATTERNS)


@pytest.mark.parametrize("location", [
    "Seattle, Washington",
    "SEATTLE, Washington",
    "San Francisco, California",
    "Indianapolis, Indiana",
    "Denver, Colorado",
    "Boston, Massachusetts",
    "Illinois, US Offsite, More...",
    "Seattle, New-York, San Francisco",
])
def test_accepts_full_state_name_for_a_configured_code(location):
    assert matches_any(location, [", wa", ", ca", ", in", ", co", ", ma", ", il", ", ny"])


def test_full_state_name_needs_its_own_code_configured():
    assert not matches_any("Boston, Massachusetts", [", wa"])


@pytest.mark.parametrize(("location", "patterns"), [
    ("US-CA-CHULA VISTA-B107 ~ 850 Lagoon Dr ~ BLDG 107, Mail Zone 1-C", [", ca"]),
    ("SF, SEA, NYC", [", ny"]),
    ("Seattle, onsite", [", wa"]),
    ("San Francisco, Mountain View", [", ca"]),
    ("Greater Chicago Area, More...", [", il"]),
    ("Toronto (HYBRID)", [", on"]),
])
def test_accepts_us_and_canadian_cities_and_subdivision_codes(location, patterns):
    assert matches_any(location, patterns)


@pytest.mark.parametrize(("location", "patterns"), [
    ("Prague, Czechia", ["czech"]),
    ("Lausanne, CH", ["switzerland"]),
    ("Glasgow, UK (ZUK118), More...", ["united kingdom"]),
    ("Barcelona, Madrid", ["spain"]),
    ("Dublin, London, Paris, Berlin, Stockholm", ["france"]),
    ("Warminster, Wiltshire", ["england"]),
    ("EU, India, Singapore", ["europe"]),
    ("European Union", ["europe"]),
    ("North America, Latin America, APAC", ["canada"]),
])
def test_accepts_european_and_north_american_aliases_of_a_configured_country(location, patterns):
    assert matches_any(location, patterns)


def test_country_name_does_not_match_inside_another_word():
    assert not matches_any("Lausanne, CH", ["usa"])


@pytest.mark.parametrize("location_ok", [
    lambda loc, acc: greenhouse._location_ok(loc, acc),
    lambda loc, acc: workday._location_ok(loc, acc, []),
    lambda loc, acc: jobspy._location_ok(loc, acc, []),
    lambda loc, acc: smartextract._location_ok(loc, acc, []),
], ids=["greenhouse", "workday", "jobspy", "smartextract"])
def test_scraper_filter_rejects_india_and_keeps_washington(location_ok):
    assert not location_ok("Bengaluru, India", PATTERNS)
    assert location_ok("Bellevue, Washington", PATTERNS)
    assert location_ok("Remote - India", PATTERNS)
    assert location_ok("", PATTERNS)


@pytest.mark.parametrize("location_ok", [
    lambda loc, rej: workday._location_ok(loc, [", wa"], rej),
    lambda loc, rej: jobspy._location_ok(loc, [", wa"], rej),
    lambda loc, rej: smartextract._location_ok(loc, [", wa"], rej),
], ids=["workday", "jobspy", "smartextract"])
def test_reject_list_still_wins_over_an_accept_match(location_ok):
    assert not location_ok("Seattle, WA (Contract)", ["contract"])


def test_hn_prefilter_skips_comment_naming_only_a_foreign_city():
    text = "Acme | Backend Engineer | Onsite in Bengaluru, India | Python, Postgres, Kafka | Full time"
    assert not hackernews._prefilter_comment(text, PATTERNS)


def test_hn_prefilter_keeps_comment_naming_a_configured_state():
    text = "Acme | Backend Engineer | Onsite in Seattle, Washington | Python, Postgres, Kafka | Full time"
    assert hackernews._prefilter_comment(text, PATTERNS)


def test_hn_prefilter_keeps_remote_comment_that_names_no_configured_place():
    text = ("Acme | Backend Engineer | REMOTE (US) | Full-time<p>We build payroll software "
            "for small businesses. Stack: Go and Postgres. Interested? Email jobs@acme.dev")
    assert hackernews._prefilter_comment(text, PATTERNS)
