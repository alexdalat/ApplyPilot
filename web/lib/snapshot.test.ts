import { mkdir, mkdtemp, symlink, utimes, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  documentHref,
  documentResponse,
  getSkillJob,
  initialMinScore,
  isDocumentName,
  isStem,
  readDocument,
  readJson,
} from "./snapshot";

let dir: string;

beforeEach(async () => {
  dir = await mkdtemp(path.join(tmpdir(), "web-data-"));
  process.env.APPLYPILOT_WEB_DATA = dir;
});

afterEach(() => {
  delete process.env.APPLYPILOT_WEB_DATA;
  delete process.env.APPLYPILOT_MIN_SCORE;
});

describe("readJson", () => {
  it("rereads a file only after it changes", async () => {
    const file = path.join(dir, "pipeline.json");
    await writeFile(file, '{"v":1}');
    await utimes(file, 1000, 1000);
    expect(await readJson(file)).toEqual({ v: 1 });

    await writeFile(file, '{"v":2}');
    await utimes(file, 1000, 1000);
    expect(await readJson(file)).toEqual({ v: 1 });

    await utimes(file, 2000, 2000);
    expect(await readJson(file)).toEqual({ v: 2 });
  });
});

describe("isStem", () => {
  it.each([
    "Jane_Doe_Software_Engineer_c2db09a6",
    "A_B.C-1",
  ])("accepts %s", (stem) => {
    expect(isStem(stem)).toBe(true);
  });

  it.each([
    "../.env",
    "..",
    ".env",
    "a/b",
    "profile..json",
    "",
  ])("rejects %s", (stem) => {
    expect(isStem(stem)).toBe(false);
  });
});

describe("getSkillJob", () => {
  it("reads the job's file from the skills directory", async () => {
    await mkdir(path.join(dir, "skills"));
    await writeFile(
      path.join(dir, "skills", "Jane_Doe_x.json"),
      '{"stem":"Jane_Doe_x"}',
    );
    expect(await getSkillJob("Jane_Doe_x")).toEqual({ stem: "Jane_Doe_x" });
  });

  it("is null for an unknown stem", async () => {
    expect(await getSkillJob("Nobody")).toBeNull();
  });

  it("never reads outside the skills directory", async () => {
    await writeFile(path.join(dir, "secret.json"), '{"key":"x"}');
    expect(await getSkillJob("../secret")).toBeNull();
  });
});

describe("isDocumentName", () => {
  it("accepts a published PDF name", () => {
    expect(isDocumentName("Jane_Doe_ML_Engineer_ab12cd34_CL.pdf")).toBe(true);
  });

  it.each(["../x.pdf", "a/b.pdf", ".x.pdf", "x.txt"])("rejects %s", (name) => {
    expect(isDocumentName(name)).toBe(false);
  });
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

describe("documentHref", () => {
  it("names the stored file and ends with the name to save it under", () => {
    expect(
      documentHref("Jane_Doe_ML_Engineer_ab12cd34.pdf", "Jane_Doe-Acme.pdf"),
    ).toBe("/documents/Jane_Doe_ML_Engineer_ab12cd34.pdf/Jane_Doe-Acme.pdf");
  });

  it("fails when a published file has no download name", () => {
    expect(() => documentHref("Jane_Doe_x.pdf", null)).toThrow(
      /Jane_Doe_x\.pdf/,
    );
  });

  it.each([
    ["../x.pdf", "Jane_Doe-Acme.pdf"],
    ["Jane_Doe_x.pdf", "../Jane_Doe-Acme.pdf"],
    ["Jane_Doe_x.pdf", 'a".pdf'],
    ["Jane_Doe_x.pdf", "Jane_Doe-Acme.txt"],
  ])("rejects %s saved as %s", (name, download) => {
    expect(() => documentHref(name, download)).toThrow();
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

describe("initialMinScore", () => {
  it("reads the launch value", () => {
    process.env.APPLYPILOT_MIN_SCORE = "8";
    expect(initialMinScore()).toBe(8);
  });

  it("fails when the launcher did not set it", () => {
    expect(() => initialMinScore()).toThrow(/APPLYPILOT_MIN_SCORE/);
  });
});
