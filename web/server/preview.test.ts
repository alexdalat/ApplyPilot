import { chmod, mkdtemp, readFile, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { makeCard } from "@/test/fixtures";
import { buildPreview, isPreviewStem, previewStem } from "./preview";

const PREVIEW = "job_0123456789abcdef";
const TAILORED = "Jane_Doe_Software_Engineer_c2db09a6";
const URL = "https://example.com/job/untailored?a=1&b=$(touch pwned)";
// Records its arguments one per line, standing in for `python -m applypilot.dashboard`.
const STUB = '#!/bin/sh\nprintf "%s\\n" "$@" > "$3/args.txt"\n';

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

describe("previewStem", () => {
  it("is the card's stem for an untailored job", () => {
    expect(previewStem(makeCard({ skillStem: PREVIEW }))).toBe(PREVIEW);
  });

  it("is null for a tailored job's page", () => {
    expect(previewStem(makeCard({ skillStem: TAILORED }))).toBeNull();
  });

  it("is null for a card with no skill page", () => {
    expect(previewStem(makeCard({ skillStem: null }))).toBeNull();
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
  });

  afterEach(() => {
    delete process.env.APPLYPILOT_WEB_DATA;
    delete process.env.APPLYPILOT_PYTHON;
  });

  it("runs the preview command with the job's url as one argument", async () => {
    await buildPreview(makeCard({ url: URL, skillStem: PREVIEW }));

    const args = (await readFile(path.join(dir, "args.txt"), "utf-8")).split(
      "\n",
    );
    expect(args.slice(0, 5)).toEqual([
      "-m",
      "applypilot.dashboard",
      dir,
      "preview",
      `--url=${URL}`,
    ]);
  });

  it("refuses a tailored job, whose page only a refresh writes", async () => {
    await expect(
      buildPreview(makeCard({ url: URL, skillStem: TAILORED })),
    ).rejects.toThrow("no master-resume preview");
  });
});
