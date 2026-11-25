"use server";

import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { refresh } from "next/cache";
import { dataDir } from "@/lib/snapshot";

const run = promisify(execFile);
const EXPORT_MODULE = "applypilot.web_export";
// Extraction for newly tailored jobs makes one LLM call each, so allow minutes, not seconds.
const REFRESH_TIMEOUT_MS = 10 * 60_000;

let inFlight: Promise<unknown> | null = null;

/** Re-run the host-side export (skill extraction for new tailored jobs, then the JSON snapshot). */
export async function refreshData(): Promise<void> {
  const python = process.env.APPLYPILOT_PYTHON;
  if (!python)
    throw new Error(
      "APPLYPILOT_PYTHON is not set; start the app with `applypilot dashboard`",
    );
  inFlight ??= run(python, ["-m", EXPORT_MODULE, dataDir()], {
    timeout: REFRESH_TIMEOUT_MS,
  }).finally(() => {
    inFlight = null;
  });
  await inFlight;
  refresh();
}
