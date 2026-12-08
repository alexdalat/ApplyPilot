import "server-only";
import { constants } from "node:fs";
import { open } from "node:fs/promises";
import path from "node:path";
import { isDocumentName } from "@/shared/names";
import { dataDir } from "./env";

const DOCUMENTS_DIR = "documents";
// The export publishes hard links, so a symlink here was put there by something else.
const NOT_PUBLISHED = new Set(["ENOENT", "ELOOP"]);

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
