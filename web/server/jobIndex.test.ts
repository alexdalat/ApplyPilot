import { mkdtemp, utimes, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { makeCard } from "@/test/fixtures";
import { indexJobs, jobById } from "./jobIndex";

const A = makeCard({ id: "aaaaaaaaaaaaaaaa", title: "Backend Engineer" });
const B = makeCard({ id: "bbbbbbbbbbbbbbbb", title: "Data Engineer" });
let dir: string;

async function snapshot(jobs: unknown[], mtime: number): Promise<void> {
  const file = path.join(dir, "pipeline.json");
  await writeFile(file, JSON.stringify({ version: 2, jobs }));
  await utimes(file, mtime, mtime);
}

beforeEach(async () => {
  dir = await mkdtemp(path.join(tmpdir(), "web-index-"));
  process.env.APPLYPILOT_WEB_DATA = dir;
});

afterEach(() => {
  delete process.env.APPLYPILOT_WEB_DATA;
});

describe("jobById", () => {
  it("finds a card by its id", async () => {
    await snapshot([A, B], 1000);
    expect((await jobById(B.id))?.title).toBe("Data Engineer");
  });

  it("is null for an id no card has", async () => {
    await snapshot([A], 1000);
    expect(await jobById("cccccccccccccccc")).toBeNull();
  });

  it("finds a card added by a newer snapshot", async () => {
    await snapshot([A], 1000);
    expect(await jobById(B.id)).toBeNull();

    await snapshot([A, B], 2000);

    expect((await jobById(B.id))?.title).toBe("Data Engineer");
  });
});

describe("indexJobs", () => {
  it("builds the index once per snapshot array", () => {
    const jobs = [A, B];
    expect(indexJobs(jobs)).toBe(indexJobs(jobs));
  });

  it("builds a separate index for another array", () => {
    expect(indexJobs([A]).has(B.id)).toBe(false);
    expect(indexJobs([A, B]).has(B.id)).toBe(true);
  });
});
