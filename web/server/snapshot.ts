import "server-only";
import { stat } from "node:fs/promises";
import path from "node:path";
import { isStem } from "@/shared/names";
import type {
  Activity,
  PipelineSnapshot,
  SkillIndex,
  SkillJob,
  Stats,
  StatsError,
} from "@/shared/types";
import { dataDir } from "./env";
import { readJson } from "./json";

const PIPELINE_FILE = "pipeline.json";
const SKILL_INDEX_FILE = "skills.json";
const ACTIVITY_FILE = "activity.json";
const STATS_FILE = "stats.json";
const STATS_ERROR_FILE = "stats-error.json";
const SKILL_PAGES_DIR = "skills";
const PIPELINE_VERSION = 3;
const STATS_VERSION = 1;

function isMissing(error: unknown): boolean {
  return (error as NodeJS.ErrnoException).code === "ENOENT";
}

async function readOptional<T>(file: string): Promise<T | null> {
  try {
    return await readJson<T>(file);
  } catch (error) {
    if (isMissing(error)) return null;
    throw error;
  }
}

export async function getPipeline(): Promise<PipelineSnapshot> {
  const snapshot = await readJson<PipelineSnapshot>(
    path.join(dataDir(), PIPELINE_FILE),
  );
  if (snapshot.version !== PIPELINE_VERSION)
    throw new Error(
      `pipeline.json is version ${snapshot.version}, the dashboard reads ${PIPELINE_VERSION}; press Refresh`,
    );
  return snapshot;
}

/** When the job list was last written, in ms; a change means newer data is on disk. */
export async function snapshotWrittenAt(): Promise<number> {
  return (await stat(path.join(dataDir(), PIPELINE_FILE))).mtimeMs;
}

export function getSkillIndex(): Promise<SkillIndex> {
  return readJson(path.join(dataDir(), SKILL_INDEX_FILE));
}

/** Null until the dashboard's first stats run has written it. */
export async function getStats(): Promise<Stats | null> {
  const stats = await readOptional<Stats>(path.join(dataDir(), STATS_FILE));
  if (stats !== null && stats.version !== STATS_VERSION)
    throw new Error(
      `stats.json is version ${stats.version}, the dashboard reads ${STATS_VERSION}; press Refresh`,
    );
  return stats;
}

/** Why the last stats run failed; null when it succeeded. */
export function getStatsError(): Promise<StatsError | null> {
  return readOptional(path.join(dataDir(), STATS_ERROR_FILE));
}

/** When stats.json was last written, in ms; null when it was never written. */
export async function statsWrittenAt(): Promise<number | null> {
  try {
    return (await stat(path.join(dataDir(), STATS_FILE))).mtimeMs;
  } catch (error) {
    if (isMissing(error)) return null;
    throw error;
  }
}

export function getActivity(): Promise<Activity> {
  return readJson(path.join(dataDir(), ACTIVITY_FILE));
}

/** The skill page written under `stem`, or null when there is none yet. */
export async function getSkillPage(stem: string): Promise<SkillJob | null> {
  if (!isStem(stem)) return null;
  return readOptional<SkillJob>(
    path.join(dataDir(), SKILL_PAGES_DIR, `${stem}.json`),
  );
}
