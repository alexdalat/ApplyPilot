import { mkdir, mkdtemp, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { expiredLoginLabels } from "./logins";

let dir: string;

async function record(service: string, body: string) {
  await mkdir(path.join(dir, "logins"), { recursive: true });
  await writeFile(path.join(dir, "logins", `${service}.json`), body);
}

const AT = "2026-12-10T00:00:00+00:00";

beforeEach(async () => {
  dir = await mkdtemp(path.join(tmpdir(), "web-data-"));
  process.env.APPLYPILOT_WEB_DATA = dir;
});

afterEach(() => {
  delete process.env.APPLYPILOT_WEB_DATA;
});

describe("expiredLoginLabels", () => {
  it("is empty when no run has recorded a login", async () => {
    expect(await expiredLoginLabels()).toEqual([]);
  });

  it("names each expired login", async () => {
    await record("gmail", JSON.stringify({ status: "expired", at: AT }));
    await record("sheets", JSON.stringify({ status: "expired", at: AT }));
    expect(await expiredLoginLabels()).toEqual([
      "Gmail login expired",
      "Sheets login expired",
    ]);
  });

  it("leaves out a login recorded as ok", async () => {
    await record("gmail", JSON.stringify({ status: "ok", at: AT }));
    await record("sheets", JSON.stringify({ status: "expired", at: AT }));
    expect(await expiredLoginLabels()).toEqual(["Sheets login expired"]);
  });

  it("throws on a record with an unknown status", async () => {
    await record("gmail", JSON.stringify({ status: "stale", at: AT }));
    await expect(expiredLoginLabels()).rejects.toThrow(/gmail/);
  });
});
