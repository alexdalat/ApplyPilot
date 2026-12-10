import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { addDays, localDay } from "@/shared/days";
import type { Stats, TimerView } from "@/shared/types";
import {
  attemptLabel,
  between,
  calendarGrid,
  conversionShares,
  duration,
  resultLabel,
  statusLines,
  weekLine,
  weekSegments,
} from "./stats";

const MINUTE_MS = 60_000;
const HOUR_MS = 60 * MINUTE_MS;
let savedTz: string | undefined;

beforeAll(() => {
  savedTz = process.env.TZ;
  process.env.TZ = "America/New_York";
});

afterAll(() => {
  process.env.TZ = savedTz;
});

function timer(overrides: Partial<TimerView> = {}): TimerView {
  return {
    unit: "applypilot-daily",
    label: "Daily tailor and apply",
    installed: true,
    enabled: true,
    nextAt: "2026-12-11T17:00:00+00:00",
    window: null,
    running: null,
    last: null,
    recent: [],
    ...overrides,
  };
}

describe("statusLines", () => {
  it("says a unit that is not installed is not installed", () => {
    expect(statusLines(timer({ installed: false, enabled: false }))).toEqual([
      "Not installed",
    ]);
  });

  it("names the running step and when the run started", () => {
    const running = {
      since: "2026-12-09T19:05:08+00:00",
      step: 2,
      steps: 2,
      label: "Apply",
    };
    expect(statusLines(timer({ running }))).toEqual([
      "Running: Apply (2 of 2) since Wed 2:05 PM",
    ]);
  });

  it("reads a stopped timer as off", () => {
    expect(statusLines(timer({ enabled: false, nextAt: null }))).toEqual([
      "Off",
    ]);
  });

  it("gives the next run of a fixed-time timer", () => {
    expect(statusLines(timer())).toEqual(["Next Fri 12:00 PM"]);
  });

  it("adds the window a randomized timer fires in", () => {
    const window = {
      start: "2026-12-11T14:00:00+00:00",
      end: "2026-12-11T22:00:00+00:00",
    };
    expect(statusLines(timer({ window }))).toEqual([
      "Next Fri 12:00 PM",
      "Window 9:00 AM–5:00 PM",
    ]);
  });
});

describe("duration", () => {
  it("counts seconds under a minute", () => {
    expect(duration(59_000)).toBe("59 s");
  });

  it("counts hours and minutes past an hour", () => {
    expect(duration(63 * MINUTE_MS)).toBe("1 h 3 m");
    expect(duration(22 * HOUR_MS)).toBe("22 h 0 m");
  });

  it("counts a running step up to now", () => {
    const now = new Date("2026-12-10T23:30:00Z");
    expect(between("2026-12-10T23:08:00+00:00", null, now)).toBe("22 m");
  });
});

describe("resultLabel", () => {
  it("names systemd's results in words", () => {
    expect(
      ["success", "timeout", "exit-code", "signal"].map(resultLabel),
    ).toEqual(["Succeeded", "Timed out", "Failed", "Killed"]);
  });

  it("passes an unknown result through", () => {
    expect(resultLabel("start-limit-hit")).toBe("start-limit-hit");
  });
});

function days(today: string): Stats["days"] {
  return Array.from({ length: 35 }, (_, i) => ({
    day: addDays(today, -i),
    auto: i === 0 ? 3 : 0,
    hand: 0,
  }));
}

describe("calendarGrid", () => {
  const today = "2026-12-10";

  it("lays out five Monday-first weeks ending with today's", () => {
    const grid = calendarGrid(days(today), today);
    expect(grid).toHaveLength(35);
    expect(grid[0].day).toBe("2026-11-09");
    expect(grid.findIndex((cell) => cell.day === today)).toBe(4 * 7 + 3);
  });

  it("leaves the days after today blank", () => {
    const lastThree = calendarGrid(days(today), today).slice(-3);
    expect(lastThree.map((cell) => cell.counts)).toEqual([null, null, null]);
  });

  it("throws when a day in the grid is missing from the data", () => {
    expect(() => calendarGrid(days(today).slice(0, 20), today)).toThrow(
      "stats.json has no count for 2026-11-09",
    );
  });

  it("puts a late-evening count on the server's calendar day", () => {
    const serverToday = localDay(new Date("2026-12-11T03:00:00Z"));
    const grid = calendarGrid(days(serverToday), serverToday);
    expect(grid[4 * 7 + 3].counts).toEqual({
      day: "2026-12-10",
      auto: 3,
      hand: 0,
    });
  });
});

const LEGEND: Stats["outcomes"] = [
  { key: "track_offer", label: "Offer", color: "#14b8a6" },
  { key: "track_interview", label: "Interview", color: "#a855f7" },
  { key: "track_rejection", label: "Rejected", color: "#ef4444" },
  { key: "track_follow_up", label: "Follow-Up", color: "#f59e0b" },
  { key: "track_confirmation", label: "Confirmation", color: "#10b981" },
  { key: "track_ghosted", label: "Ghosted", color: "#64748b" },
  { key: "applied", label: "No email", color: "#94a3b8" },
];

function week(
  outcomes: Partial<Stats["weeks"][number]["outcomes"]>,
): Stats["weeks"][number] {
  const full = {
    track_offer: 0,
    track_interview: 0,
    track_rejection: 0,
    track_follow_up: 0,
    track_confirmation: 0,
    track_ghosted: 0,
    applied: 0,
    ...outcomes,
  };
  const applied = Object.values(full).reduce((n, count) => n + count, 0);
  return { week: "2026-12-07", applied, outcomes: full };
}

describe("weekSegments", () => {
  it("gives widths that sum to the whole bar", () => {
    const segments = weekSegments(
      week({ track_interview: 1, track_rejection: 1, applied: 1 }),
      LEGEND,
    );
    const total = segments.reduce((n, segment) => n + segment.percent, 0);
    expect(total).toBeCloseTo(100);
  });

  it("gives an outcome with no application no segment", () => {
    const segments = weekSegments(
      week({ track_confirmation: 14, applied: 35 }),
      LEGEND,
    );
    expect(segments.map((segment) => segment.key)).toEqual([
      "track_confirmation",
      "applied",
    ]);
  });
});

describe("weekLine", () => {
  it("rounds the reply share and counts interviews", () => {
    expect(
      weekLine(week({ track_interview: 1, track_rejection: 12, applied: 36 })),
    ).toBe("49 applied · 13 replied (27%) · 1 interview");
  });

  it("gives no share for a week with no application", () => {
    expect(weekLine(week({}))).toBe("0 applied · 0 replied");
  });
});

describe("conversionShares", () => {
  it("gives each step's share of the one before, and a dash after a zero", () => {
    const steps = [
      { label: "Found", count: 200 },
      { label: "Fit", count: 50 },
      { label: "Replied", count: 0 },
      { label: "Interview", count: 0 },
    ];
    expect(conversionShares(steps)).toEqual([null, "25%", "0%", "–"]);
  });
});

describe("attemptLabel", () => {
  it("names the state and the cause in words", () => {
    expect(
      attemptLabel({ state: "needs_human", cause: "login_required", count: 9 }),
    ).toBe("Needs human: login required");
  });

  it("names an application by its state alone", () => {
    expect(attemptLabel({ state: "applied", cause: null, count: 110 })).toBe(
      "Applied",
    );
  });
});
