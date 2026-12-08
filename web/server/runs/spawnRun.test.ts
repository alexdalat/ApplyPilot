import { chmod, mkdtemp, readFile, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { isRunId } from "@/shared/names";
import { startRun } from "./spawnRun";

// Stands in for `python -m applypilot.dashboard DIR run ID KIND [--url=URL]`: keeps its argv and stdin, then
// behaves as MODE says: "record" writes runs/ID.json, "exit" exits 3 first, "hang" does neither.
const STUB = `#!/usr/bin/env node
const fs = require("node:fs");
const [, , , , dir, , id] = process.argv;
const mode = fs.readFileSync(dir + "/mode", "utf-8");
let stdin = "";
process.stdin.on("data", (chunk) => (stdin += chunk));
const go = () => {
  fs.writeFileSync(dir + "/call.json", JSON.stringify({ argv: process.argv.slice(2), stdin }));
  if (mode === "exit") process.exit(3);
  if (mode === "record") {
    fs.mkdirSync(dir + "/runs", { recursive: true });
    fs.writeFileSync(dir + "/runs/" + id + ".json", "{}");
  }
  if (mode === "hang") setTimeout(() => {}, 2000);
};
// An ignored stdin is /dev/null, which ends at once.
process.stdin.on("end", go);
`;

let dir: string;

async function mode(value: string): Promise<void> {
  await writeFile(path.join(dir, "mode"), value);
}

async function call(): Promise<{ argv: string[]; stdin: string }> {
  for (;;) {
    try {
      return JSON.parse(await readFile(path.join(dir, "call.json"), "utf-8"));
    } catch {
      await new Promise((resolve) => setTimeout(resolve, 20));
    }
  }
}

beforeEach(async () => {
  dir = await mkdtemp(path.join(tmpdir(), "web-runs-"));
  const python = path.join(dir, "python");
  await writeFile(python, STUB);
  await chmod(python, 0o755);
  process.env.APPLYPILOT_WEB_DATA = dir;
  process.env.APPLYPILOT_PYTHON = python;
});

afterEach(() => {
  delete process.env.APPLYPILOT_WEB_DATA;
  delete process.env.APPLYPILOT_PYTHON;
});

describe("startRun", () => {
  it("resolves the run id once the run has written its record", async () => {
    await mode("record");

    const result = await startRun("refresh");

    expect(result).toEqual({ runId: expect.any(String) });
    const { runId } = result as { runId: string };
    expect(isRunId(runId)).toBe(true);
    expect((await call()).argv).toEqual([
      "-m",
      "applypilot.dashboard",
      dir,
      "run",
      runId,
      "refresh",
    ]);
  });

  it("reports a run that exits before writing its record", async () => {
    await mode("exit");

    expect(await startRun("refresh")).toEqual({
      error: "Run did not start (exit 3)",
    });
  });

  it("gives up on a run that neither writes its record nor exits", async () => {
    await mode("hang");

    expect(await startRun("refresh", {}, 300)).toEqual({
      error: "Run did not start in 0 s",
    });
  });

  it("reports an interpreter that cannot be started", async () => {
    process.env.APPLYPILOT_PYTHON = path.join(dir, "no-such-python");

    const result = await startRun("refresh");

    expect(result).toEqual({
      error: expect.stringMatching(/^Python could not start: .*ENOENT/),
    });
  });

  it("passes the paste payload on stdin unchanged and keeps form text out of argv", async () => {
    await mode("record");
    const payload = JSON.stringify({
      title: "--url=https://evil.example",
      company: "Grist; rm -rf ~",
      link: "",
      description: "Line one\nLine two $(touch pwned)",
      coverLetter: true,
    });

    await startRun("tailor", { stdin: payload });

    const { argv, stdin } = await call();
    expect(stdin).toBe(payload);
    expect(argv.slice(3, 4)).toEqual(["run"]);
    expect(argv).toHaveLength(6);
    expect(argv[5]).toBe("tailor");
  });

  it("passes the job url as one --url= argument", async () => {
    await mode("record");
    const url = "-https://example.com/job?a=1&b=$(touch pwned)";

    await startRun("retailor", { url });

    expect((await call()).argv.slice(5)).toEqual(["retailor", `--url=${url}`]);
  });
});
