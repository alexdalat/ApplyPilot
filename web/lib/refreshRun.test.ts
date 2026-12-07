import { chmod, mkdtemp, readFile, utimes, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { RefreshStatus } from "./refresh";
import { refreshStatus, startRefresh } from "./refreshRun";

const OLD_SNAPSHOT_S = 1_700_000_000;
// Stands in for `python -m applypilot.web_export <dir>`: records the run, then rewrites the job list.
const EXPORT_STUB = `#!/usr/bin/env node
const fs = require("node:fs");
const dir = process.argv[4];
fs.appendFileSync(dir + "/runs.txt", "run\\n");
setTimeout(() => fs.writeFileSync(dir + "/pipeline.json", "{}"), 150);
`;
const FAILING_STUB = `#!/usr/bin/env node
console.error("Traceback (most recent call last):");
console.error("FileNotFoundError: master resume not found");
process.exit(1);
`;

let dir: string;

async function stub(body: string): Promise<void> {
  const file = path.join(dir, "python");
  await writeFile(file, body);
  await chmod(file, 0o755);
  process.env.APPLYPILOT_PYTHON = file;
}

async function finished(): Promise<RefreshStatus> {
  for (;;) {
    const status = await refreshStatus();
    if (!status.running) return status;
    await new Promise((resolve) => setTimeout(resolve, 20));
  }
}

beforeEach(async () => {
  dir = await mkdtemp(path.join(tmpdir(), "web-refresh-"));
  process.env.APPLYPILOT_WEB_DATA = dir;
  const snapshot = path.join(dir, "pipeline.json");
  await writeFile(snapshot, "{}");
  await utimes(snapshot, OLD_SNAPSHOT_S, OLD_SNAPSHOT_S);
});

afterEach(async () => {
  await finished();
  delete process.env.APPLYPILOT_WEB_DATA;
  delete process.env.APPLYPILOT_PYTHON;
});

describe("startRefresh", () => {
  it("reports no run and the snapshot's write time before any refresh", async () => {
    expect(await refreshStatus()).toEqual({
      running: false,
      failed: null,
      snapshotAt: OLD_SNAPSHOT_S * 1000,
    });
  });

  it("is running until the export exits, then reports the rewritten snapshot", async () => {
    await stub(EXPORT_STUB);

    startRefresh();

    expect((await refreshStatus()).running).toBe(true);
    const done = await finished();
    expect(done.failed).toBeNull();
    expect(done.snapshotAt).toBeGreaterThan(OLD_SNAPSHOT_S * 1000);
  });

  it("starts no second export while one is running", async () => {
    await stub(EXPORT_STUB);

    startRefresh();
    startRefresh();
    await finished();

    expect(await readFile(path.join(dir, "runs.txt"), "utf-8")).toBe("run\n");
  });

  it("reports the last stderr line of an export that failed", async () => {
    await stub(FAILING_STUB);

    startRefresh();

    expect((await finished()).failed).toBe(
      "FileNotFoundError: master resume not found",
    );
  });

  it("clears the failure once a later export succeeds", async () => {
    await stub(FAILING_STUB);
    startRefresh();
    await finished();
    await stub(EXPORT_STUB);

    startRefresh();

    expect((await finished()).failed).toBeNull();
  });

  it("reports a missing interpreter setting as the failure", async () => {
    delete process.env.APPLYPILOT_PYTHON;

    startRefresh();

    expect((await finished()).failed).toBe(
      "APPLYPILOT_PYTHON is not set; start the app with `applypilot dashboard`",
    );
  });
});
