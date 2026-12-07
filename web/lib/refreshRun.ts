import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { type RefreshStatus, refreshFailure } from "./refresh";
import {
  dataDir,
  EXPORT_MODULE,
  pythonBin,
  snapshotWrittenAt,
} from "./snapshot";

const run = promisify(execFile);
// Extraction for newly tailored jobs makes one LLM call each, so allow minutes, not seconds.
export const REFRESH_TIMEOUT_MS = 10 * 60_000;

interface Run {
  running: boolean;
  failed: string | null;
}
// Kept on globalThis: the startup hook and the routes are bundled apart, each with its own copy of this module.
const holder = globalThis as typeof globalThis & { applypilotRefresh?: Run };
holder.applypilotRefresh ??= { running: false, failed: null };
const state = holder.applypilotRefresh;

async function exportSnapshot(): Promise<void> {
  try {
    await run(pythonBin(), ["-m", EXPORT_MODULE, dataDir()], {
      timeout: REFRESH_TIMEOUT_MS,
    });
  } catch (error) {
    state.failed = refreshFailure(error);
  } finally {
    state.running = false;
  }
}

/** Start the host-side export (skill extraction for new tailored jobs, then the JSON snapshot) unless one is running. */
export function startRefresh(): void {
  if (state.running) return;
  state.running = true;
  state.failed = null;
  void exportSnapshot();
}

export async function refreshStatus(): Promise<RefreshStatus> {
  return { ...state, snapshotAt: await snapshotWrittenAt() };
}
