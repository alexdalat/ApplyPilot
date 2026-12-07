import { constants } from "node:fs";
import { open, readFile, stat } from "node:fs/promises";
import path from "node:path";
import type { PipelineSnapshot, SkillIndex, SkillJob } from "./types";

const PIPELINE_FILE = "pipeline.json";
const SKILL_INDEX_FILE = "skills.json";
const SKILL_JOBS_DIR = "skills";
const DOCUMENTS_DIR = "documents";
const PDF_SUFFIX = ".pdf";
// The export publishes hard links, so a symlink here was put there by something else.
const NOT_PUBLISHED = new Set(["ENOENT", "ELOOP"]);
// Tailored-resume stems: letters, digits, underscores, dots and dashes, never a path.
const STEM = /^[A-Za-z0-9][\w.-]*$/;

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

export function dataDir(): string {
  const dir = process.env.APPLYPILOT_WEB_DATA;
  if (!dir)
    throw new Error(
      "APPLYPILOT_WEB_DATA is not set; start the app with `applypilot dashboard`",
    );
  return dir;
}

export const EXPORT_MODULE = "applypilot.web_export";

export function pythonBin(): string {
  const python = process.env.APPLYPILOT_PYTHON;
  if (!python)
    throw new Error(
      "APPLYPILOT_PYTHON is not set; start the app with `applypilot dashboard`",
    );
  return python;
}

export function getPipeline(): Promise<PipelineSnapshot> {
  return readJson(path.join(dataDir(), PIPELINE_FILE));
}

export async function snapshotWrittenAt(): Promise<number> {
  return (await stat(path.join(dataDir(), PIPELINE_FILE))).mtimeMs;
}

export function getSkillIndex(): Promise<SkillIndex> {
  return readJson(path.join(dataDir(), SKILL_INDEX_FILE));
}

export function isStem(value: string): boolean {
  return STEM.test(value) && !value.includes("..");
}

export async function getSkillJob(stem: string): Promise<SkillJob | null> {
  if (!isStem(stem)) return null;
  try {
    return await readJson<SkillJob>(
      path.join(dataDir(), SKILL_JOBS_DIR, `${stem}.json`),
    );
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return null;
    throw error;
  }
}

export function isDocumentName(name: string): boolean {
  return isStem(name) && name.endsWith(PDF_SUFFIX);
}

/** A PDF the export published under `documents/`, or null when `name` is not one. */
export async function readDocument(name: string): Promise<Buffer | null> {
  if (!isDocumentName(name)) return null;
  const file = path.join(dataDir(), DOCUMENTS_DIR, name);
  try {
    const handle = await open(file, constants.O_RDONLY | constants.O_NOFOLLOW);
    try {
      return await handle.readFile();
    } finally {
      await handle.close();
    }
  } catch (error) {
    if (NOT_PUBLISHED.has((error as NodeJS.ErrnoException).code ?? ""))
      return null;
    throw error;
  }
}

/** URL of a published document: the storage name picks the file, the last segment is the name a browser saves it under. */
export function documentHref(name: string, download: string | null): string {
  if (!isDocumentName(name) || download === null || !isDocumentName(download))
    throw new Error(
      `Bad document names in the snapshot: ${name} saved as ${download}`,
    );
  return `/${DOCUMENTS_DIR}/${name}/${download}`;
}

export async function documentResponse(
  name: string,
  download: string,
): Promise<Response> {
  const body = isDocumentName(download) ? await readDocument(name) : null;
  if (body === null) return new Response(null, { status: 404 });
  return new Response(new Uint8Array(body), {
    headers: {
      "Content-Type": "application/pdf",
      "Content-Disposition": `attachment; filename="${download}"`,
    },
  });
}

export function initialMinScore(): number {
  const raw = process.env.APPLYPILOT_MIN_SCORE;
  if (raw === undefined || !/^\d+$/.test(raw))
    throw new Error(`APPLYPILOT_MIN_SCORE must be a whole number, got ${raw}`);
  return Number(raw);
}
