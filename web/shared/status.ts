import { failureReason, isActive } from "./runView";
import type { RunSummary, StatusReply } from "./types";

export const STATUS_PATH = "/api/status";
export const ACTIVE_POLL_MS = 3_000;
export const IDLE_POLL_MS = 30_000;
// A request lost on a flaky phone link can hang for minutes; count it as a missed poll instead.
export const POLL_TIMEOUT_MS = 10_000;
// One dropped request is noise; this many in a row means the server is gone.
export const MAX_MISSED_POLLS = 5;
// The action call itself failed: the network dropped, or the server threw before returning.
export const NO_REPLY = "No reply from the server";

/** Fast while something is in flight, so steps and finished runs show up; slow otherwise, to pick up runs started on another device. */
export function pollInterval(
  runs: RunSummary[],
  startPending: boolean,
): number {
  return startPending || runs.some(isActive) ? ACTIVE_POLL_MS : IDLE_POLL_MS;
}

/** Whether a status reply means the page is out of date: the job list moved past what it shows, or a run it saw active has finished. */
export function needsRerender(
  reply: StatusReply,
  shownSnapshotAt: number,
  sawActive: ReadonlySet<string>,
): boolean {
  return (
    reply.snapshotAt !== shownSnapshotAt ||
    reply.runs.some((run) => sawActive.has(run.id) && !isActive(run))
  );
}

/** Whether stats.json was rewritten since the Stats page rendered. */
export function statsChanged(
  statsAt: number | null,
  shownStatsAt: number | null,
): boolean {
  return statsAt !== shownStatsAt;
}

/** Consecutive status polls that got no reply, counting this one. */
export function missedPolls(previous: number, replied: boolean): number {
  return replied ? 0 : previous + 1;
}

export function pollingGivesUp(missed: number): boolean {
  return missed >= MAX_MISSED_POLLS;
}

export interface RefreshState {
  updating: boolean;
  /** Why the newest refresh run failed or was interrupted; null otherwise. */
  failed: string | null;
}

/** What the Refresh button shows, from runs newest first. */
export function refreshState(runs: RunSummary[]): RefreshState {
  const refreshes = runs.filter((run) => run.kind === "refresh");
  const newest = refreshes[0];
  return {
    updating: refreshes.some(isActive),
    failed: newest ? failureReason(newest) : null,
  };
}
