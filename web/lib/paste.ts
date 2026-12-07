import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { refreshFailure } from "./refresh";
import { dataDir, EXPORT_MODULE, isStem, pythonBin } from "./snapshot";

const run = promisify(execFile);
// Several tailor LLM calls and LaTeX renders, a cover letter, then the same export as refreshData.
export const PASTE_TIMEOUT_MS = 30 * 60_000;
const MAX_OUTPUT_BYTES = 10 * 1024 * 1024;
const WEB_URL = /^https?:\/\//;
const TEXT_FIELDS = ["title", "company", "link", "description"] as const;
// A submitted textarea's line breaks are CRLF (HTML form-data encoding); the pipeline stores LF text.
const CRLF = /\r\n?/g;

/** The stdin payload of `web_export --paste`; `link` is "" when there is none. */
export interface PastedJob {
  title: string;
  company: string;
  link: string;
  description: string;
  coverLetter: boolean;
}

export interface PasteResult {
  url: string;
  stem: string;
  coverError: string | null;
}

export type PasteOutcome =
  | { stem: string; coverError: string | null }
  | { error: string };

export function pastedJob(form: FormData): PastedJob {
  const text = (name: (typeof TEXT_FIELDS)[number]) => {
    const value = form.get(name);
    if (typeof value !== "string")
      throw new Error(`form field ${name} is missing`);
    return value.replace(CRLF, "\n").trim();
  };
  return {
    title: text("title"),
    company: text("company"),
    link: text("link"),
    description: text("description"),
    coverLetter: form.has("coverLetter"),
  };
}

/** The result line `web_export --paste` prints last. */
export function parsePasteOutput(stdout: string): PasteResult {
  const line = stdout.trim().split("\n").at(-1) ?? "";
  let value: unknown;
  try {
    value = JSON.parse(line);
  } catch {
    throw new Error(`Unexpected paste output: ${line}`);
  }
  const result = value as Partial<PasteResult> | null;
  if (
    typeof result?.url !== "string" ||
    typeof result.stem !== "string" ||
    !isStem(result.stem) ||
    !(result.coverError === null || typeof result.coverError === "string")
  )
    throw new Error(`Unexpected paste output: ${line}`);
  return { url: result.url, stem: result.stem, coverError: result.coverError };
}

export function isWebUrl(url: string): boolean {
  return WEB_URL.test(url);
}

const pasting = new Map<string, Promise<PasteOutcome>>();

/** Tailor a pasted job through the export; a failure comes back as its one-line reason. */
export function pasteJob(job: PastedJob): Promise<PasteOutcome> {
  const payload = JSON.stringify(job);
  let pending = pasting.get(payload);
  if (!pending) {
    const exported = run(
      pythonBin(),
      ["-m", EXPORT_MODULE, dataDir(), "--paste"],
      { timeout: PASTE_TIMEOUT_MS, maxBuffer: MAX_OUTPUT_BYTES },
    );
    // EPIPE when Python exits before reading stdin; its reason still arrives through the rejection below.
    exported.child.stdin?.on("error", () => {});
    exported.child.stdin?.end(payload);
    pending = exported
      .then(({ stdout }) => {
        const { stem, coverError } = parsePasteOutput(stdout);
        return { stem, coverError };
      })
      .catch((error: unknown) => ({ error: refreshFailure(error) }))
      .finally(() => pasting.delete(payload));
    pasting.set(payload, pending);
  }
  return pending;
}
