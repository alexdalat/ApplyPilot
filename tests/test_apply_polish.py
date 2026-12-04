"""Follow-up fixes in the apply stage: success inference, dry-run gate, HITL, --url selection."""
from __future__ import annotations

import pytest

from applypilot.apply.result_handlers import _infer_result_from_output


@pytest.mark.parametrize("output", [
    "The application was successfully submitted; no further steps needed.",
    "Application submitted successfully, no errors.",
    "Thank you for applying! Nothing else to do.",
    "Successfully submitted. I didn't need a cover letter.",
])
def test_negation_after_success_phrase_keeps_it_applied(output):
    assert _infer_result_from_output(output) == "applied"


@pytest.mark.parametrize("output", [
    "The form could not be successfully submitted.",
    "Nothing was successfully submitted, the button stayed disabled.",
    "I didn't see a thank you for applying page.",
    "Clicked Submit; never got to application submitted successfully.",
])
def test_negation_before_success_phrase_in_same_clause_cancels_it(output):
    assert _infer_result_from_output(output) != "applied"
