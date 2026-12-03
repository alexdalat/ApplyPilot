"use server";

import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { refresh } from "next/cache";
import { keptPreviousReason } from "@/lib/retailor";
import { dataDir, EXPORT_MODULE, pythonBin } from "@/lib/snapshot";

const run = promisify(execFile);
// Extraction for newly tailored jobs makes one LLM call each, so allow minutes, not seconds.
const REFRESH_TIMEOUT_MS = 10 * 60_000;
// Several tailor LLM calls and LaTeX renders, then the same export as refreshData.
const RETAILOR_TIMEOUT_MS = 20 * 60_000;

let inFlight: Promise<unknown> | null = null;

/** Re-run the host-side export (skill extraction for new tailored jobs, then the JSON snapshot). */
export async function refreshData(): Promise<void> {
  inFlight ??= run(pythonBin(), ["-m", EXPORT_MODULE, dataDir()], {
    timeout: REFRESH_TIMEOUT_MS,
  }).finally(() => {
    inFlight = null;
  });
  await inFlight;
  refresh();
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
