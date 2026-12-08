import { describe, expect, it } from "vitest";
import { makeRun, summary } from "@/test/fixtures";
import {
  activeRunFor,
  effectiveStatus,
  failureReason,
  STALE_RUN_MS,
  sortRuns,
  summarizeRuns,
} from "./runView";

const HEARTBEAT = "2026-12-07T15:00:10.000+00:00";
const HEARTBEAT_MS = Date.parse(HEARTBEAT);

describe("effectiveStatus", () => {
  it("keeps a running record whose heartbeat is fresh", () => {
    const run = makeRun({ status: "running", heartbeatAt: HEARTBEAT });
    expect(effectiveStatus(run, HEARTBEAT_MS + 10_000)).toBe("running");
  });

  it("reads a running record with a stale heartbeat as interrupted", () => {
    const run = makeRun({ status: "running", heartbeatAt: HEARTBEAT });
    expect(effectiveStatus(run, HEARTBEAT_MS + 60_000)).toBe("interrupted");
  });

  it("reads a waiting record with a stale heartbeat as interrupted", () => {
    const run = makeRun({ status: "waiting", heartbeatAt: HEARTBEAT });
    expect(effectiveStatus(run, HEARTBEAT_MS + 60_000)).toBe("interrupted");
  });

  it("still counts a heartbeat exactly 45 s old as live", () => {
    const run = makeRun({ status: "running", heartbeatAt: HEARTBEAT });
    expect(effectiveStatus(run, HEARTBEAT_MS + STALE_RUN_MS)).toBe("running");
    expect(effectiveStatus(run, HEARTBEAT_MS + STALE_RUN_MS + 1)).toBe(
      "interrupted",
    );
  });

  it.each([
    "succeeded",
    "failed",
  ] as const)("leaves a %s record untouched however old its heartbeat", (status) => {
    const run = makeRun({ status, heartbeatAt: HEARTBEAT });
    expect(effectiveStatus(run, HEARTBEAT_MS + 86_400_000)).toBe(status);
  });
});

describe("summarizeRuns", () => {
  it("drops the input, derives the status and puts the newest first", () => {
    const older = makeRun({
      id: "00000000-0000-4000-8000-000000000001",
      createdAt: "2026-12-07T14:00:00.000+00:00",
      heartbeatAt: HEARTBEAT,
      input: {
        title: "t",
        company: "c",
        link: "",
        description: "d",
        coverLetter: false,
      },
    });
    const newer = makeRun({
      id: "00000000-0000-4000-8000-000000000002",
      createdAt: "2026-12-07T15:00:00.000+00:00",
      status: "succeeded",
    });

    const runs = summarizeRuns([older, newer], HEARTBEAT_MS + 60_000);

    expect(runs.map((run) => [run.id, run.status])).toEqual([
      [newer.id, "succeeded"],
      [older.id, "interrupted"],
    ]);
    expect(runs.every((run) => !("input" in run))).toBe(true);
  });
});

describe("sortRuns", () => {
  it("lists active runs before finished ones, each newest first", () => {
    const runs = [
      summary({
        id: "a",
        status: "succeeded",
        createdAt: "2026-12-07T16:00:00Z",
      }),
      summary({
        id: "b",
        status: "waiting",
        createdAt: "2026-12-07T14:00:00Z",
      }),
      summary({ id: "c", status: "failed", createdAt: "2026-12-07T12:00:00Z" }),
      summary({
        id: "d",
        status: "running",
        createdAt: "2026-12-07T15:00:00Z",
      }),
    ];
    expect(sortRuns(runs).map((run) => run.id)).toEqual(["d", "b", "a", "c"]);
  });
});

describe("activeRunFor", () => {
  it("finds the job's active run and ignores its finished ones", () => {
    const runs = [
      summary({ id: "done", jobId: "j1", status: "succeeded" }),
      summary({ id: "live", jobId: "j1", status: "waiting" }),
      summary({ id: "other", jobId: "j2", status: "running" }),
    ];
    expect(activeRunFor(runs, "j1")?.id).toBe("live");
  });

  it("is undefined when the job has no active run", () => {
    const runs = [summary({ jobId: "j1", status: "failed" })];
    expect(activeRunFor(runs, "j1")).toBeUndefined();
  });
});

describe("failureReason", () => {
  it("is the record's error for a failed run", () => {
    expect(
      failureReason({ status: "failed", error: "Not tailored: failed_fit" }),
    ).toBe("Not tailored: failed_fit");
  });

  it("names an interrupted run whose process died without writing an error", () => {
    expect(failureReason({ status: "interrupted", error: null })).toBe(
      "Interrupted",
    );
  });

  it("is null for a run that succeeded", () => {
    expect(failureReason({ status: "succeeded", error: null })).toBeNull();
  });
});
