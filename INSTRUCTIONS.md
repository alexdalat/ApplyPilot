# ApplyPilot — Usage

## Daily loop

```bash
applypilot status      # pipeline funnel: where jobs are stuck
applypilot run         # discover -> enrich -> score -> tailor -> cover
applypilot apply       # auto-apply to ready jobs (browser workers)
applypilot dashboard   # web dashboard on the Tailscale IP (Ctrl+C stops)
applypilot track       # pull employer replies from Gmail
```

`applypilot run` with no stage argument runs them all.

## Running individual stages

```bash
applypilot run discover                 # find new postings
applypilot run enrich                   # fetch full job descriptions
applypilot run score --limit 100        # AI fit score, 0-10
applypilot run tailor --limit 50        # tailored resume per job
applypilot run cover                    # cover letters
applypilot retailor [--url URL]         # redo resumes tailored before the master changed
applypilot run score tailor cover --stream   # concurrent
```

Useful flags: `--min-score N`, `--max-age-days N` (0 disables), `--limit N`,
`--dry-run`, `--source hn` (repeatable; `--list-sources` to see them).

## Applying

```bash
applypilot apply --dry-run --url URL    # rehearse one job, nothing submitted
applypilot apply --limit 5              # submit five
applypilot apply -w 5 --continuous      # five workers, keep polling
applypilot apply --no-hitl              # overnight: park jobs needing a human
```

A worker pauses and opens a browser when it needs you (login, captcha,
odd form). Finish the step in the window, click Done in the banner, and the
agent resumes with a record of what you did. `--no-hitl` parks those jobs for
the next run instead.

Fixing state by hand:

```bash
applypilot apply --mark-applied URL
applypilot apply --mark-failed URL --fail-reason "closed"
applypilot apply --reset-failed          # retryable failures only
applypilot apply --sessions              # saved ATS logins
```

## Dashboard

```bash
applypilot dashboard                 # refresh data, build if needed, serve
applypilot dashboard --min-score 7   # start with the score filter at 7
```

## Supporting data

```bash
applypilot qa list        # answers reused for screening questions
applypilot creds list     # saved site logins
applypilot track --actions   # replies waiting on you
```
