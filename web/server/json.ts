import "server-only";
import { readFile, stat } from "node:fs/promises";

const parsed = new Map<string, { mtimeMs: number; value: unknown }>();

/** Parsed JSON of `file`, re-read only when the file changes (the pipeline snapshot is tens of MB). */
export async function readJson<T>(file: string): Promise<T> {
  const { mtimeMs } = await stat(file);
  const hit = parsed.get(file);
  if (hit && hit.mtimeMs === mtimeMs) return hit.value as T;
  const value = JSON.parse(await readFile(file, "utf-8")) as T;
  parsed.set(file, { mtimeMs, value });
  return value;
}
