"""Success inference from agent output that has no RESULT line."""
from __future__ import annotations

import pytest

from applypilot.apply.result_handlers import _infer_result_from_output


@pytest.mark.parametrize("output", [
    "The form could not be successfully submitted because the Submit button stayed disabled.",
    "Dry run complete: nothing was successfully submitted.",
    "Unable to confirm the application submitted; no application received page.",
    "I didn't see a thank you for applying message after clicking Submit.",
])
def test_negated_success_phrase_is_not_applied(output):
    assert _infer_result_from_output(output) != "applied"


def test_strong_success_phrase_is_applied():
    output = "Clicked Submit. Thank you for applying! Your application has been received."
    assert _infer_result_from_output(output) == "applied"


def test_success_sentence_counts_when_another_sentence_is_negated():
    output = ("There was no cover letter field. "
              "The application was successfully submitted.")
    assert _infer_result_from_output(output) == "applied"


def test_two_weak_success_phrases_are_applied():
    output = "Application sent. The portal shows: application received."
    assert _infer_result_from_output(output) == "applied"


def test_failure_pattern_still_detected_after_negated_success():
    output = ("The application could not be successfully submitted. "
              "It was blocked by captcha.")
    assert _infer_result_from_output(output) == "captcha"
