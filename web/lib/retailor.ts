/** Exit code `python -m applypilot.web_export --retailor` uses when it kept the previous resume. */
export const KEPT_PREVIOUS_EXIT = 3;

/** The export's stderr reason when it kept the previous resume; rethrows every other failure. */
export function keptPreviousReason(error: unknown): string {
  if (
    error instanceof Error &&
    "code" in error &&
    error.code === KEPT_PREVIOUS_EXIT &&
    "stderr" in error &&
    typeof error.stderr === "string"
  ) {
    return error.stderr.trim();
  }
  throw error;
}
