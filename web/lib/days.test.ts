import { describe, expect, it } from "vitest";
import { addDays, dayLabel, localDay, withinDays } from "./days";

describe("localDay", () => {
  it("reads the calendar date in the server's timezone", () => {
    expect(localDay(new Date(2026, 0, 5, 23, 59))).toBe("2026-01-05");
  });
});

describe("addDays", () => {
  it("crosses a month and a year boundary", () => {
    expect(addDays("2026-03-01", -1)).toBe("2026-02-28");
    expect(addDays("2025-12-31", 1)).toBe("2026-01-01");
  });

  it("rejects a value that is not a date", () => {
    expect(() => addDays("Dec 2", 1)).toThrow("Dec 2");
  });
});

describe("withinDays", () => {
  it("covers only today for a one-day window", () => {
    expect(withinDays("2026-12-07", 1, "2026-12-07")).toBe(true);
    expect(withinDays("2026-12-06", 1, "2026-12-07")).toBe(false);
  });

  it("covers today and yesterday for a two-day window", () => {
    expect(withinDays("2026-12-06", 2, "2026-12-07")).toBe(true);
    expect(withinDays("2026-12-05", 2, "2026-12-07")).toBe(false);
  });

  it("reaches back across a month boundary", () => {
    expect(withinDays("2026-11-25", 7, "2026-12-01")).toBe(true);
    expect(withinDays("2026-11-24", 7, "2026-12-01")).toBe(false);
  });
});

describe("dayLabel", () => {
  it("names today and yesterday", () => {
    expect(dayLabel("2026-12-07", "2026-12-07")).toBe("Today");
    expect(dayLabel("2026-12-06", "2026-12-07")).toBe("Yesterday");
  });

  it("names yesterday across a month boundary", () => {
    expect(dayLabel("2026-11-30", "2026-12-01")).toBe("Yesterday");
  });

  it("gives weekday, month and day for an older day this year", () => {
    expect(dayLabel("2026-12-02", "2026-12-07")).toBe("Wed Dec 2");
  });

  it("adds the year for a day in another year", () => {
    expect(dayLabel("1994-03-15", "2026-12-07")).toBe("Tue Mar 15 1994");
  });
});
