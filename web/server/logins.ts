import "server-only";
import path from "node:path";
import { dataDir } from "./env";
import { readJson } from "./json";

// Written by `applypilot track` (gmail) and the sheet sync (sheets) after each run.
const LOGINS_DIR = "logins";
const LOGIN_LABELS = {
  gmail: "Gmail login expired",
  sheets: "Sheets login expired",
} as const;
const STATUSES = ["ok", "expired"];

interface LoginRecord {
  status: string;
  at: string;
}

async function readRecord(service: string): Promise<LoginRecord | null> {
  try {
    return await readJson<LoginRecord>(
      path.join(dataDir(), LOGINS_DIR, `${service}.json`),
    );
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return null;
    throw error;
  }
}

/** A label for each Google login the last run found expired; none for a login no run has recorded. */
export async function expiredLoginLabels(): Promise<string[]> {
  const entries = Object.entries(LOGIN_LABELS);
  const records = await Promise.all(entries.map(([s]) => readRecord(s)));
  return entries.flatMap(([service, label], i) => {
    const record = records[i];
    if (record === null) return [];
    if (!STATUSES.includes(record.status))
      throw new Error(
        `${LOGINS_DIR}/${service}.json has status ${record.status}`,
      );
    return record.status === "expired" ? [label] : [];
  });
}
