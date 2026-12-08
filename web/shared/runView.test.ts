import { describe, expect, it } from "vitest";
import { makeRun, summary } from "@/test/fixtures";
import {
  activeRunFor,
  effectiveStatus,
  failureReason,
  lastOutcomeFor,
  runLine,
  runTimes,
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

  it("clears the step of a run whose process died, so it no longer reads as working", () => {
    const died = makeRun({ status: "running", step: "Tailoring" });
    const live = makeRun({ status: "running", step: "Tailoring" });

    expect(summarizeRuns([died], HEARTBEAT_MS + 60_000)[0].step).toBeNull();
    expect(summarizeRuns([live], HEARTBEAT_MS)[0].step).toBe("Tailoring");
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

describe("lastOutcomeFor", () => {
  it("is the run that finished last, though another was submitted after it", () => {
    const runs = [
      summary({
        id: "refused",
        jobId: "j1",
        status: "failed",
        error: "Already being tailored: https://example.com/job/1",
        createdAt: "2026-12-07T15:00:05.000+00:00",
        finishedAt: "2026-12-07T15:00:06.000+00:00",
      }),
      summary({
        id: "retailored",
        jobId: "j1",
        status: "succeeded",
        createdAt: "2026-12-07T15:00:00.000+00:00",
        finishedAt: "2026-12-07T15:00:40.000+00:00",
      }),
    ];
    expect(lastOutcomeFor(runs, "j1")?.id).toBe("retailored");
  });

  it("dates a run whose process died by its last heartbeat", () => {
    const runs = [
      summary({
        id: "died",
        jobId: "j1",
        status: "interrupted",
        finishedAt: null,
        heartbeatAt: "2026-12-07T15:01:00.000+00:00",
      }),
      summary({
        id: "earlier",
        jobId: "j1",
        status: "succeeded",
        finishedAt: "2026-12-07T15:00:30.000+00:00",
      }),
    ];
    expect(lastOutcomeFor(runs, "j1")?.id).toBe("died");
  });

  it("ignores active runs and other jobs' runs", () => {
    const runs = [
      summary({ id: "live", jobId: "j1", status: "running" }),
      summary({
        id: "other",
        jobId: "j2",
        status: "failed",
        finishedAt: "2026-12-07T16:00:00.000+00:00",
      }),
    ];
    expect(lastOutcomeFor(runs, "j1")).toBeUndefined();
  });
});

describe("runLine", () => {
  it("names a tailoring run's step once", () => {
    expect(runLine(summary({ kind: "tailor", step: "Tailoring" }))).toBe(
      "Tailoring",
    );
  });

  it("names the kind and the step when they differ", () => {
    expect(runLine(summary({ kind: "retailor", step: "Tailoring" }))).toBe(
      "Re-tailoring: Tailoring",
    );
    expect(runLine(summary({ kind: "tailor", step: "Queued" }))).toBe(
      "Tailoring: Queued",
    );
  });

  it("gives a finished run's reason after the action it belongs to", () => {
    const run = summary({
      kind: "retailor",
      status: "failed",
      step: null,
      error: "Kept the previous resume: failed_fit: 2 pages",
    });
    expect(runLine(run)).toBe(
      "Re-tailor: Kept the previous resume: failed_fit: 2 pages",
    );
  });

  it("gives a succeeded run's notice", () => {
    const run = summary({
      status: "succeeded",
      step: null,
      notice: "Cover letter failed: timeout",
    });
    expect(runLine(run)).toBe("Tailor: Cover letter failed: timeout");
  });

  it("is null for a run that succeeded with nothing to say", () => {
    expect(runLine(summary({ status: "succeeded", step: null }))).toBeNull();
  });
});

describe("runTimes", () => {
  it("dates a waiting run by when it was queued, not as started", () => {
    const run = summary({ status: "waiting", step: "Queued", startedAt: null });
    expect(runTimes(run)).toEqual([
      { label: "Queued", at: "2026-12-07T15:00:00.000+00:00" },
    ]);
  });

  it("gives a finished run its start and finish", () => {
    const run = summary({
      status: "succeeded",
      finishedAt: "2026-12-07T15:02:00.000+00:00",
    });
    expect(runTimes(run)).toEqual([
      { label: "Started", at: "2026-12-07T15:00:01.000+00:00" },
      { label: "Finished", at: "2026-12-07T15:02:00.000+00:00" },
    ]);
  });

  it("dates a run refused before it started by its queueing and its end", () => {
    const run = summary({
      status: "failed",
      startedAt: null,
      finishedAt: "2026-12-07T15:00:02.000+00:00",
    });
    expect(runTimes(run)).toEqual([
      { label: "Queued", at: "2026-12-07T15:00:00.000+00:00" },
      { label: "Finished", at: "2026-12-07T15:00:02.000+00:00" },
    ]);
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
