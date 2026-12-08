import { describe, expect, it } from "vitest";
import type { JobCard } from "@/shared/types";
import { makeCard } from "@/test/fixtures";
import { filterJobs, passesMinScore } from "./filterJobs";
import { defaultFilters, type JobFilters } from "./filters";

function job(title: string, overrides: Partial<JobCard>): JobCard {
  return makeCard({
    url: `https://example.com/job/${encodeURIComponent(title)}`,
    title,
    company: "",
    site: "linkedin",
    score: null,
    stage: "enriched",
    ...overrides,
  });
}

const JOBS: JobCard[] = [
  job("Backend Engineer", { score: 9, stage: "scored_high", company: "Grist" }),
  job("Ready to apply", { score: 3, stage: "cover_ready", alwaysShown: true }),
  job("Data Engineer", {
    score: 8,
    stage: "scored_high",
    company: "Plover",
    location: "Seattle, WA",
    keywords: "Kafka, Spark",
  }),
  job("Fresh listing", { score: null, stage: "enriched", site: "greenhouse" }),
  job("Weak fit", { score: 4, stage: "scored", tab: "archive" }),
  job("Offer", {
    score: 6,
    stage: "track_offer",
    tab: "applied",
    alwaysShown: true,
  }),
];

const TODAY = "2026-12-07";
// Snapshot order unless a test asks for newest first.
const filters = (changes: Partial<JobFilters>): JobFilters => ({
  ...defaultFilters(0),
  sort: "fit",
  ...changes,
});
const run = (
  jobs: JobCard[],
  changes: Partial<JobFilters>,
  pageSize?: number,
) => filterJobs(jobs, filters(changes), TODAY, pageSize);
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

describe("filterJobs", () => {
  it("lists the selected tab in snapshot order", () => {
    const view = run(JOBS, {});
    expect(titles(view.jobs)).toEqual([
      "Backend Engineer",
      "Ready to apply",
      "Data Engineer",
      "Fresh listing",
    ]);
    expect(view.tabCounts).toEqual({ active: 4, archive: 1 });
  });

  it("counts what the min score hides and leaves it out of the tab counts", () => {
    const view = run(JOBS, { minScore: 8 });
    expect(titles(view.jobs)).toEqual([
      "Backend Engineer",
      "Ready to apply",
      "Data Engineer",
    ]);
    expect(view.omitted).toBe(2);
    expect(view.tabCounts).toEqual({ active: 3, archive: 0 });
  });

  it("counts stages within the tab before the stage filter applies", () => {
    const view = run(JOBS, { stage: "cover_ready" });
    expect(titles(view.jobs)).toEqual(["Ready to apply"]);
    expect(view.stageCounts).toEqual({
      scored_high: 2,
      cover_ready: 1,
      enriched: 1,
    });
  });

  it("counts the selected stage as zero when the other filters leave none of it", () => {
    const view = run(JOBS, { stage: "cover_ready", query: "grist" });
    expect(view.jobs).toEqual([]);
    expect(view.stageCounts).toEqual({ scored_high: 1, cover_ready: 0 });
  });

  it("searches title, company, site, location and keywords case-insensitively", () => {
    expect(titles(run(JOBS, { query: "grist" }).jobs)).toEqual([
      "Backend Engineer",
    ]);
    expect(titles(run(JOBS, { query: "SEATTLE" }).jobs)).toEqual([
      "Data Engineer",
    ]);
    expect(titles(run(JOBS, { query: "GreenHouse" }).jobs)).toEqual([
      "Fresh listing",
    ]);
    expect(titles(run(JOBS, { query: "kafka" }).jobs)).toEqual([
      "Data Engineer",
    ]);
    expect(run(JOBS, { query: "nowhere" }).matching).toBe(0);
  });

  it("counts only search matches on every tab and stage", () => {
    const jobs = [
      job("Rust developer", { score: 9, stage: "scored_high" }),
      job("Go developer", { score: 9, stage: "scored_high" }),
      job("Rust intern", { score: 3, stage: "scored", tab: "archive" }),
      job("Rust lead", {
        score: 2,
        stage: "needs_human",
        alwaysShown: true,
      }),
      job("Platform engineer", {
        score: 8,
        stage: "manual_only",
        keywords: "Rust, Tokio",
      }),
    ];
    const view = run(jobs, { query: "rust" });
    expect(view.tabCounts).toEqual({ active: 3, archive: 1 });
    expect(view.stageCounts).toEqual({
      scored_high: 1,
      needs_human: 1,
      manual_only: 1,
    });
  });

  it("pages through the matches", () => {
    const second = run(JOBS, { page: 2 }, 3);
    expect(titles(second.jobs)).toEqual(["Fresh listing"]);
    expect(second.matching).toBe(4);
    expect(second.pages).toBe(2);
  });

  it("leaves applied jobs out of the list and the tab counts", () => {
    const view = run(JOBS, { query: "offer" });
    expect(view.jobs).toEqual([]);
    expect(view.tabCounts).toEqual({ active: 0, archive: 0 });
  });

  it("reports one page when nothing matches", () => {
    expect(run([], {}).pages).toBe(1);
  });
});

