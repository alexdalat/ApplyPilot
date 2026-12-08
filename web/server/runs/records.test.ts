import { mkdir, mkdtemp, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { makeRun } from "@/test/fixtures";
import { getRun, listRuns } from "./records";

const ID = "0e8f1c2a-1111-4222-8333-944445555666";
let dir: string;

beforeEach(async () => {
  dir = await mkdtemp(path.join(tmpdir(), "web-records-"));
  process.env.APPLYPILOT_WEB_DATA = dir;
});

afterEach(() => {
  delete process.env.APPLYPILOT_WEB_DATA;
});

async function put(name: string, body: string): Promise<void> {
  await mkdir(path.join(dir, "runs"), { recursive: true });
  await writeFile(path.join(dir, "runs", name), body);
}

describe("listRuns", () => {
  it("is empty before the first run created the directory", async () => {
    expect(await listRuns()).toEqual([]);
  });

  it("reads records and ignores logs, temp files and other names", async () => {
    const record = makeRun({ id: ID });
    await put(`${ID}.json`, JSON.stringify(record));
    await put(`${ID}.log`, "Traceback");
    await put(`.${ID}.json.tmp`, "{");
    await put("notes.json", "{");
    await put("0E8F1C2A-1111-4222-8333-944445555666.json", "{");

    expect(await listRuns()).toEqual([record]);
  });
});

describe("getRun", () => {
  it("reads one record by id", async () => {
    const record = makeRun({ id: ID });
    await put(`${ID}.json`, JSON.stringify(record));
    expect(await getRun(ID)).toEqual(record);
  });

  it("is null for an id that is not a run id", async () => {
    await writeFile(path.join(dir, "secret.json"), "{}");
    expect(await getRun("../secret")).toBeNull();
  });

  it("is null for a run with no record", async () => {
    expect(await getRun(ID)).toBeNull();
  });
});
