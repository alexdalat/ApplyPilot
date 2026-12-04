import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { describe, expect, it } from "vitest";
import { refreshFailure } from "./refresh";

const run = promisify(execFile);

async function failure(file: string, args: string[]): Promise<unknown> {
  try {
    await run(file, args, { timeout: 200 });
  } catch (error) {
    return error;
  }
  throw new Error(`expected ${file} to fail`);
}

describe("refreshFailure", () => {
  it("returns the last stderr line of a crashed export", async () => {
    const error = await failure("sh", [
      "-c",
      "printf 'Traceback (most recent call last):\\n  File x\\nRuntimeError: LLM quota exhausted\\n' >&2; exit 1",
    ]);
    expect(refreshFailure(error)).toBe("RuntimeError: LLM quota exhausted");
  });

  it("names the timeout when the export was killed for running too long", async () => {
    const error = await failure("sleep", ["5"]);
    expect(refreshFailure(error)).toBe("Export timed out");
  });

  it("returns the spawn error when the interpreter is missing", async () => {
    const error = await failure("/nonexistent/python", []);
    expect(refreshFailure(error)).toBe("spawn /nonexistent/python ENOENT");
  });

  it("rethrows a value that is not an error", () => {
    expect(() => refreshFailure("boom")).toThrow("boom");
  });
});
