"""ApplyPilot application response tracking.

Monitors Gmail for responses to job applications, classifies them with AI,
and maintains per-job tracking documents with timelines and action items.
"""

import logging
from datetime import datetime, timezone

from rich.console import Console
from rich.table import Table

from applypilot.database import (
    commit_with_retry,
    get_applied_jobs,
    get_connection,
    get_action_items,
    get_tracking_stats,
)

log = logging.getLogger(__name__)
console = Console()

# tracking_emails.job_url is NOT NULL; LLM-noise emails are stored under this
# placeholder so the next run's dedup skips them instead of paying the LLM again.
NOISE_EMAIL_JOB_URL = "noise://"
# A reply that could belong to several applications at one employer waits here;
# every run re-matches it (decision #93).
UNMATCHED_EMAIL_JOB_URL = "unmatched://"


def _report_gmail_failure(what: str, error: Exception) -> None:
    from applypilot.dashboard.logins import record_login
    from applypilot.tracking.gmail_client import (
        EXPIRED_LOGIN_ERROR,
        OAUTH_SETUP_COMMAND,
        GmailToolError,
        login_expired,
    )

    if login_expired(error):
        record_login("gmail", ok=False)
        # soft_wrap: the systemd journal shows a non-TTY console, which Rich would wrap at 80 columns.
        console.print(f"[red]Gmail login expired or revoked ({EXPIRED_LOGIN_ERROR}); re-authorize with:[/red] {OAUTH_SETUP_COMMAND}",
                      soft_wrap=True, highlight=False)
        return
    console.print(f"[red]{what}:[/red] {type(error).__name__}: {error}")
    if isinstance(error, GmailToolError):
        console.print(f"[dim]If the Gmail token expired or was revoked, re-authorize: {OAUTH_SETUP_COMMAND}[/dim]")
    else:
        console.print("[dim]Run `applypilot track --setup` to verify Gmail connectivity.[/dim]")


def show_action_items() -> None:
    """Display pending action items as a Rich table."""
    items = get_action_items()
    if not items:
        console.print("[dim]No pending action items.[/dim]")
        return

    table = Table(title="Pending Action Items", show_header=True, header_style="bold cyan")
    table.add_column("Due", style="bold")
    table.add_column("Company")
    table.add_column("Title", max_width=25)
    table.add_column("Action", max_width=35)
    table.add_column("Status")

    for item in items:
        due = item["next_action_due"] or "N/A"
        company = item["company"] or "Unknown"
        title = (item["title"] or "Untitled")[:25]
        action = (item["next_action"] or "")[:35]
        status = item["tracking_status"] or ""
        table.add_row(due, company, title, action, status)

    console.print(table)


