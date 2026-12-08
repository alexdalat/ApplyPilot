import type { ActivityDay, Timer } from "@/shared/types";

type Count = Exclude<keyof ActivityDay, "day">;

/** Table columns in pipeline order, with their headings. */
export const ACTIVITY_COLUMNS: readonly [Count, string][] = [
  ["discovered", "Discovered"],
  ["enriched", "Enriched"],
  ["scored", "Scored"],
  ["tailored", "Tailored"],
  ["applied", "Applied"],
  ["applyFailed", "Apply failed"],
  ["needsHuman", "Needs human"],
];

export function activityTotals(days: ActivityDay[]): Record<Count, number> {
  const totals = Object.fromEntries(
    ACTIVITY_COLUMNS.map(([key]) => [key, 0]),
  ) as Record<Count, number>;
  for (const day of days)
    for (const [key] of ACTIVITY_COLUMNS) totals[key] += day[key];
  return totals;
}

// systemd ActiveState values of a unit whose process is up.
const RUNNING_STATES = new Set([
  "active",
  "activating",
  "reloading",
  "deactivating",
]);
const SUCCESS = "success";

/** One word or two for a timer's service: whether it runs now, and how its last run ended. */
export function timerStatus(timer: Timer): string {
  if (!timer.installed) return "Not installed";
  if (timer.state !== null && RUNNING_STATES.has(timer.state)) return "Running";
  if (timer.state === "failed" || timer.result !== SUCCESS)
    return `Failed: ${timer.result ?? timer.state}`;
  return "Idle";
}
