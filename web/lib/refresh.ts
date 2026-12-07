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
