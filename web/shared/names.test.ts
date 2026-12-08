import { describe, expect, it } from "vitest";
import {
  documentHref,
  isDocumentName,
  isJobId,
  isRunId,
  isStem,
  isWebUrl,
} from "./names";

describe("isStem", () => {
  it.each([
    "Jane_Doe_Software_Engineer_c2db09a6",
    "A_B.C-1",
    "job_0123456789abcdef",
  ])("accepts %s", (stem) => {
    expect(isStem(stem)).toBe(true);
  });

  it.each([
    "../.env",
    "..",
    ".env",
    "a/b",
    "profile..json",
    "-x",
    "",
  ])("rejects %s", (stem) => {
    expect(isStem(stem)).toBe(false);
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

describe("documentHref", () => {
  it("names the stored file and ends with the name to save it under", () => {
    expect(
      documentHref({
        file: "Jane_Doe_ML_Engineer_ab12cd34.pdf",
        download: "Jane_Doe-Acme.pdf",
      }),
    ).toBe("/documents/Jane_Doe_ML_Engineer_ab12cd34.pdf/Jane_Doe-Acme.pdf");
  });

  it.each([
    ["../x.pdf", "Jane_Doe-Acme.pdf"],
    ["Jane_Doe_x.pdf", "../Jane_Doe-Acme.pdf"],
    ["Jane_Doe_x.pdf", 'a".pdf'],
    ["Jane_Doe_x.pdf", "Jane_Doe-Acme.txt"],
  ])("rejects %s saved as %s", (file, download) => {
    expect(() => documentHref({ file, download })).toThrow(
      "Bad document names",
    );
  });
});

describe("isJobId", () => {
  it("accepts 16 lowercase hex digits", () => {
    expect(isJobId("0123456789abcdef")).toBe(true);
  });

  it.each([
    "0123456789ABCDEF",
    "0123456789abcde",
    "job_0123456789abcdef",
  ])("rejects %s", (id) => {
    expect(isJobId(id)).toBe(false);
  });
});

describe("isRunId", () => {
  it("accepts a random UUID", () => {
    expect(isRunId(crypto.randomUUID())).toBe(true);
  });

  it.each([
    "x",
    "0123",
    "../runs/x",
    "0E8F1C2A-1111-4222-8333-944445555666",
  ])("rejects %s", (id) => {
    expect(isRunId(id)).toBe(false);
  });
});

describe("isWebUrl", () => {
  it.each([
    ["https://example.com/job", true],
    ["http://example.com", true],
    ["pasted://0123456789abcdef", false],
    ["hn://123", false],
  ])("%s is %s", (url, web) => {
    expect(isWebUrl(url)).toBe(web);
  });
});
