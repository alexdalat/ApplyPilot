import { chmod, mkdtemp, readFile, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { register } from "./instrumentation";
import { refreshStatus } from "./lib/refreshRun";

// Stands in for `python -m applypilot.web_export <dir>`: records that it ran.
const EXPORT_STUB = `#!/usr/bin/env node
require("node:fs").appendFileSync(process.argv[4] + "/runs.txt", "run\\n");
`;

let dir: string;

async function finished(): Promise<void> {
  while ((await refreshStatus()).running)
    await new Promise((resolve) => setTimeout(resolve, 20));
}

async function runs(): Promise<string> {
  try {
    return await readFile(path.join(dir, "runs.txt"), "utf-8");
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return "";
    throw error;
  }
}

beforeEach(async () => {
  dir = await mkdtemp(path.join(tmpdir(), "web-instrumentation-"));
  await writeFile(path.join(dir, "pipeline.json"), "{}");
  const python = path.join(dir, "python");
  await writeFile(python, EXPORT_STUB);
  await chmod(python, 0o755);
  process.env.APPLYPILOT_WEB_DATA = dir;
  process.env.APPLYPILOT_PYTHON = python;
  process.env.NEXT_RUNTIME = "nodejs";
});

afterEach(async () => {
  await finished();
  delete process.env.APPLYPILOT_WEB_DATA;
  delete process.env.APPLYPILOT_PYTHON;
  delete process.env.APPLYPILOT_REFRESH_ON_START;
  delete process.env.NEXT_RUNTIME;
});

describe("register", () => {
  it("starts a refresh at boot when the dashboard asks for one", async () => {
    process.env.APPLYPILOT_REFRESH_ON_START = "1";

    await register();
    await finished();

    expect(await runs()).toBe("run\n");
  });

  it("starts no refresh when the flag is 0", async () => {
    process.env.APPLYPILOT_REFRESH_ON_START = "0";

    await register();
    await finished();

    expect(await runs()).toBe("");
  });

  it("starts no refresh when the flag is unset", async () => {
    await register();
    await finished();

    expect(await runs()).toBe("");
  });
});
