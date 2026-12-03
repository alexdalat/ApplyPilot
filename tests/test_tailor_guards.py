"""The fabricated-tool guard on reworded bullets: tools must be backed by the master wherever they sit in a sentence."""

import pytest

from applypilot.scoring.master_resume import load_master
from applypilot.scoring.master_tailor import SelectionError, parse_draft
from test_master_tailor import FIXTURE, entry_json, reply

ENTRY = "sessionmaxxing"
INDEX = 2  # "Shipped an open-source release with Docker Compose deployment ..." (no numbers, no bold)


@pytest.fixture
def master():
    return load_master(FIXTURE)


def _parse(master, text):
    return parse_draft(master, reply(entry_json(master, ENTRY, [INDEX], rewrite={INDEX: text})))


def test_tool_opening_the_bullet_is_rejected(master):
    with pytest.raises(SelectionError, match="Kubernetes"):
        _parse(master, "Kubernetes deployment of an open-source release with Docker Compose")


def test_tool_after_a_colon_is_rejected(master):
    with pytest.raises(SelectionError, match="Terraform"):
        _parse(master, "Open-source release: Terraform deployment with Docker Compose")


def test_tool_after_a_semicolon_is_rejected(master):
    with pytest.raises(SelectionError, match="Kafka"):
        _parse(master, "Shipped an open-source release with Docker Compose; Kafka queued tasks from a session")


def test_tool_opening_a_second_sentence_is_rejected(master):
    with pytest.raises(SelectionError, match="Redis"):
        _parse(master, "Shipped an open-source release with Docker Compose. Redis queued tasks from a session")


def test_regular_past_tense_verb_missing_from_the_master_may_open_the_bullet(master):
    draft = _parse(master, "Orchestrated an open-source release with Docker Compose deployment")

    assert draft.entries[0].bullets[0].text.startswith("Orchestrated")


def test_irregular_past_tense_verb_missing_from_the_master_may_open_the_bullet(master):
    draft = _parse(master, "Troubleshot an open-source release with Docker Compose deployment")

    assert draft.entries[0].bullets[0].text.startswith("Troubleshot")