describe("filterJobs newest first", () => {
  const newest = (
    jobs: JobCard[],
    changes: Partial<JobFilters> = {},
    pageSize?: number,
  ) => run(jobs, { sort: "newest", ...changes }, pageSize);

  it("orders by announced day, then score with unscored last, then snapshot order", () => {
    const jobs = [
      job("Old strong", { announcedOn: "2026-12-01", score: 10 }),
      job("New unscored", { announcedOn: "2026-12-07", score: null }),
      job("New weak", { announcedOn: "2026-12-07", score: 5 }),
      job("New strong A", { announcedOn: "2026-12-07", score: 9 }),
      job("New strong B", { announcedOn: "2026-12-07", score: 9 }),
      job("Middle", { announcedOn: "2026-12-05", score: 6 }),
    ];
    expect(titles(newest(jobs).jobs)).toEqual([
      "New strong A",
      "New strong B",
      "New weak",
      "New unscored",
      "Middle",
      "Old strong",
    ]);
  });

  it("leaves the snapshot order alone under best fit", () => {
    const jobs = [
      job("Old", { announcedOn: "2026-11-01" }),
      job("New", { announcedOn: "2026-12-07" }),
    ];
    expect(titles(run(jobs, { sort: "fit" }).jobs)).toEqual(["Old", "New"]);
  });

  it("counts each day's matches across every page", () => {
    const jobs = [
      job("A", { announcedOn: "2026-12-07" }),
      job("B", { announcedOn: "2026-12-07" }),
      job("C", { announcedOn: "2026-12-07" }),
      job("D", { announcedOn: "2026-12-06" }),
      job("E", { announcedOn: "2026-12-06", stage: "scored_high" }),
    ];
    const second = newest(jobs, { page: 2, stage: "enriched" }, 2);
    expect(titles(second.jobs)).toEqual(["C", "D"]);
    expect(second.dayCounts).toEqual({ "2026-12-07": 3, "2026-12-06": 1 });
  });
});

describe("filterJobs posted window", () => {
  const jobs = [
    job("Today", { announcedOn: "2026-12-07", score: 9 }),
    job("Yesterday", { announcedOn: "2026-12-06", score: 9 }),
    job("Two days ago", { announcedOn: "2026-12-05", score: 9 }),
    job("Old needs human", {
      announcedOn: "2026-11-01",
      score: 2,
      stage: "needs_human",
      alwaysShown: true,
    }),
  ];

  it("keeps only today for one day", () => {
    expect(titles(run(jobs, { days: 1 }).jobs)).toEqual(["Today"]);
  });

  it("keeps today and yesterday for two days", () => {
    expect(titles(run(jobs, { days: 2 }).jobs)).toEqual(["Today", "Yesterday"]);
  });

  it("applies to jobs the score gate always shows", () => {
    const view = run(jobs, { days: 7, minScore: 8, stage: "needs_human" });
    expect(view.jobs).toEqual([]);
    expect(view.stageCounts.needs_human).toBe(0);
  });

  it("shapes the tab counts", () => {
    expect(run(jobs, { days: 2 }).tabCounts).toEqual({ active: 2, archive: 0 });
  });
});

describe("filterJobs resume ready", () => {
  const RESUME = {
    file: "Alex_Dalat_Engineer_abc.pdf",
    download: "A_D-Grist.pdf",
  };
  const jobs = [
    job("Rust tailored", { score: 9, stage: "tailored", resume: RESUME }),
    job("Go tailored", { score: 9, stage: "cover_ready", resume: RESUME }),
    job("Rust untailored", { score: 9, stage: "scored_high" }),
    job("Rust archived", {
      score: 3,
      stage: "scored",
      tab: "archive",
      resume: RESUME,
    }),
  ];

  it("keeps only cards with a resume", () => {
    expect(titles(run(jobs, { resumeReady: true }).jobs)).toEqual([
      "Rust tailored",
      "Go tailored",
    ]);
  });

  it("counts resume-ready jobs of the tab whether or not the chip is on", () => {
    expect(run(jobs, {}).resumeReady).toBe(2);
    expect(run(jobs, { resumeReady: true }).resumeReady).toBe(2);
  });

  it("counts only search matches", () => {
    expect(run(jobs, { query: "rust" }).resumeReady).toBe(1);
  });

  it("counts stages among resume-ready jobs while the chip is on", () => {
    expect(run(jobs, { resumeReady: true }).stageCounts).toEqual({
      tailored: 1,
      cover_ready: 1,
    });
  });

  it("leaves the tab counts alone", () => {
    expect(run(jobs, { resumeReady: true }).tabCounts).toEqual({
      active: 3,
      archive: 1,
    });
  });
});
