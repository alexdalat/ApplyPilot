import type { RunRecord, RunStatus, RunSummary } from "./types";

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
    .map(({ input: _input, ...run }) => ({
      ...run,
      status: effectiveStatus(run, nowMs),
    }))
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

/** The newest run on the job, active or finished; `runs` are newest first. */
export function latestRunFor(
  runs: RunSummary[],
  jobId: string,
): RunSummary | undefined {
  return runs.find((run) => run.jobId === jobId);
}
