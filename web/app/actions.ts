"use server";

import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { refresh } from "next/cache";
import { type PasteOutcome, pastedJob, pasteJob } from "@/lib/paste";
import { refreshFailure } from "@/lib/refresh";
import { REFRESH_TIMEOUT_MS, startRefresh } from "@/lib/refreshRun";
import { keptPreviousReason } from "@/lib/retailor";
import { dataDir, EXPORT_MODULE, pythonBin } from "@/lib/snapshot";

const run = promisify(execFile);
// Several tailor LLM calls and LaTeX renders, then the same export as a refresh.
const RETAILOR_TIMEOUT_MS = 20 * 60_000;

/** Start the host-side export and return at once; `/refresh-status` reports the run. */
export async function requestRefresh(): Promise<void> {
  startRefresh();
}

const retailoring = new Map<string, Promise<unknown>>();

/** Re-tailor one job from the current master resume, then rewrite the snapshot; returns the reason when the previous resume was kept. */
export async function retailorJob(url: string): Promise<string | null> {
  let pending = retailoring.get(url);
  if (!pending) {
    // `--retailor=` keeps a URL that starts with "-" from parsing as a flag.
    pending = run(
      pythonBin(),
      ["-m", EXPORT_MODULE, dataDir(), `--retailor=${url}`],
      {
        timeout: RETAILOR_TIMEOUT_MS,
      },
    ).finally(() => retailoring.delete(url));
    retailoring.set(url, pending);
  }
  let kept: string | null = null;
  try {
    await pending;
  } catch (error) {
    kept = keptPreviousReason(error);
  }
  refresh();
  return kept;
}

/** Tailor a resume (and, when asked, a cover letter) for the job in the form, then rewrite the snapshot. */
export async function tailorPastedJob(form: FormData): Promise<PasteOutcome> {
  const outcome = await pasteJob(pastedJob(form));
  refresh();
  return outcome;
}

const marking = new Map<string, Promise<unknown>>();

/** Record a manual application as submitted, then rewrite the snapshot; returns the reason when it was not recorded. */
export async function markApplied(url: string): Promise<string | null> {
  let pending = marking.get(url);
  if (!pending) {
    pending = run(
      pythonBin(),
      ["-m", EXPORT_MODULE, dataDir(), `--mark-applied=${url}`],
      { timeout: REFRESH_TIMEOUT_MS },
    ).finally(() => marking.delete(url));
    marking.set(url, pending);
  }
  let failed: string | null = null;
  try {
    await pending;
  } catch (error) {
    failed = refreshFailure(error);
  }
  refresh();
  return failed;
}
