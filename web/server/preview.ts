import "server-only";
import type { JobCard } from "@/shared/types";
import { runPython } from "./python";

// `skill_dashboard.preview_stem`: "job_" plus the job id.
const PREVIEW_STEM = /^job_[0-9a-f]{16}$/;
// One skill extraction plus one judge call, each retried up to three times.
const PREVIEW_TIMEOUT_MS = 5 * 60_000;

const inFlight = new Map<string, Promise<unknown>>();

export function isPreviewStem(stem: string): boolean {
  return PREVIEW_STEM.test(stem);
}

/** The master-resume preview stem of an untailored card; null for a tailored card or one without a description. */
export function previewStem(card: JobCard): string | null {
  return card.skillStem !== null && isPreviewStem(card.skillStem)
    ? card.skillStem
    : null;
}

/** Write the master-resume skill page for an untailored card; one Python run per stem at a time. */
export async function buildPreview(card: JobCard): Promise<void> {
  const stem = previewStem(card);
  if (stem === null)
    throw new Error(`job ${card.id} has no master-resume preview`);
  let pending = inFlight.get(stem);
  if (!pending) {
    pending = runPython(["preview", `--url=${card.url}`], {
      timeoutMs: PREVIEW_TIMEOUT_MS,
    }).finally(() => inFlight.delete(stem));
    inFlight.set(stem, pending);
  }
  await pending;
}
