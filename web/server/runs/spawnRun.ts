import "server-only";
import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { existsSync } from "node:fs";
import type { RunKind } from "@/shared/types";
import { DASHBOARD_MODULE, dataDir, pythonBin } from "../env";
import { recordPath } from "./records";

export const START_TIMEOUT_MS = 15_000;
const RECORD_POLL_MS = 100;

export type StartResult = { runId: string } | { error: string };

/**
 * Start `python -m applypilot.dashboard <web_data> run <id> <kind>` detached and resolve once its record exists.
 * The run outlives this request and reports everything after that point in its record.
 */
export function startRun(
  kind: RunKind,
  { url, stdin }: { url?: string; stdin?: string } = {},
  startTimeoutMs = START_TIMEOUT_MS,
): Promise<StartResult> {
  const id = randomUUID();
  const record = recordPath(id);
  const args = [
    "-m",
    DASHBOARD_MODULE,
    dataDir(),
    "run",
    id,
    kind,
    // `--url=` keeps a URL that starts with "-" from parsing as a flag.
    ...(url === undefined ? [] : [`--url=${url}`]),
  ];
  return new Promise((resolve) => {
    let settled = false;
    const settle = (result: StartResult) => {
      if (settled) return;
      settled = true;
      clearInterval(poll);
      clearTimeout(timer);
      resolve(result);
    };
    const child = spawn(pythonBin(), args, {
      detached: true,
      stdio: [stdin === undefined ? "ignore" : "pipe", "ignore", "ignore"],
    });
    child.on("error", (error) =>
      settle({ error: `Python could not start: ${error.message}` }),
    );
    child.on("exit", (code, signal) =>
      settle(
        existsSync(record)
          ? { runId: id }
          : { error: `Run did not start (exit ${code ?? signal})` },
      ),
    );
    // EPIPE when the run exits before reading stdin; the exit handler above reports it.
    child.stdin?.on("error", () => {});
    child.stdin?.end(stdin);
    child.unref();
    const poll = setInterval(() => {
      if (existsSync(record)) settle({ runId: id });
    }, RECORD_POLL_MS);
    const timer = setTimeout(
      () =>
        settle({
          error: `Run did not start in ${Math.round(startTimeoutMs / 1000)} s`,
        }),
      startTimeoutMs,
    );
  });
}
