import { mkdir, mkdtemp, utimes, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { initialMinScore } from "./env";
import { readJson } from "./json";
import { getPipeline, getSkillPage } from "./snapshot";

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

describe("getSkillPage", () => {
  it("reads the job's file from the skills directory", async () => {
    await mkdir(path.join(dir, "skills"));
    await writeFile(
      path.join(dir, "skills", "Jane_Doe_x.json"),
      '{"stem":"Jane_Doe_x"}',
    );
    expect(await getSkillPage("Jane_Doe_x")).toEqual({ stem: "Jane_Doe_x" });
  });

  it("is null for an unknown stem", async () => {
    expect(await getSkillPage("Nobody")).toBeNull();
  });

  it("never reads outside the skills directory", async () => {
    await writeFile(path.join(dir, "secret.json"), '{"key":"x"}');
    expect(await getSkillPage("../secret")).toBeNull();
  });
});

describe("getPipeline", () => {
  it("refuses a snapshot written by an older export", async () => {
    await writeFile(
      path.join(dir, "pipeline.json"),
      '{"generatedAt":"2026-12-07T00:00:00+00:00","jobs":[]}',
    );
    await expect(getPipeline()).rejects.toThrow("version undefined");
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