def _process_classified_email(
    email: dict,
    result: dict,
    applied_jobs: list[dict],
    dry_run: bool,
    conn,
    counters: dict,
) -> None:
    """Match a classified email to a job and store results.

    Shared logic for both triage-classified and LLM-classified emails.
    Mutates counters dict in place.
    """
    import json

    from applypilot.tracking.matcher import match_email_to_job
    from applypilot.database import (
        store_tracking_email,
        store_tracking_person,
        update_tracking_status,
        update_job_tracking_fields,
        create_stub_job,
        fill_empty_company,
        record_last_email_at,
    )

    classification = result["classification"]
    if classification == "noise":
        if not dry_run:
            store_tracking_email({
                "email_id": email["id"],
                "thread_id": email.get("thread_id"),
                "job_url": NOISE_EMAIL_JOB_URL,
                "sender": email.get("sender"),
                "sender_name": email.get("sender_name"),
                "subject": email.get("subject"),
                "received_at": email.get("date"),
                "classification": classification,
                "classified_at": datetime.now(timezone.utc).isoformat(),
            }, conn)
        return

    match = match_email_to_job(email, applied_jobs)

    if match and match["job_url"] is None:
        job_url = UNMATCHED_EMAIL_JOB_URL
        counters["unmatched"] += 1
    elif match:
        job_url = match["job_url"]
        counters["matched"] += 1
        log.info("Matched email '%s' -> %s (score: %d)",
                 email.get("subject", "")[:50], job_url[:60], match["score"])
        if match["company"] and not dry_run:
            fill_empty_company(job_url, match["company"], conn)
    else:
        if dry_run:
            console.print(
                f"  [dim]DRY RUN (new):[/dim] {email.get('subject', '')[:60]} "
                f"-> [bold]{classification}[/bold] (no matching job -- would create stub)"
            )
            return
        job_url = create_stub_job(email, classification, conn)
        counters["stubs"] += 1
        log.info("Created stub job for '%s' -> %s",
                 email.get("subject", "")[:50], job_url[:60])

    now = datetime.now(timezone.utc).isoformat()

    if dry_run:
        console.print(
            f"  [dim]DRY RUN:[/dim] {email.get('subject', '')[:60]} "
            f"-> [bold]{classification}[/bold] -> {job_url[:50]}"
        )
        return

    store_tracking_email({
        "email_id": email["id"],
        "thread_id": email.get("thread_id"),
        "job_url": job_url,
        "sender": email.get("sender"),
        "sender_name": email.get("sender_name"),
        "subject": email.get("subject"),
        "received_at": email.get("date"),
        "snippet": email.get("snippet"),
        "body_text": email.get("body", ""),
        "classification": classification,
        "extracted_data": json.dumps({
            "people": result.get("people", []),
            "dates": result.get("dates", []),
            "action_items": result.get("action_items", []),
            "summary": result.get("summary", ""),
        }),
        "classified_at": now,
    }, conn)

    if job_url == UNMATCHED_EMAIL_JOB_URL:
        return
    update_tracking_status(job_url, classification, conn)
    record_last_email_at(job_url, email["date"], conn)

    action_items = result.get("action_items", [])
    if action_items:
        first = action_items[0]
        update_job_tracking_fields(job_url, {
            "next_action": first.get("task", ""),
            "next_action_due": first.get("deadline"),
        }, conn)

    for person in result.get("people", []):
        if person.get("email") or person.get("name"):
            store_tracking_person({
                "job_url": job_url,
                "name": person.get("name"),
                "title": person.get("title"),
                "email": person.get("email"),
                "source_email_id": email["id"],
                "first_seen_at": now,
            }, conn)


def archive_confirmations(conn, dry_run: bool) -> tuple[int, dict[str, str]]:
    """Take stored confirmations out of the Gmail inbox; returns (archived, failure reason by email id).

    Only the INBOX label of the confirmation message itself is removed, so a
    later message in its thread (a follow-up, an interview) keeps the thread in
    the inbox. A failure leaves the row unmarked, so the next run retries it.
    """
    import asyncio

    from applypilot.database import confirmations_to_archive, mark_emails_archived
    from applypilot.tracking.gmail_client import archive_messages, session_failure

    pending = confirmations_to_archive(conn)
    if not pending:
        return 0, {}
    if dry_run:
        console.print(f"  [dim]DRY RUN:[/dim] would archive {len(pending)} confirmations")
        return 0, {}

    try:
        failures = asyncio.run(archive_messages(pending))
    except Exception as e:
        cause = session_failure(e)
        failures = {email_id: f"Gmail session failed: {type(cause).__name__}: {cause}" for email_id in pending}

    archived = [email_id for email_id in pending if email_id not in failures]
    mark_emails_archived(archived, conn)
    if archived:
        console.print(f"  Archived {len(archived)} confirmations out of the inbox")
    for email_id, reason in failures.items():
        console.print(f"  [yellow]Archive failed for email {email_id} (retried next run):[/yellow] {reason}")
    return len(archived), failures


