import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { dataDir, EXPORT_MODULE, getPipeline, pythonBin } from "./snapshot";
import type { JobCard } from "./types";

const run = promisify(execFile);
// `skill_dashboard.preview_stem`: PREVIEW_PREFIX plus PREVIEW_HASH_CHARS hex digits.
const PREVIEW_STEM = /^job_[0-9a-f]{16}$/;
// One skill extraction plus one judge call, each retried up to three times.
const PREVIEW_TIMEOUT_MS = 5 * 60_000;

const inFlight = new Map<string, Promise<unknown>>();

export function isPreviewStem(stem: string): boolean {
  return PREVIEW_STEM.test(stem);
}

export function previewJobUrl(jobs: JobCard[], stem: string): string | null {
  if (!isPreviewStem(stem)) return null;
  return jobs.find((job) => job.skillStem === stem)?.url ?? null;
}

/** Write the master-resume skill page for the snapshot job behind `stem`; no-op when no job has that stem. */
export async function buildPreview(stem: string): Promise<void> {
  const url = previewJobUrl((await getPipeline()).jobs, stem);
  if (url === null) return;
  let pending = inFlight.get(stem);
  if (!pending) {
    pending = run(
      pythonBin(),
      ["-m", EXPORT_MODULE, dataDir(), "--skill-job", url],
      { timeout: PREVIEW_TIMEOUT_MS },
    ).finally(() => inFlight.delete(stem));
    inFlight.set(stem, pending);
  }
  await pending;
}
