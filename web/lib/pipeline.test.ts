import { describe, expect, it } from "vitest";
import { defaultFilters, type PipelineFilters } from "./filters";
import { filterPipeline, passesMinScore } from "./pipeline";
import type { JobCard } from "./types";

function job(title: string, overrides: Partial<JobCard>): JobCard {
  return {
    url: `https://example.com/job/${encodeURIComponent(title)}`,
    title,
    company: "",
    site: "linkedin",
    location: "Remote (US)",
    salary: "",
    score: null,
    stage: "enriched",
    tab: "active",
    alwaysShown: false,
    keywords: "",
    reasoning: "",
    preview: "",
    applicationUrl: "",
    skillStem: null,
    coverLetter: null,
    postedAt: null,
    discoveredAt: null,
    ...overrides,
  };
}

const JOBS: JobCard[] = [
  job("Backend Engineer", { score: 9, stage: "scored_high", company: "Grist" }),
  job("Ready to apply", { score: 3, stage: "cover_ready", alwaysShown: true }),
  job("Data Engineer", {
    score: 8,
    stage: "scored_high",
    company: "Plover",
    location: "Seattle, WA",
  }),
  job("Fresh listing", { score: null, stage: "enriched" }),
  job("Weak fit", { score: 4, stage: "scored", tab: "archive" }),
  job("Offer", {
    score: 6,
    stage: "track_offer",
    tab: "tracking",
    alwaysShown: true,
  }),
];

const filters = (changes: Partial<PipelineFilters>) => ({
  ...defaultFilters(0),
  ...changes,
});
const titles = (jobs: JobCard[]) => jobs.map((j) => j.title);

describe("passesMinScore", () => {
  it("lets everything through at 0", () => {
    expect(passesMinScore(job("x", { score: null }), 0)).toBe(true);
  });

  it("drops unscored jobs once a minimum is set", () => {
    expect(passesMinScore(job("x", { score: null }), 1)).toBe(false);
  });

  it("includes a score equal to the minimum", () => {
    expect(passesMinScore(job("x", { score: 7 }), 7)).toBe(true);
    expect(passesMinScore(job("x", { score: 6 }), 7)).toBe(false);
  });

  it("keeps jobs past scoring regardless of score", () => {
    expect(passesMinScore(job("x", { score: 1, alwaysShown: true }), 9)).toBe(
      true,
    );
  });
});

describe("filterPipeline", () => {
  it("lists the selected tab in snapshot order", () => {
    const view = filterPipeline(JOBS, filters({}));
    expect(titles(view.jobs)).toEqual([
      "Backend Engineer",
      "Ready to apply",
      "Data Engineer",
      "Fresh listing",
    ]);
    expect(view.tabCounts).toEqual({
      active: 4,
      archive: 1,
      applied: 0,
      tracking: 1,
    });
  });

  it("counts what the min score hides and leaves it out of the tab counts", () => {
    const view = filterPipeline(JOBS, filters({ minScore: 8 }));
    expect(titles(view.jobs)).toEqual([
      "Backend Engineer",
      "Ready to apply",
      "Data Engineer",
    ]);
    expect(view.omitted).toBe(2);
    expect(view.tabCounts).toEqual({
      active: 3,
      archive: 0,
      applied: 0,
      tracking: 1,
    });
  });

  it("counts stages within the tab before the stage filter applies", () => {
    const view = filterPipeline(JOBS, filters({ stage: "cover_ready" }));
    expect(titles(view.jobs)).toEqual(["Ready to apply"]);
    expect(view.stageCounts).toEqual({
      scored_high: 2,
      cover_ready: 1,
      enriched: 1,
    });
  });

  it("searches title, company and location case-insensitively", () => {
    expect(
      titles(filterPipeline(JOBS, filters({ query: "grist" })).jobs),
    ).toEqual(["Backend Engineer"]);
    expect(
      titles(filterPipeline(JOBS, filters({ query: "SEATTLE" })).jobs),
    ).toEqual(["Data Engineer"]);
    expect(filterPipeline(JOBS, filters({ query: "nowhere" })).matching).toBe(
      0,
    );
  });

  it("pages through the matches", () => {
    const second = filterPipeline(JOBS, filters({ page: 2 }), 3);
    expect(titles(second.jobs)).toEqual(["Fresh listing"]);
    expect(second.matching).toBe(4);
    expect(second.pages).toBe(2);
  });

  it("reports one page when nothing matches", () => {
    expect(filterPipeline([], filters({})).pages).toBe(1);
  });
});
