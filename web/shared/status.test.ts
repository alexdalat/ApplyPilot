import { describe, expect, it } from "vitest";
import { summary } from "@/test/fixtures";
import {
  ACTIVE_POLL_MS,
  IDLE_POLL_MS,
  MAX_MISSED_POLLS,
  missedPolls,
  needsRerender,
  pollInterval,
  pollingGivesUp,
  refreshState,
  statsChanged,
} from "./status";

const SHOWN = 1_000;

describe("pollInterval", () => {
  it("polls fast while a run is active", () => {
    expect(pollInterval([summary({ status: "running" })], false)).toBe(
      ACTIVE_POLL_MS,
    );
  });

  it("polls fast while a start is pending, before any record shows", () => {
    expect(pollInterval([], true)).toBe(ACTIVE_POLL_MS);
  });

  it("polls slowly when every run has finished", () => {
    expect(
      pollInterval(
        [summary({ status: "succeeded" }), summary({ status: "failed" })],
        false,
      ),
    ).toBe(IDLE_POLL_MS);
  });
});

describe("needsRerender", () => {
  it("is true when the job list was rewritten", () => {
    expect(
      needsRerender(
        { snapshotAt: 2_000, statsAt: null, runs: [] },
        SHOWN,
        new Set(),
      ),
    ).toBe(true);
  });

  it("is true when a run seen active has finished", () => {
    const reply = {
      snapshotAt: SHOWN,
      statsAt: null,
      runs: [summary({ id: "r1", status: "succeeded" })],
    };
    expect(needsRerender(reply, SHOWN, new Set(["r1"]))).toBe(true);
  });

  it("is false while the run seen active is still going", () => {
    const reply = {
      snapshotAt: SHOWN,
      statsAt: null,
      runs: [summary({ id: "r1", status: "running" })],
    };
    expect(needsRerender(reply, SHOWN, new Set(["r1"]))).toBe(false);
  });

  it("is false for a run that had finished before it was first seen", () => {
    const reply = {
      snapshotAt: SHOWN,
      statsAt: null,
      runs: [summary({ id: "r1", status: "failed" })],
    };
    expect(needsRerender(reply, SHOWN, new Set())).toBe(false);
  });
});

describe("statsChanged", () => {
  it("is true when stats.json was rewritten", () => {
    expect(statsChanged(2_000, 1_000)).toBe(true);
  });

  it("is false when it was not", () => {
    expect(statsChanged(1_000, 1_000)).toBe(false);
  });

  it("is true when the first stats run wrote it", () => {
    expect(statsChanged(1_000, null)).toBe(true);
  });
});

describe("missed polls", () => {
  it("counts misses in a row and resets on a reply", () => {
    expect(missedPolls(2, false)).toBe(3);
    expect(missedPolls(3, true)).toBe(0);
  });

  it("gives up after five misses in a row", () => {
    expect(pollingGivesUp(MAX_MISSED_POLLS - 1)).toBe(false);
    expect(pollingGivesUp(MAX_MISSED_POLLS)).toBe(true);
  });
});

describe("refreshState", () => {
  it("is updating while a refresh run is active", () => {
    expect(
      refreshState([summary({ kind: "refresh", status: "running" })]),
    ).toEqual({ updating: true, failed: null });
  });

  it("shows why the newest refresh failed", () => {
    const runs = [
      summary({
        kind: "refresh",
        status: "failed",
        error: "OSError: disk full",
      }),
      summary({ kind: "refresh", status: "succeeded" }),
    ];
    expect(refreshState(runs)).toEqual({
      updating: false,
      failed: "OSError: disk full",
    });
  });

  it("forgets an older failure once a newer refresh succeeded", () => {
    const runs = [
      summary({ kind: "refresh", status: "succeeded" }),
      summary({
        kind: "refresh",
        status: "failed",
        error: "OSError: disk full",
      }),
    ];
    expect(refreshState(runs).failed).toBeNull();
  });

  it("ignores tailor runs", () => {
    const runs = [summary({ kind: "tailor", status: "failed", error: "x" })];
    expect(refreshState(runs)).toEqual({ updating: false, failed: null });
  });
});
