const TIMED_OUT = "Export timed out";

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
