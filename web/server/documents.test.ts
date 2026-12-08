import { mkdir, mkdtemp, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { documentResponse, readDocument } from "./documents";

let dir: string;

beforeEach(async () => {
  dir = await mkdtemp(path.join(tmpdir(), "web-data-"));
  process.env.APPLYPILOT_WEB_DATA = dir;
});

afterEach(() => {
  delete process.env.APPLYPILOT_WEB_DATA;
  delete process.env.APPLYPILOT_MIN_SCORE;
});

describe("readDocument", () => {
  it("returns the bytes of a published document", async () => {
    await mkdir(path.join(dir, "documents"));
    await writeFile(path.join(dir, "documents", "Jane_Doe_x.pdf"), "%PDF-1.7");
    expect((await readDocument("Jane_Doe_x.pdf"))?.toString()).toBe("%PDF-1.7");
  });

  it("is null for a document that was not published", async () => {
    await mkdir(path.join(dir, "documents"));
    expect(await readDocument("Jane_Doe_x.pdf")).toBeNull();
  });

  it("never reads outside the documents directory", async () => {
    await mkdir(path.join(dir, "documents"));
    await writeFile(path.join(dir, "secret.pdf"), "%PDF-1.7");
    expect(await readDocument("../secret.pdf")).toBeNull();
  });

  it("does not follow a symlink in the documents directory", async () => {
    await mkdir(path.join(dir, "documents"));
    await writeFile(path.join(dir, "secret.json"), '{"key":1}');
    await symlink(
      path.join(dir, "secret.json"),
      path.join(dir, "documents", "Jane_Doe_x.pdf"),
    );
    expect(await readDocument("Jane_Doe_x.pdf")).toBeNull();
  });
});

describe("documentResponse", () => {
  beforeEach(async () => {
    await mkdir(path.join(dir, "documents"));
    await writeFile(path.join(dir, "documents", "Jane_Doe_x.pdf"), "%PDF-1.7");
  });

  it("serves the stored file as an attachment under the download name", async () => {
    const response = await documentResponse(
      "Jane_Doe_x.pdf",
      "Jane_Doe-Acme.pdf",
    );
    expect(response.status).toBe(200);
    expect(response.headers.get("Content-Disposition")).toBe(
      'attachment; filename="Jane_Doe-Acme.pdf"',
    );
    expect(await response.text()).toBe("%PDF-1.7");
  });

  it.each([
    'a".pdf',
    "../Jane_Doe-Acme.pdf",
    "Jane_Doe-Acme.html",
    "a/b.pdf",
    "a\nb.pdf",
    "..pdf",
  ])("is a 404 for the download name %j", async (download) => {
    const response = await documentResponse("Jane_Doe_x.pdf", download);
    expect(response.status).toBe(404);
    expect(response.headers.get("Content-Disposition")).toBeNull();
  });

  it("is a 404 for a file that was not published", async () => {
    const response = await documentResponse(
      "Jane_Doe_y.pdf",
      "Jane_Doe-Acme.pdf",
    );
    expect(response.status).toBe(404);
  });
});
