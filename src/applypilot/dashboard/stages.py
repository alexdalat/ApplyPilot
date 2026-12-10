"""Dashboard stage and tab of a job row."""

from __future__ import annotations

from applypilot.config import DEFAULTS
from applypilot.scoring.tailor import MAX_ATTEMPTS as MAX_TAILOR_ATTEMPTS

TABS = ("active", "archive", "applied")
# Jobs the owner may record as applied to by hand from the dashboard.
MARKABLE_STATES = frozenset({
    "scored", "low_score", "tailored", "cover_failed", "ready_to_apply", "manual_only", "tailor_failed", "apply_failed",
})

# Stage definitions: (label, bg_color, text_color)
STAGE_META = {
    "discovered":    ("Discovered",    "#64748b", "#e2e8f0"),
    "enrich_error":  ("Enrich Error",  "#ef4444", "#fecaca"),
    "enriched":      ("Enriched",      "#3b82f6", "#dbeafe"),
    "scored":        (f"Scored <{DEFAULTS['min_score']}", "#f59e0b", "#fef3c7"),
    "scored_high":   ("To tailor",     "#10b981", "#d1fae5"),
    "tailor_failed": ("Tailor Failed", "#ef4444", "#fecaca"),
    "tailored":      ("Tailored",      "#14b8a6", "#ccfbf1"),
    "cover_ready":   ("Cover Ready",   "#06b6d4", "#cffafe"),
    "needs_human":   ("Needs Human",   "#7c3aed", "#ede9fe"),
    "apply_manually": ("Apply manually", "#0ea5e9", "#e0f2fe"),
    "applied":       ("Applied",       "#10b981", "#d1fae5"),
    # Apply category stages
    "blocked_auth":         ("Auth Barrier",      "#f59e0b", "#fef3c7"),
    "blocked_technical":    ("Technical Issue",   "#f97316", "#ffedd5"),
    "archived_ineligible":  ("Ineligible",        "#6b7280", "#e5e7eb"),
    "non_us_only":          ("Non-US Only",       "#6b7280", "#e5e7eb"),
    "archived_expired":     ("Expired",           "#6b7280", "#e5e7eb"),
    "archived_platform":    ("Platform Blocked",  "#ef4444", "#fecaca"),
    "archived_no_url":      ("No URL",            "#6b7280", "#e5e7eb"),
    "manual_only":          ("No apply link",     "#64748b", "#e2e8f0"),
    "archived":             ("Archived",          "#6b7280", "#e5e7eb"),
    # Legacy stages (kept for backward compat until all rows have apply_category)
    "apply_failed":  ("Apply Failed",  "#ef4444", "#fecaca"),
    "apply_retry":   ("Retry Apply",   "#f97316", "#ffedd5"),
    # Tracking stages
    "track_confirmation": ("Confirmation", "#10b981", "#d1fae5"),
    "track_rejection":    ("Rejected",     "#ef4444", "#fecaca"),
    "track_interview":    ("Interview",    "#a855f7", "#f3e8ff"),
    "track_follow_up":    ("Follow-Up",    "#f59e0b", "#fef3c7"),
    "track_offer":        ("Offer",        "#14b8a6", "#ccfbf1"),
    "track_ghosted":      ("Ghosted",      "#64748b", "#e2e8f0"),
}

# An application's furthest step is in `state`, which a hand edit or a re-match can set without an email class.
_STATE_TRACKING_STAGES = {
    "interview": "track_interview",
    "offer": "track_offer",
    "rejected": "track_rejection",
}

# Archived categories go to the archive tab
_ARCHIVED_CATEGORIES = {
    "archived_ineligible", "archived_expired", "archived_platform", "archived_no_url",
}

# Blocked categories stay in active (retryable)
_BLOCKED_CATEGORIES = {
    "blocked_auth", "blocked_technical",
}

# States the state machine has retired from the pre-apply funnel, whatever the legacy columns say.
_RETIRED_STATE_STAGES = {
    "archived": "archived",
    "low_score": "scored",
    "tailor_failed": "tailor_failed",
}