def rematch_stored_emails(conn=None, dry_run: bool = False) -> dict:
    """Move each stored reply that names a role other than its job's to the application for that role.

    Idempotent. Only a reply whose role the current rules match to one
    application moves; a reply naming no role, or one whose role fits no single
    application, stays where it is (replies stored before bodies were kept name
    none, and a wrong move is worse than a pile). Each job a reply moved off or
    onto gets its tracking status, state and last email time recomputed from the
    replies it now holds; a tracking stub left with none is deleted. A reply whose
    job the rules confirm names the employer of that job when its company is
    empty. Interview invitations stored as another class are relabelled first.

    Returns {moved, companies, relabelled}.
    """
    from applypilot.database import (
        _TRACKING_PRIORITY,
        fill_empty_company,
        sync_tracking_from_emails,
    )
    from applypilot.tracking.classifier import INTERVIEW_UPGRADES, interview_invite
    from applypilot.tracking.matcher import extract_role_title, match_email_to_job, same_role

    if conn is None:
        conn = get_connection()
    applied_jobs = get_applied_jobs(conn)
    titles = {job["url"]: job["title"] or "" for job in applied_jobs}
    classes = [c for c in _TRACKING_PRIORITY if c != "ghosted"]
    rows = conn.execute(
        "SELECT email_id, job_url, sender, sender_name, subject, received_at, snippet, body_text, classification "
        f"FROM tracking_emails WHERE classification IN ({', '.join('?' * len(classes))}) "
        "AND job_url != ? ORDER BY received_at, email_id",
        [*classes, UNMATCHED_EMAIL_JOB_URL],
    ).fetchall()

    counts = {"moved": 0, "companies": 0, "relabelled": 0}
    touched: set[str] = set()
    for row in rows:
        email = {
            "id": row["email_id"], "sender": row["sender"] or "", "sender_name": row["sender_name"] or "",
            "subject": row["subject"] or "", "snippet": row["snippet"] or "", "date": row["received_at"] or "",
            "body": row["body_text"] or "",
        }
        if row["classification"] in INTERVIEW_UPGRADES and interview_invite(email):
            counts["relabelled"] += 1
            log.info("Relabelled as interview: '%s'", email["subject"][:60])
            if not dry_run:
                conn.execute("UPDATE tracking_emails SET classification = 'interview' WHERE email_id = ?",
                             (row["email_id"],))
                touched.add(row["job_url"])

        match = match_email_to_job(email, applied_jobs)
        if not (match and match["job_url"]):
            continue
        target = row["job_url"]
        role = extract_role_title(email)
        if match["job_url"] != target and role and not same_role(role, titles.get(target, "")):
            target = match["job_url"]
        if target != match["job_url"]:
            continue
        if match["company"] and not dry_run and fill_empty_company(target, match["company"], conn):
            counts["companies"] += 1
            log.info("Named the employer of %s: %s", target[:60], match["company"])
            applied_jobs = get_applied_jobs(conn)
        if target == row["job_url"]:
            continue
        counts["moved"] += 1
        log.info("Re-matched email '%s': %s -> %s", email["subject"][:50], row["job_url"][:60], target[:60])
        if dry_run:
            console.print(f"  [dim]DRY RUN:[/dim] {email['subject'][:60]}: {row['job_url'][:60]} -> {target[:60]}")
            continue
        conn.execute("UPDATE tracking_emails SET job_url = ? WHERE email_id = ?", (target, row["email_id"]))
        conn.execute("UPDATE OR IGNORE tracking_people SET job_url = ? WHERE source_email_id = ?",
                     (target, row["email_id"]))
        conn.execute("DELETE FROM tracking_people WHERE source_email_id = ? AND job_url = ?",
                     (row["email_id"], row["job_url"]))
        touched |= {row["job_url"], target}
    commit_with_retry(conn)

    for job_url in touched:
        sync_tracking_from_emails(job_url, conn)
    emptied = [url for url in touched if url.startswith("manual://") and not conn.execute(
        "SELECT 1 FROM tracking_emails WHERE job_url = ?", (url,)).fetchone()]
    for url in emptied:
        conn.execute("DELETE FROM jobs WHERE url = ? AND site = 'manual'", (url,))
    commit_with_retry(conn)

    if any(counts.values()):
        console.print(
            f"  Re-matched stored emails: {counts['moved']} moved, {counts['companies']} employers named, "
            f"{counts['relabelled']} relabelled as interview"
        )
    return counts


