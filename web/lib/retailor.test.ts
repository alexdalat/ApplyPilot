import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { describe, expect, it } from "vitest";
import { KEPT_PREVIOUS_EXIT, keptPreviousReason } from "./retailor";

const run = promisify(execFile);

async function failure(script: string): Promise<unknown> {
  try {
    await run("sh", ["-c", script]);
  } catch (error) {
    return error;
  }
  throw new Error(`expected ${script} to fail`);
}

describe("keptPreviousReason", () => {
  it("returns the stderr reason when the export kept the previous resume", async () => {
    const error = await failure(
      `echo 'Re-tailoring kept the previous resume: failed_fit' >&2; exit ${KEPT_PREVIOUS_EXIT}`,
    );
    expect(keptPreviousReason(error)).toBe(
      "Re-tailoring kept the previous resume: failed_fit",
    );
  });

  it("rethrows a crash with any other exit code", async () => {
    const error = await failure("echo 'Traceback' >&2; exit 1");
    expect(() => keptPreviousReason(error)).toThrow(error as Error);
  });

  it("rethrows a value that is not a process error", () => {
    const error = new TypeError("boom");
    expect(() => keptPreviousReason(error)).toThrow(error);
  });
});
