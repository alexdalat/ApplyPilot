import "server-only";
import { execFile } from "node:child_process";
import { DASHBOARD_MODULE, dataDir, pythonBin } from "./env";

const MAX_OUTPUT_BYTES = 10 * 1024 * 1024;
const TIMED_OUT = "Timed out";

/** A `python -m applypilot.dashboard` command that failed; the message is its last stderr line. */
export class PythonFailed extends Error {}

function lastLine(text: string): string | undefined {
  return text.trim().split("\n").at(-1) || undefined;
}

/** Run `python -m applypilot.dashboard <web_data> ...args` and return its stdout. */
export function runPython(
  args: string[],
  options: { stdin?: string; timeoutMs: number },
): Promise<string> {
  return new Promise((resolve, reject) => {
    const child = execFile(
      pythonBin(),
      ["-m", DASHBOARD_MODULE, dataDir(), ...args],
      { timeout: options.timeoutMs, maxBuffer: MAX_OUTPUT_BYTES },
      (error, stdout, stderr) => {
        if (!error) return resolve(stdout);
        if (error.killed) return reject(new PythonFailed(TIMED_OUT));
        reject(new PythonFailed(lastLine(stderr) ?? error.message));
      },
    );
    // EPIPE when Python exits before reading stdin; its reason arrives through the callback above.
    child.stdin?.on("error", () => {});
    child.stdin?.end(options.stdin);
  });
}
