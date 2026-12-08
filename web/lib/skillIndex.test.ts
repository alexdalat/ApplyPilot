import { describe, expect, it } from "vitest";
import type { GapRank, SkillJobHeader } from "@/shared/types";
import {
  averageMatch,
  firstDirection,
  gapBarWidths,
  gapsByKind,
  sortJobs,
  variantsTitle,
} from "./skillIndex";

function header(
  company: string,
  matchPercent: number,
  score: number | null,
  absent: number,
): SkillJobHeader {
  return {
    id: "0123456789abcdef",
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

function gap(
  name: string,
  kind: GapRank["kind"],
  dropped: number,
  absent: number,
  variants: string[] = [name],
): GapRank {
  return { name, kind, dropped, absent, required: 1, variants };
}

describe("gapBarWidths", () => {
  it("scales each status against the most frequent gap", () => {
    const widths = gapBarWidths([
      gap("Kubernetes", "technical", 1, 3),
      gap("Go", "technical", 2, 0),
    ]);
    expect(widths).toEqual([
      { dropped: 25, absent: 75 },
      { dropped: 50, absent: 0 },
    ]);
  });
});

describe("gapsByKind", () => {
  it("splits by kind and keeps each kind's order", () => {
    const grouped = gapsByKind([
      gap("Go", "technical", 2, 0),
      gap("Mentoring", "soft", 1, 1),
      gap("Rust", "technical", 1, 0),
    ]);
    expect(grouped.technical.map((g) => g.name)).toEqual(["Go", "Rust"]);
    expect(grouped.soft.map((g) => g.name)).toEqual(["Mentoring"]);
  });

  it("returns empty lists when a kind has no gaps", () => {
    expect(gapsByKind([])).toEqual({ technical: [], soft: [] });
  });

  it("throws on an unknown kind", () => {
    const bad = gap("Go", "technical", 1, 0);
    expect(() => gapsByKind([{ ...bad, kind: "other" as never }])).toThrow(
      /unknown kind/,
    );
  });
});

describe("variantsTitle", () => {
  it("lists merged names", () => {
    expect(
      variantsTitle(gap("CI/CD", "technical", 1, 0, ["CI/CD", "CI", "CD"])),
    ).toBe("CI/CD, CI, CD");
  });

  it("is empty for a single name", () => {
    expect(variantsTitle(gap("Go", "technical", 1, 0))).toBe("");
  });
});
