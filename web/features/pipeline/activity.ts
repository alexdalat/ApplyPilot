import type { ActivityDay } from "@/shared/types";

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
