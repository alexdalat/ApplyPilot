const TIMED_OUT = "Export timed out";
// The action call itself failed: the network dropped, or the server threw before returning a reason.
export const NO_REPLY = "No reply from the server";

export const REFRESH_STATUS_PATH = "/refresh-status";

export interface RefreshStatus {
  running: boolean;
  /** Why the last export failed; null when it succeeded or none has run. */
  failed: string | null;
  /** When the job list was last written, in ms; a change means newer data is on disk. */
  snapshotAt: number;
}

/** One line saying why the host-side export failed; rethrows a value that is not an error. */
export function refreshFailure(error: unknown): string {
  if (!(error instanceof Error)) throw error;
  if ("killed" in error && error.killed === true) return TIMED_OUT;
  if ("stderr" in error && typeof error.stderr === "string") {
    const lastLine = error.stderr.trim().split("\n").at(-1);
    if (lastLine) return lastLine;
  }
  return error.message;
}

// One dropped request during a minutes-long export is noise; this many in a row means the server is gone.
export const MAX_MISSED_POLLS = 5;

/** Whether a status reply means the page is out of date: the job list moved past what it shows, or a run it saw in flight has ended (skill files land after the last job-list write). */
export function needsRerender(
  status: RefreshStatus,
  shownSnapshotAt: number,
  sawRunning: boolean,
): boolean {
  return (
    status.snapshotAt !== shownSnapshotAt || (sawRunning && !status.running)
  );
}

/** Consecutive status polls that got no reply, counting this one. */
export function missedPolls(previous: number, replied: boolean): number {
  return replied ? 0 : previous + 1;
}

export function pollingGivesUp(missed: number): boolean {
  return missed >= MAX_MISSED_POLLS;
}