def run_tracking(
    days: int = 14,
    ghosted_days: int = 7,
    limit: int = 100,
    dry_run: bool = False,
) -> dict:
    """Run the full tracking pipeline with triage optimization.

    Flow:
      1. Search Gmail for metadata only (no body reads)
      2. Deduplicate against tracking_emails table
      3. Triage with pure Python (auto-classify rejections/noise)
      4. Read bodies only for LLM-needed emails (a failed read aborts the run)
      5. Store auto-rejections
      6. LLM classify ambiguous/interview/offer/confirmation emails, match and store
      7. Archive stored confirmations out of the Gmail inbox (a failure is reported, not fatal)
      8. Detect ghosting
      9. Generate markdown docs
      10. Print summary with triage stats

    Returns:
        Dict with counts: {fetched, matched, classified, ghosted, errors, archived,
        archive_failed, triage_savings_pct}
    """
    import asyncio

    from applypilot.dashboard.logins import record_login
    from applypilot.tracking.gmail_client import search_application_emails, read_email_bodies
    from applypilot.tracking.classifier import classify_email
    from applypilot.tracking.dates import normalize_stored_dates
    from applypilot.tracking.triage import triage_batch
    from applypilot.tracking.ghosting import detect_ghosted
    from applypilot.tracking.markdown_gen import generate_tracking_doc
    from applypilot.database import (
        email_already_tracked,
        update_job_tracking_fields,
    )

    conn = get_connection()
    if not dry_run:
        normalize_stored_dates(conn)
    # Before Gmail is reached, so stored replies are re-placed even when the fetch fails.
    rematch_stored_emails(conn, dry_run)
    applied_jobs = get_applied_jobs(conn)

    console.print("\n[bold blue]Tracking Responses[/bold blue]")
    console.print(f"  Applied jobs: {len(applied_jobs)}")
    console.print(f"  Look-back:   {days} days")
    console.print(f"  Dry run:     {dry_run}\n")

    # 1. Search emails (metadata only — no body reads)
    try:
        emails, malformed_count = asyncio.run(search_application_emails(days=days))
    except Exception as e:
        _report_gmail_failure("Gmail fetch failed", e)
        return {"fetched": 0, "matched": 0, "classified": 0, "ghosted": 0, "errors": 1}
    record_login("gmail", ok=True)

    console.print(f"  Fetched {len(emails)} emails from Gmail")
    if malformed_count:
        console.print(f"  [yellow]Skipped {malformed_count} emails with a missing or bad Date header[/yellow]")

    # 2. Deduplicate, then take at most `limit` new emails, oldest first so none ages out of the window
    unseen = sorted((e for e in emails if not email_already_tracked(e["id"], conn)),
                    key=lambda e: datetime.fromisoformat(e["date"]))
    new_emails = unseen[:limit]
    console.print(f"  New emails:  {len(new_emails)} (skipped {len(emails) - len(unseen)} duplicates)")
    if len(unseen) > limit:
        console.print(f"  [yellow]{len(unseen) - limit} newer emails wait for the next run (--limit {limit})[/yellow]")

    if not new_emails:
        console.print("  Nothing new to process.")
        archived_count, archive_failures = archive_confirmations(conn, dry_run)
        ghosted_count = 0
        if not dry_run:
            ghosted_count = detect_ghosted(applied_jobs, ghosted_days=ghosted_days, conn=conn)
        return {"fetched": len(emails), "matched": 0, "stubs": 0,
                "classified": 0, "ghosted": ghosted_count, "errors": malformed_count,
                "archived": archived_count,
                "archive_failed": len(archive_failures),
                "triage_savings_pct": 0.0}

    # 3. Triage with pure Python
    triage_results, triage_stats = triage_batch(new_emails)
    console.print(f"  {triage_stats.summary()}")

    counters = {"matched": 0, "stubs": 0, "unmatched": 0}
    classified_count = 0
    error_count = malformed_count

    # 4. Read bodies only for LLM-needed emails, before anything is stored,
    #    so a failed read leaves every email untracked and retried next run.
    llm_emails = [email for email, triage in triage_results if triage.classification == "llm_needed"]

    if llm_emails:
        console.print(f"  Reading {len(llm_emails)} email bodies for LLM classification...")
        try:
            bodies = asyncio.run(read_email_bodies([e["id"] for e in llm_emails]))
        except Exception as e:
            _report_gmail_failure("Gmail body read failed", e)
            return {"fetched": len(emails), "matched": 0, "classified": 0, "ghosted": 0, "errors": 1}

        for email in llm_emails:
            full = bodies[email["id"]]
            email["body"] = full["body"]
            email["thread_id"] = full["thread_id"] or email.get("thread_id")

    # 5. Process auto-rejections (no body needed)
    for email, triage in triage_results:
        if triage.classification == "rejection":
            result = triage.to_classifier_dict()
            classified_count += 1
            _process_classified_email(email, result, applied_jobs, dry_run, conn, counters)

    if llm_emails:
        # 6. LLM classify
        for email in llm_emails:
            try:
                result = classify_email(email)
                classified_count += 1
            except Exception as e:
                log.warning("Classification failed for email %s: %s", email["id"], e)
                error_count += 1
                continue

            _process_classified_email(email, result, applied_jobs, dry_run, conn, counters)

    # 7. Archive confirmations, new and earlier ones, out of the inbox
    archived_count, archive_failures = archive_confirmations(conn, dry_run)

    # 8. Detect ghosting
    ghosted_count = 0
    if not dry_run:
        ghosted_count = detect_ghosted(applied_jobs, ghosted_days=ghosted_days, conn=conn)

    # 9. Generate markdown docs
    matched_count = counters["matched"]
    if not dry_run:
        doc_count = 0
        for job in applied_jobs:
            if job.get("tracking_status") or matched_count > 0:
                row = conn.execute("SELECT * FROM jobs WHERE url = ?", (job["url"],)).fetchone()
                if row and row["tracking_status"]:
                    path = generate_tracking_doc(dict(zip(row.keys(), row)), conn)
                    if path:
                        update_job_tracking_fields(job["url"], {"tracking_doc_path": path}, conn)
                        doc_count += 1
        if doc_count:
            console.print(f"  Generated {doc_count} tracking documents")

    # 10. Summary
    console.print("\n[bold]Tracking Summary[/bold]")
    console.print(f"  Emails fetched:   {len(emails)}")
    console.print(f"  New emails:       {len(new_emails)}")
    console.print(f"  Matched to jobs:  {matched_count}")
    if counters["stubs"]:
        console.print(f"  New jobs (manual): {counters['stubs']}")
    if counters["unmatched"]:
        console.print(f"  Unmatched (several applications fit): {counters['unmatched']}")
    console.print(f"  Classified:       {classified_count}")
    console.print(f"  LLM calls:        {len(llm_emails)} (of {len(new_emails)} new)")
    console.print(f"  Triage savings:   {triage_stats.savings_pct:.0f}%")
    console.print(f"  Ghosted detected: {ghosted_count}")
    console.print(f"  Archived:         {archived_count}")
    if archive_failures:
        console.print(f"  Archive failures: {len(archive_failures)} (retried next run)")
    if error_count:
        console.print(f"  Errors:           {error_count}")

    # Show tracking stats
    tracking_stats = get_tracking_stats(conn)
    if tracking_stats:
        console.print("\n[bold]Status Breakdown[/bold]")
        for status, count in sorted(tracking_stats.items(), key=lambda x: -x[1]):
            emoji = {
                "confirmation": "[green]",
                "rejection": "[red]",
                "interview": "[magenta]",
                "follow_up": "[yellow]",
                "offer": "[cyan]",
                "ghosted": "[dim]",
            }.get(status, "[white]")
            console.print(f"  {emoji}{status}[/]: {count}")

    console.print()
    return {
        "fetched": len(emails),
        "matched": matched_count,
        "stubs": counters["stubs"],
        "classified": classified_count,
        "ghosted": ghosted_count,
        "errors": error_count,
        "archived": archived_count,
        "archive_failed": len(archive_failures),
        "triage_savings_pct": triage_stats.savings_pct,
    }
