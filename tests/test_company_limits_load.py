import pytest

from applypilot import config


@pytest.fixture
def limits_file(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "APP_DIR", tmp_path)
    monkeypatch.setattr(config, "_company_limits_cache", None)
    return tmp_path / config.COMPANY_LIMITS_PATH_NAME


def test_malformed_limits_file_raises_instead_of_unblocking(limits_file):
    limits_file.write_text("overrides:\n  acme:\n\tmax_in_flight: 0\n", encoding="utf-8")

    with pytest.raises(ValueError, match=config.COMPANY_LIMITS_PATH_NAME):
        config.get_company_limit("acme")


def test_non_mapping_limits_file_raises(limits_file):
    limits_file.write_text("- acme\n- globex\n", encoding="utf-8")

    with pytest.raises(ValueError, match="expected mapping"):
        config.get_company_limit("acme")


def test_valid_limits_file_blocks_company(limits_file):
    limits_file.write_text("overrides:\n  Acme:\n    max_in_flight: 0\n", encoding="utf-8")

    assert config.get_company_limit("acme") == (0, config.DEFAULTS["in_flight_window_days"])


def test_overrides_written_as_a_list_raises(limits_file):
    limits_file.write_text("overrides:\n  - acme:\n      max_in_flight: 0\n", encoding="utf-8")

    with pytest.raises(ValueError, match="overrides"):
        config.get_company_limit("acme")


def test_override_entry_that_is_not_a_mapping_raises(limits_file):
    limits_file.write_text("overrides:\n  acme: 0\n", encoding="utf-8")

    with pytest.raises(ValueError, match="acme"):
        config.get_company_limit("acme")
