import { chmod, mkdtemp, readFile, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { JobDetail } from "@/shared/types";
import { getJobDetail, parseDetailOutput } from "./detail";

const URL = "https://example.com/job/1";
const DETAIL: JobDetail = {
  url: URL,
  description: "Build pipelines.",
  timeline: [{ label: "Discovered", at: "2026-12-01T10:00:00.000+00:00" }],
  apply: {
    status: null,
    attempts: 0,
    error: null,
    needsHumanReason: null,
    durationMs: null,
  },
  tracking: {
    status: null,
    lastEmailAt: null,
    nextAction: null,
    nextActionDue: null,
  },
  emails: [
    {
      at: "2026-12-08T14:34:16+00:00",
      kind: "interview",
      subject: "Schedule your interview",
      sender: "recruiter@example.com",
    },
  ],
};

describe("parseDetailOutput", () => {
  it("reads the last stdout line", () => {
    const stdout = `warning: slow import\n${JSON.stringify(DETAIL)}\n`;
    expect(parseDetailOutput(stdout, URL)).toEqual(DETAIL);
  });

  it("throws on a last line that is not JSON", () => {
    expect(() => parseDetailOutput("done\n", URL)).toThrow(
      "Unexpected detail output: done",
    );
  });

  it("throws on JSON that is not a job detail", () => {
    expect(() => parseDetailOutput('{"url":"x"}', "x")).toThrow(
      "Unexpected detail output",
    );
  });

  it("throws on a detail with no email list", () => {
    const { emails: _emails, ...withoutEmails } = DETAIL;
    expect(() => parseDetailOutput(JSON.stringify(withoutEmails), URL)).toThrow(
      "Unexpected detail output",
    );
  });

  it("throws on the detail of another job", () => {
    expect(() =>
      parseDetailOutput(JSON.stringify(DETAIL), "https://example.com/job/2"),
    ).toThrow("Unexpected detail output");
  });
});

describe("getJobDetail", () => {
  let dir: string;
  // Counts its calls, then prints the detail of the url it was given, or fails as an unknown job.
  const STUB = `#!/usr/bin/env node
const fs = require("node:fs");
const dir = process.argv[4];
fs.appendFileSync(dir + "/calls.txt", process.argv.slice(5).join(" ") + "\\n");
const url = process.argv[6].slice("--url=".length);
if (url.endsWith("/missing")) {
  console.error("LookupError: no job with url " + url);
  process.exit(1);
}
const detail = JSON.parse(fs.readFileSync(dir + "/detail.json", "utf-8"));
console.log(JSON.stringify({ ...detail, url }));
`;

  beforeEach(async () => {
    dir = await mkdtemp(path.join(tmpdir(), "web-detail-"));
    const python = path.join(dir, "python");
    await writeFile(python, STUB);
    await chmod(python, 0o755);
    await writeFile(path.join(dir, "detail.json"), JSON.stringify(DETAIL));
    await writeFile(path.join(dir, "pipeline.json"), "{}");
    process.env.APPLYPILOT_WEB_DATA = dir;
    process.env.APPLYPILOT_PYTHON = python;
  });

  afterEach(() => {
    delete process.env.APPLYPILOT_WEB_DATA;
    delete process.env.APPLYPILOT_PYTHON;
  });

  it("asks Python once per job and snapshot", async () => {
    const [first, second] = await Promise.all([
      getJobDetail(URL),
      getJobDetail(URL),
    ]);
    await getJobDetail(URL);

    expect(first).toEqual(DETAIL);
    expect(second).toEqual(DETAIL);
    expect(await readFile(path.join(dir, "calls.txt"), "utf-8")).toBe(
      `detail --url=${URL}\n`,
    );
  });

  it("rejects with Python's last stderr line for an unknown job", async () => {
    await expect(
      getJobDetail("https://example.com/job/missing"),
    ).rejects.toThrow(
      "LookupError: no job with url https://example.com/job/missing",
    );
  });
});
