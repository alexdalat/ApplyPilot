import "server-only";
import { stat } from "node:fs/promises";
import path from "node:path";
import { isStem } from "@/shared/names";
import type {
  Activity,
  PipelineSnapshot,
  SkillIndex,
  SkillJob,
} from "@/shared/types";
import { dataDir } from "./env";
import { readJson } from "./json";

const PIPELINE_FILE = "pipeline.json";
const SKILL_INDEX_FILE = "skills.json";
const ACTIVITY_FILE = "activity.json";
const SKILL_PAGES_DIR = "skills";
const PIPELINE_VERSION = 3;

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

export function getActivity(): Promise<Activity> {
  return readJson(path.join(dataDir(), ACTIVITY_FILE));
}

/** The skill page written under `stem`, or null when there is none yet. */
export async function getSkillPage(stem: string): Promise<SkillJob | null> {
  if (!isStem(stem)) return null;
  try {
    return await readJson<SkillJob>(
      path.join(dataDir(), SKILL_PAGES_DIR, `${stem}.json`),
    );
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return null;
    throw error;
  }
}
