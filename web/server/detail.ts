import "server-only";
import type { JobDetail } from "@/shared/types";
import { runPython } from "./python";
import { snapshotWrittenAt } from "./snapshot";

// One read-only DB query, but Python and the package import take a second or two.
const DETAIL_TIMEOUT_MS = 30_000;
const MAX_CACHED = 200;

const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** The JobDetail line `detail --url` prints last; throws on anything else. */
export function parseDetailOutput(stdout: string, url: string): JobDetail {
  const line = stdout.trim().split("\n").at(-1) ?? "";
  let value: unknown;
  try {
    value = JSON.parse(line);
  } catch {
    throw new Error(`Unexpected detail output: ${line}`);
  }
  if (
    !isObject(value) ||
    value.url !== url ||
    !(value.description === null || typeof value.description === "string") ||
    !Array.isArray(value.timeline) ||
    !isObject(value.apply) ||
    !isObject(value.tracking) ||
    !Array.isArray(value.emails)
  )
    throw new Error(`Unexpected detail output: ${line}`);
  return value as unknown as JobDetail;
}

const cache = new Map<string, Promise<JobDetail>>();

/** The job's DB fields the snapshot leaves out, read once per job and snapshot. */
export async function getJobDetail(url: string): Promise<JobDetail> {
  const key = `${await snapshotWrittenAt()}\n${url}`;
  let pending = cache.get(key);
  if (!pending) {
    pending = runPython(["detail", `--url=${url}`], {
      timeoutMs: DETAIL_TIMEOUT_MS,
    }).then((stdout) => parseDetailOutput(stdout, url));
    // A failure is not cached: the next page load asks again.
    pending.catch(() => cache.delete(key));
    cache.set(key, pending);
    while (cache.size > MAX_CACHED) {
      const oldest = cache.keys().next().value as string;
      cache.delete(oldest);
    }
  }
  return pending;
}
