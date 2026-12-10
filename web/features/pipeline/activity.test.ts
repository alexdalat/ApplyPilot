import { describe, expect, it } from "vitest";
import type { ActivityDay } from "@/shared/types";
import { ACTIVITY_COLUMNS, activityTotals } from "./activity";

function day(date: string, counts: Partial<ActivityDay> = {}): ActivityDay {
  return {
    day: date,
    discovered: 0,
    enriched: 0,
    scored: 0,
    tailored: 0,
    applied: 0,
    applyFailed: 0,
    needsHuman: 0,
    ...counts,
  };
}

describe("activityTotals", () => {
  it("sums every column across the days", () => {
    const totals = activityTotals([
      day("2026-12-07", { discovered: 120, applied: 3, needsHuman: 1 }),
      day("2026-12-06", { discovered: 80, applied: 2, applyFailed: 4 }),
    ]);
    expect(totals).toEqual({
      discovered: 200,
      enriched: 0,
      scored: 0,
      tailored: 0,
      applied: 5,
      applyFailed: 4,
      needsHuman: 1,
    });
  });

  it("is all zeros with no days", () => {
    expect(Object.values(activityTotals([]))).toEqual(
      ACTIVITY_COLUMNS.map(() => 0),
    );
  });
});
