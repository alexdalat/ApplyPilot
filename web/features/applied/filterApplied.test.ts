import { describe, expect, it } from "vitest";
import type { JobCard } from "@/shared/types";
import { makeCard } from "@/test/fixtures";
import { APPLIED_DEFAULTS, type AppliedFilters } from "./appliedFilters";
import { appliedDay, filterApplied } from "./filterApplied";

const TODAY = "2026-12-07";

// Noon UTC is the same calendar day in every US and European timezone the host could run in.
function applied(
  title: string,
  day: string,
  overrides: Partial<JobCard> = {},
): JobCard {
  return makeCard({
    url: `https://example.com/${encodeURIComponent(title)}`,
    title,
    tab: "applied",
    stage: "applied",
    alwaysShown: true,
    markable: false,
    appliedAt: `${day}T12:00:00.000+00:00`,
    ...overrides,
  });
}

const run = (jobs: JobCard[], changes: Partial<AppliedFilters> = {}) =>
  filterApplied(jobs, { ...APPLIED_DEFAULTS, ...changes }, TODAY, 2);
const titles = (jobs: JobCard[]) => jobs.map((job) => job.title);

describe("appliedDay", () => {
  it("is the host-local date of the application", () => {
    const at = "2026-12-07T12:00:00.000+00:00";
    const local = new Date(at);
    const expected = `${local.getFullYear()}-${String(local.getMonth() + 1).padStart(2, "0")}-${String(local.getDate()).padStart(2, "0")}`;
    expect(appliedDay(applied("x", "2026-12-07"))).toBe(expected);
  });

  it("throws for an applied card with no application time", () => {
    expect(() =>
      appliedDay(applied("x", "2026-12-07", { appliedAt: null })),
    ).toThrow(/no appliedAt/);
  });
});

describe("filterApplied", () => {
  const jobs = [
    applied("Old strong", "2026-11-20", { score: 10 }),
    applied("Today weak", "2026-12-07", { score: 5 }),
    applied("Yesterday", "2026-12-06", {
      score: 8,
      stage: "track_interview",
    }),
    makeCard({ title: "Not applied", tab: "active" }),
  ];

  it("lists only applied-tab cards, most recent application first", () => {
    expect(titles(run(jobs, { page: 1 }).jobs)).toEqual([
      "Today weak",
      "Yesterday",
    ]);
    expect(titles(run(jobs, { page: 2 }).jobs)).toEqual(["Old strong"]);
    expect(run(jobs).pages).toBe(2);
  });

  it("keeps the snapshot's fit order under best fit", () => {
    expect(titles(run(jobs, { sort: "fit", page: 1 }).jobs)).toEqual([
      "Old strong",
      "Today weak",
    ]);
  });

  it("keeps only today for a one-day window", () => {
    expect(titles(run(jobs, { days: 1 }).jobs)).toEqual(["Today weak"]);
  });

  it("includes the window's first day and excludes the day before", () => {
    const edge = [
      applied("Day 7", "2026-12-01"),
      applied("Day 8", "2026-11-30"),
    ];
    expect(titles(run(edge, { days: 7 }).jobs)).toEqual(["Day 7"]);
  });

  it("counts stages among search matches and keeps the selected one at zero", () => {
    const view = run(jobs, { query: "yesterday", stage: "applied" });
    expect(view.jobs).toEqual([]);
    expect(view.stageCounts).toEqual({ applied: 0, track_interview: 1 });
  });

  it("counts every matching job per applied day, across pages", () => {
    const view = run(jobs);
    expect(view.matching).toBe(3);
    expect(Object.values(view.dayCounts).reduce((a, b) => a + b, 0)).toBe(3);
  });
});
