import type { JobCard } from "./types";

const MINUTE_MS = 60_000;
const HOUR_MS = 60 * MINUTE_MS;
const DAY_MS = 24 * HOUR_MS;
const MONTH_MS = 30 * DAY_MS;
const YEAR_MS = 365 * DAY_MS;

const UNITS: [number, string][] = [
  [YEAR_MS, "y"],
  [MONTH_MS, "mo"],
  [DAY_MS, "d"],
  [HOUR_MS, "h"],
  [MINUTE_MS, "m"],
];

/** Compact elapsed time such as "3d ago"; timestamps ahead of now (date-only posts in another timezone) read "just now". */
export function relativeAge(iso: string, now: Date): string {
  const time = Date.parse(iso);
  if (Number.isNaN(time)) throw new Error(`unparseable timestamp: ${iso}`);
  const elapsed = now.getTime() - time;
  for (const [size, unit] of UNITS) {
    if (elapsed >= size) return `${Math.floor(elapsed / size)}${unit} ago`;
  }
  return "just now";
}

/** "posted …" from the employer's date, else "found …" from when discovery first saw the job. */
export function jobAge(
  job: Pick<JobCard, "postedAt" | "discoveredAt">,
  now: Date,
): string | null {
  if (job.postedAt) return `posted ${relativeAge(job.postedAt, now)}`;
  if (job.discoveredAt) return `found ${relativeAge(job.discoveredAt, now)}`;
  return null;
}
