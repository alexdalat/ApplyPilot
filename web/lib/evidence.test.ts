import { describe, expect, it } from "vitest";
import fixture from "./__fixtures__/skill_job.json";
import { withEvidence } from "./evidence";
import type { Block, SkillJob, SkillResult } from "./types";

// The fixture predates the download names; they do not affect these tests.
const job = {
  ...fixture,
  resumeDownloadName: "Jane_Doe-Grist.pdf",
  coverLetterDownloadName: null,
} as SkillJob;

function skill(evidence: number[]): SkillResult {
  return {
    name: "x",
    kind: "technical",
    importance: "required",
    status: "implied",
    cls: "c0",
    sources: [],
    evidence,
    note: "",
  };
}

const block = (implied: number[]): Block => ({
  kind: "li",
  runs: [],
  right: "",
  implied,
});

describe("withEvidence", () => {
  it("adds a skill to each block it cites", () => {
    const out = withEvidence(
      [block([]), block([]), block([])],
      [skill([2]), skill([0, 2])],
    );
    expect(out.map((b) => b.implied)).toEqual([[1], [], [0, 1]]);
  });

  it("merges with skills the block already implies, without duplicates", () => {
    const out = withEvidence([block([1, 0])], [skill([0]), skill([0])]);
    expect(out[0].implied).toEqual([0, 1]);
  });

  it("leaves the fixture's implied blocks pointing at the same skills", () => {
    const out = withEvidence(job.resume, job.skills);
    expect(out.map((b) => b.implied)).toEqual(job.resume.map((b) => b.implied));
  });
});
