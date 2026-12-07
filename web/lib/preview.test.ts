import { chmod, mkdtemp, readFile, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { buildPreview, isPreviewStem, previewJobUrl } from "./preview";
import type { JobCard } from "./types";

const PREVIEW = "job_0123456789abcdef";
const TAILORED = "Jane_Doe_Software_Engineer_c2db09a6";
const URL = "https://example.com/job/untailored?a=1&b=$(touch pwned)";
// Records its arguments one per line, standing in for the Python export.
const STUB = '#!/bin/sh\nprintf "%s\\n" "$@" > "$3/args.txt"\n';

function card(url: string, skillStem: string | null): JobCard {
  return {
    url,
    title: "Software Engineer",
    company: "Grist",
    site: "",
    location: "",
    salary: "",
    score: 8,
    stage: "scored_high",
    tab: "active",
    alwaysShown: false,
    keywords: "",
    reasoning: "",
    preview: "",
    applicationUrl: "",
    skillStem,
    coverLetter: null,
    postedAt: null,
    discoveredAt: null,
    announcedOn: "2026-11-29",
  };
}

describe("isPreviewStem", () => {
  it("accepts the prefix plus 16 hex digits", () => {
    expect(isPreviewStem(PREVIEW)).toBe(true);
  });

  it.each([
    TAILORED,
    "job_0123",
    "job_0123456789abcdeg",
    "job_0123456789abcdef/../x",
  ])("rejects %s", (stem) => {
    expect(isPreviewStem(stem)).toBe(false);
  });
});

describe("previewJobUrl", () => {
  const jobs = [card("https://a", TAILORED), card(URL, PREVIEW)];

  it("finds the job whose card links to the stem", () => {
    expect(previewJobUrl(jobs, PREVIEW)).toBe(URL);
  });

  it("returns null for a stem no card links to", () => {
    expect(previewJobUrl(jobs, "job_ffffffffffffffff")).toBeNull();
  });

  it("returns null for a tailored stem", () => {
    expect(previewJobUrl(jobs, TAILORED)).toBeNull();
  });
});

describe("buildPreview", () => {
  let dir: string;

  beforeEach(async () => {
    dir = await mkdtemp(path.join(tmpdir(), "web-preview-"));
    const stub = path.join(dir, "python");
    await writeFile(stub, STUB);
    await chmod(stub, 0o755);
    process.env.APPLYPILOT_WEB_DATA = dir;
    process.env.APPLYPILOT_PYTHON = stub;
    await writeFile(
      path.join(dir, "pipeline.json"),
      JSON.stringify({ jobs: [card(URL, PREVIEW)] }),
    );
  });

  afterEach(() => {
    delete process.env.APPLYPILOT_WEB_DATA;
    delete process.env.APPLYPILOT_PYTHON;
  });

  it("runs the export for the job's url as a single argument", async () => {
    await buildPreview(PREVIEW);

    const args = (await readFile(path.join(dir, "args.txt"), "utf-8")).split(
      "\n",
    );
    expect(args.slice(0, 5)).toEqual([
      "-m",
      "applypilot.web_export",
      dir,
      "--skill-job",
      URL,
    ]);
  });

  it("does not run the export for a stem missing from the snapshot", async () => {
    await buildPreview("job_ffffffffffffffff");

    await expect(readFile(path.join(dir, "args.txt"))).rejects.toThrow(
      "ENOENT",
    );
  });
});
