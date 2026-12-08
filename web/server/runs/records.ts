import "server-only";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { isRunId } from "@/shared/names";
import type { RunRecord } from "@/shared/types";
import { dataDir } from "../env";

const RUNS_DIR = "runs";
const RECORD_SUFFIX = ".json";

export function runsDir(): string {
  return path.join(dataDir(), RUNS_DIR);
}

export function recordPath(id: string): string {
  return path.join(runsDir(), `${id}${RECORD_SUFFIX}`);
}

const missing = (error: unknown) =>
  (error as NodeJS.ErrnoException).code === "ENOENT";

async function readRecord(file: string): Promise<RunRecord | null> {
  try {
    return JSON.parse(await readFile(file, "utf-8")) as RunRecord;
  } catch (error) {
    // Pruned between the listing and the read.
    if (missing(error)) return null;
    throw error;
  }
}

/** Every run record on disk, as written; `runs/` does not exist before the first run. */
export async function listRuns(): Promise<RunRecord[]> {
  let names: string[];
  try {
    names = await readdir(runsDir());
  } catch (error) {
    if (missing(error)) return [];
    throw error;
  }
  const ids = names
    .filter((name) => name.endsWith(RECORD_SUFFIX))
    .map((name) => name.slice(0, -RECORD_SUFFIX.length))
    .filter(isRunId);
  const records = await Promise.all(
    ids.map((id) => readRecord(recordPath(id))),
  );
  return records.filter((record) => record !== null);
}

export async function getRun(id: string): Promise<RunRecord | null> {
  return isRunId(id) ? readRecord(recordPath(id)) : null;
}
