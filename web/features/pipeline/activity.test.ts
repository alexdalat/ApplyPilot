import { describe, expect, it } from "vitest";
import type { ActivityDay, Timer } from "@/shared/types";
import { ACTIVITY_COLUMNS, activityTotals, timerStatus } from "./activity";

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

function timer(overrides: Partial<Timer> = {}): Timer {
  return {
    unit: "applypilot-daily",
    label: "Daily tailor and apply",
    installed: true,
    state: "inactive",
    result: "success",
    lastAt: "2026-12-07T14:12:00.000+00:00",
    nextAt: "2026-12-08T14:00:00.000+00:00",
    ...overrides,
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

describe("timerStatus", () => {
  it("says a unit that is not installed is not installed", () => {
    expect(
      timerStatus(timer({ installed: false, state: null, result: null })),
    ).toBe("Not installed");
  });

  it("reads a oneshot that is starting as running", () => {
    expect(timerStatus(timer({ state: "activating" }))).toBe("Running");
  });

  it("reads an inactive unit whose last run succeeded as idle", () => {
    expect(timerStatus(timer())).toBe("Idle");
  });

  it("names the result of a failed last run", () => {
    expect(timerStatus(timer({ state: "failed", result: "exit-code" }))).toBe(
      "Failed: exit-code",
    );
  });

  it("names a non-success result even when the unit reads inactive", () => {
    expect(timerStatus(timer({ result: "timeout" }))).toBe("Failed: timeout");
  });
});
