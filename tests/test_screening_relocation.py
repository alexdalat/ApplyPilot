import pytest

from applypilot.apply.prompt import _build_location_check, _build_screening_section


def _profile(**personal):
    return {
        "personal": {"city": "Springfield", **personal},
        "experience": {"years_of_experience_total": "1"},
        "work_authorization": {"legally_authorized": True, "needs_sponsorship": False, "citizenships": ["United States"]},
    }


def test_screening_says_willing_to_relocate_when_profile_allows_it():
    section = _build_screening_section(_profile(willing_to_relocate=True))
    assert "lives in Springfield, willing to relocate anywhere" in section
    assert "cannot relocate" not in section


def test_screening_says_cannot_relocate_when_profile_is_silent():
    assert "lives in Springfield, cannot relocate" in _build_screening_section(_profile())


def test_location_check_lists_every_citizenship():
    profile = _profile()
    profile["work_authorization"]["citizenships"] = ["United States", "France"]
    assert "citizenships: United States, France." in _build_location_check(profile)


def test_location_check_requires_citizenships():
    profile = _profile()
    del profile["work_authorization"]["citizenships"]
    with pytest.raises(KeyError):
        _build_location_check(profile)
