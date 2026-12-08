import type { RunKind, RunRecord, RunStatus, RunSummary } from "./types";

/** Mirrors `dashboard.runs.STALE_RUN_S`: a live run rewrites its heartbeat every 10 s. */
export const STALE_RUN_MS = 45_000;
const ACTIVE: ReadonlySet<RunStatus> = new Set(["waiting", "running"]);

/** A waiting or running record whose heartbeat stopped belongs to a process that died. */
export function effectiveStatus(
  run: Pick<RunRecord, "status" | "heartbeatAt">,
  nowMs: number,
): RunStatus {
  if (!ACTIVE.has(run.status)) return run.status;
  const heartbeat = Date.parse(run.heartbeatAt);
  if (Number.isNaN(heartbeat))
    throw new Error(`unparseable heartbeat: ${run.heartbeatAt}`);
  return nowMs - heartbeat > STALE_RUN_MS ? "interrupted" : run.status;
}

// A record a dead process left behind carries no error of its own.
const INTERRUPTED = "Interrupted";

/** The one line saying why a run failed or was interrupted; null for any other status. */
export function failureReason(
  run: Pick<RunRecord, "status" | "error">,
): string | null {
  if (run.status === "failed") return run.error ?? "Failed";
  if (run.status === "interrupted") return run.error ?? INTERRUPTED;
  return null;
}

export function isActive(run: Pick<RunRecord, "status">): boolean {
  return ACTIVE.has(run.status);
}

const newestFirst = (a: RunSummary, b: RunSummary) =>
  Date.parse(b.createdAt) - Date.parse(a.createdAt) || (a.id < b.id ? 1 : -1);

/** Records as /api/status sends them: no input, status derived, createdAt descending. */
export function summarizeRuns(
  records: RunRecord[],
  nowMs: number,
): RunSummary[] {
  return records
    .map(({ input: _input, ...run }) => {
      const status = effectiveStatus(run, nowMs);
      return { ...run, status, step: status === run.status ? run.step : null };
    })
    .sort(newestFirst);
}

/** Active runs first, then finished ones, each newest first. */
export function sortRuns(runs: RunSummary[]): RunSummary[] {
  return [...runs].sort(
    (a, b) => Number(isActive(b)) - Number(isActive(a)) || newestFirst(a, b),
  );
}

/** The newest active run on the job, if any; `runs` are newest first. */
export function activeRunFor(
  runs: RunSummary[],
  jobId: string,
): RunSummary | undefined {
  return runs.find((run) => run.jobId === jobId && isActive(run));
}

const endedAt = (run: RunSummary) =>
  Date.parse(run.finishedAt ?? run.heartbeatAt);

/** The job's run that ended last: the outcome the owner saw most recently, whatever order the runs were submitted in. */
export function lastOutcomeFor(
  runs: RunSummary[],
  jobId: string,
): RunSummary | undefined {
  return runs
    .filter((run) => run.jobId === jobId && !isActive(run))
    .reduce<RunSummary | undefined>(
      (last, run) => (last && endedAt(last) >= endedAt(run) ? last : run),
      undefined,
    );
}

export const KIND_LABEL: Record<RunKind, string> = {
  tailor: "Tailor",
  retailor: "Re-tailor",
  "mark-applied": "Mark applied",
  refresh: "Refresh",
};
const WORKING_LABEL: Record<RunKind, string> = {
  tailor: "Tailoring",
  retailor: "Re-tailoring",
  "mark-applied": "Marking applied",
  refresh: "Refreshing",
};

/** One line about a job's run: what an active run is doing, or why a finished one failed or what it noted. */
export function runLine(run: RunSummary): string | null {
  if (isActive(run)) {
    const working = WORKING_LABEL[run.kind];
    return !run.step || run.step === working
      ? working
      : `${working}: ${run.step}`;
  }
  const outcome = failureReason(run) ?? run.notice;
  return outcome && `${KIND_LABEL[run.kind]}: ${outcome}`;
}

/** The times a run row shows; a run that never started is dated by when it was queued. */
export function runTimes(run: RunSummary): { label: string; at: string }[] {
  const times = run.startedAt
    ? [{ label: "Started", at: run.startedAt }]
    : [{ label: "Queued", at: run.createdAt }];
  if (run.finishedAt) times.push({ label: "Finished", at: run.finishedAt });
  return times;
}