# Shown whatever the min-score control says: each is actionable now or a record of an attempt,
# and dropping them would leave the Applied tab silently empty.
ALWAYS_SHOWN_STAGES = {
    "needs_human", "applied", "tailored", "cover_ready",
    "blocked_auth", "blocked_technical", "apply_failed", "apply_retry",
    "tailor_failed", "manual_only", "apply_manually",
} | {s for s in STAGE_META if s.startswith("track_")}


def _safe_get(row, key, default=None):
    """Safely get a value from a sqlite3.Row or dict."""
    try:
        val = row[key]
        return val if val is not None else default
    except (IndexError, KeyError):
        return default



def good_fit_to_apply_by_hand(row) -> bool:
    """A manual application worth the owner's time: a fit at the configured min score, eligible, not retired, not sent."""
    return (
        (row["fit_score"] or 0) >= DEFAULTS["min_score"]
        and not row["applied_at"]
        and _safe_get(row, "eligibility") != "non_us_only"
        and _safe_get(row, "state") not in _RETIRED_STATE_STAGES
    )


def classify_job(row) -> tuple[str, str]:
    """Classify a job into its pipeline stage and tab.

    Uses apply_category when available for precise classification of
    apply outcomes. Falls back to legacy error-based logic for rows
    that haven't been backfilled yet.

    Returns:
        (stage, tab) where tab is 'active', 'archive' or 'applied'.
    """
    # Check apply_category first (set by mark_result / backfill_categories)
    category = _safe_get(row, "apply_category")

    if row["apply_status"] == "needs_human":
        return "needs_human", "active"
    if row["applied_at"] and row["apply_status"] == "applied":
        stage = _STATE_TRACKING_STAGES.get(_safe_get(row, "state")) or f"track_{_safe_get(row, 'tracking_status')}"
        return (stage if stage in STAGE_META else "applied"), "applied"

    # A hand application with its resume ready is actionable, whatever its category or eligibility says.
    if _safe_get(row, "state") == "manual_only" and row["tailored_resume_path"]:
        return "apply_manually", "active"

    # Use category-based classification for apply outcomes
    if category:
        if category in _ARCHIVED_CATEGORIES:
            return category, "archive"
        if category in _BLOCKED_CATEGORIES:
            return category, "active"
        if category == "manual_only":
            return "manual_only", "active" if good_fit_to_apply_by_hand(row) else "archive"

    # Eligibility gate: non-US-only roles are terminal-archived by the
    # scorer — never show them as actionable, regardless of fit_score.
    if _safe_get(row, "eligibility") == "non_us_only":
        return "non_us_only", "archive"

    tailor_retries_left = (row["tailor_attempts"] or 0) < MAX_TAILOR_ATTEMPTS
    state = _safe_get(row, "state")
    retired_stage = _RETIRED_STATE_STAGES.get(state)
    # Every failed tailor attempt sets state tailor_failed, but pending_tailor retries it until attempts run out.
    if retired_stage and not (state == "tailor_failed" and tailor_retries_left):
        return retired_stage, "archive"

    # Pre-apply pipeline stages (no category set)
    if row["cover_letter_path"] and not row["apply_error"]:
        return "cover_ready", "active"
    if row["tailored_resume_path"] and not row["apply_error"]:
        return "tailored", "active"
    if not tailor_retries_left and not row["tailored_resume_path"]:
        return "tailor_failed", "archive"
    if row["fit_score"] is not None:
        if row["fit_score"] >= DEFAULTS["min_score"]:
            # Tailoring skips a job with no application URL; applying to it is manual (decision #20).
            if not row["application_url"]:
                return "manual_only", "active"
            return "scored_high", "active"
        return "scored", "archive"
    if row["detail_error"]:
        return "enrich_error", "archive"
    if row["full_description"]:
        return "enriched", "active"
    return "discovered", "active"
