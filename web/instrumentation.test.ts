import { chmod, mkdtemp, readFile, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { register } from "./instrumentation";

// Stands in for `python -m applypilot.dashboard DIR run ID refresh`: records its arguments and writes the record.
const RUN_STUB = `#!/usr/bin/env node
const fs = require("node:fs");
const [, , , , dir, , id] = process.argv;
fs.appendFileSync(dir + "/calls.txt", process.argv.slice(5).join(" ") + "\\n");
fs.mkdirSync(dir + "/runs", { recursive: true });
fs.writeFileSync(dir + "/runs/" + id + ".json", "{}");
`;
const SETTLE_MS = 500;

let dir: string;

async function calls(): Promise<string> {
  try {
    return await readFile(path.join(dir, "calls.txt"), "utf-8");
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return "";
    throw error;
  }
}

async function settle(): Promise<void> {
  await new Promise((resolve) => setTimeout(resolve, SETTLE_MS));
}

beforeEach(async () => {
  dir = await mkdtemp(path.join(tmpdir(), "web-instrumentation-"));
  const python = path.join(dir, "python");
  await writeFile(python, RUN_STUB);
  await chmod(python, 0o755);
  process.env.APPLYPILOT_WEB_DATA = dir;
  process.env.APPLYPILOT_PYTHON = python;
  process.env.NEXT_RUNTIME = "nodejs";
});

afterEach(() => {
  delete process.env.APPLYPILOT_WEB_DATA;
  delete process.env.APPLYPILOT_PYTHON;
  delete process.env.APPLYPILOT_REFRESH_ON_START;
  delete process.env.NEXT_RUNTIME;
});

describe("register", () => {
  it("starts a refresh run at boot when the dashboard asks for one", async () => {
    process.env.APPLYPILOT_REFRESH_ON_START = "1";

    await register();
    await settle();

    expect(await calls()).toMatch(/^run [0-9a-f-]{36} refresh\n$/);
  });

  it("starts no run when the flag is 0", async () => {
    process.env.APPLYPILOT_REFRESH_ON_START = "0";

    await register();
    await settle();

    expect(await calls()).toBe("");
  });

  it("starts no run when the flag is unset", async () => {
    await register();
    await settle();

    expect(await calls()).toBe("");
  });
});
