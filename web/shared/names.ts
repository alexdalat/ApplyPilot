import type { Doc } from "./types";

// Skill page and document stems: letters, digits, underscores, dots and dashes, never a path.
const STEM = /^[A-Za-z0-9][\w.-]*$/;
const PDF_SUFFIX = ".pdf";
const JOB_ID = /^[0-9a-f]{16}$/;
// `crypto.randomUUID()`, as `python -m applypilot.dashboard run` requires.
const RUN_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const WEB_URL = /^https?:\/\//;
export const DOCUMENTS_PATH = "/documents";

export function isStem(value: string): boolean {
  return STEM.test(value) && !value.includes("..");
}

export function isDocumentName(name: string): boolean {
  return isStem(name) && name.endsWith(PDF_SUFFIX);
}

/** URL of a published document: the storage name picks the file, the last segment is the name a browser saves it under. */
export function documentHref({ file, download }: Doc): string {
  if (!isDocumentName(file) || !isDocumentName(download))
    throw new Error(
      `Bad document names in the snapshot: ${file} saved as ${download}`,
    );
  return `${DOCUMENTS_PATH}/${file}/${download}`;
}

export function isJobId(value: string): boolean {
  return JOB_ID.test(value);
}

export function isRunId(value: string): boolean {
  return RUN_ID.test(value);
}

export function isWebUrl(url: string): boolean {
  return WEB_URL.test(url);
}

export function jobHref(id: string): string {
  return `/jobs/${id}`;
}
