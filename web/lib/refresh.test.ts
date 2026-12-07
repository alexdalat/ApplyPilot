import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { describe, expect, it } from "vitest";
import {
  MAX_MISSED_POLLS,
  missedPolls,
  needsRerender,
  pollingGivesUp,
  type RefreshStatus,
  refreshFailure,
} from "./refresh";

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

const SHOWN_AT = 1_700_000_000_000;
const NEWER_AT = SHOWN_AT + 3_000;

function status(running: boolean, snapshotAt: number): RefreshStatus {
  return { running, failed: null, snapshotAt };
}

describe("needsRerender", () => {
  it("re-renders when the first poll finds a job list newer than the rendered one", () => {
    expect(needsRerender(status(true, NEWER_AT), SHOWN_AT, false)).toBe(true);
  });

  it("leaves the page alone while a run has not yet written a new job list", () => {
    expect(needsRerender(status(true, SHOWN_AT), SHOWN_AT, true)).toBe(false);
  });

  it("re-renders when a run seen in flight ends without a new job list", () => {
    expect(needsRerender(status(false, SHOWN_AT), SHOWN_AT, true)).toBe(true);
  });

  it("leaves the page alone when no run was seen and the job list is the shown one", () => {
    expect(needsRerender(status(false, SHOWN_AT), SHOWN_AT, false)).toBe(false);
  });

  it("re-renders when a finished run also wrote a new job list", () => {
    expect(needsRerender(status(false, NEWER_AT), SHOWN_AT, true)).toBe(true);
  });
});

describe("missed status polls", () => {
  function afterPolls(replies: boolean[]): number {
    return replies.reduce((missed, replied) => missedPolls(missed, replied), 0);
  }

  it("keeps polling through fewer misses in a row than the limit", () => {
    const misses = Array(MAX_MISSED_POLLS - 1).fill(false);
    expect(pollingGivesUp(afterPolls(misses))).toBe(false);
  });

  it("gives up after the limit of misses in a row", () => {
    const misses = Array(MAX_MISSED_POLLS).fill(false);
    expect(pollingGivesUp(afterPolls(misses))).toBe(true);
  });

  it("starts the count over after a reply", () => {
    const misses = Array(MAX_MISSED_POLLS - 1).fill(false);
    expect(pollingGivesUp(afterPolls([...misses, true, ...misses]))).toBe(
      false,
    );
  });
});
