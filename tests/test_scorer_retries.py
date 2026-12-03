"""Scorer behaviors: the region pre-filter, failure retries and the score_failed give-up."""

import pytest

from applypilot.scoring.scorer import _check_ineligible

OUT_OF_REGION = "out-of-region location"


def _job(location: str) -> dict:
    return {"title": "Software Engineer", "location": location, "full_description": "US role."}


@pytest.mark.parametrize("location", [
    "Albuquerque, New Mexico",
    "Santa Fe, New Mexico, United States",
    "Remote - United States (New Mexico)",
])
def test_new_mexico_locations_are_not_out_of_region(location):
    assert _check_ineligible(_job(location)) is None


@pytest.mark.parametrize("location", ["Mexico City, Mexico", "Guadalajara, México"])
def test_mexico_locations_stay_out_of_region(location):
    assert _check_ineligible(_job(location)).startswith(OUT_OF_REGION)
