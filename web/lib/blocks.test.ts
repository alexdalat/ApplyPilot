import { describe, expect, it } from "vitest";
import fixture from "./__fixtures__/skill_job.json";
import { groupBlocks } from "./blocks";
import type { SkillJob } from "./types";

// The fixture predates the download names; they do not affect these tests.
const job = {
  ...fixture,
  resumeDownloadName: "Jane_Doe-Grist.pdf",
  coverLetterDownloadName: null,
} as SkillJob;

describe("groupBlocks", () => {
  it("keeps every block, in order", () => {
    const flat = groupBlocks(job.resume).flatMap((g) =>
      g.list ? g.items : [g.block],
    );
    expect(flat).toEqual(job.resume);
  });

  it("wraps each run of consecutive bullets in one list", () => {
    const groups = groupBlocks(job.resume);
    const kinds = job.resume.map((b) => b.kind);
    const bulletRuns = kinds.filter(
      (kind, i) => kind === "li" && kinds[i - 1] !== "li",
    ).length;
    expect(groups.filter((g) => g.list)).toHaveLength(bulletRuns);
    expect(bulletRuns).toBeGreaterThan(1);
  });

  it("never puts two lists side by side", () => {
    const groups = groupBlocks(job.jd);
    expect(groups.some((g, i) => g.list && groups[i + 1]?.list)).toBe(false);
  });

  it("returns nothing for no blocks", () => {
    expect(groupBlocks([])).toEqual([]);
  });
});
