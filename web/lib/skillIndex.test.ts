import { describe, expect, it } from "vitest";
import {
  averageMatch,
  firstDirection,
  gapBarWidths,
  sortJobs,
} from "./skillIndex";
import type { SkillJobHeader } from "./types";

function header(
  company: string,
  matchPercent: number,
  score: number | null,
  absent: number,
): SkillJobHeader {
  return {
    stem: company,
    title: "Software Engineer",
    company,
    score,
    state: "tailored",
    url: `https://example.com/${company}`,
    matchPercent,
    total: 20,
    counts: { matched: 5, implied: 1, dropped: 2, absent },
  };
}

const JOBS = [
  header("grist", 40, 9, 6),
  header("Acme", 75, null, 1),
  header("plover", 55, 7, 3),
];
const companies = (jobs: SkillJobHeader[]) => jobs.map((j) => j.company);

describe("sortJobs", () => {
  it("sorts text columns A-Z ignoring case", () => {
    expect(
      companies(sortJobs(JOBS, "company", firstDirection("company"))),
    ).toEqual(["Acme", "grist", "plover"]);
  });

  it("sorts numeric columns high-first on the first click", () => {
    expect(companies(sortJobs(JOBS, "match", firstDirection("match")))).toEqual(
      ["Acme", "plover", "grist"],
    );
  });

  it("puts unscored jobs last when sorting by fit", () => {
    expect(companies(sortJobs(JOBS, "fit", -1))).toEqual([
      "grist",
      "plover",
      "Acme",
    ]);
  });

  it("leaves the input order untouched", () => {
    sortJobs(JOBS, "missing", 1);
    expect(companies(JOBS)).toEqual(["grist", "Acme", "plover"]);
  });
});

describe("averageMatch", () => {
  it("rounds the mean match", () => {
    expect(averageMatch(JOBS)).toBe(57);
  });

  it("is 0 with no jobs", () => {
    expect(averageMatch([])).toBe(0);
  });
});

describe("gapBarWidths", () => {
  it("scales each status against the most frequent gap", () => {
    const widths = gapBarWidths([
      { name: "Kubernetes", dropped: 1, absent: 3 },
      { name: "Go", dropped: 2, absent: 0 },
    ]);
    expect(widths).toEqual([
      { dropped: 25, absent: 75 },
      { dropped: 50, absent: 0 },
    ]);
  });
});
