import { describe, expect, it } from "vitest";
import { InvalidFilter } from "@/features/jobs/filters";
import {
  APPLIED_DEFAULTS,
  type AppliedFilters,
  appliedHref,
  parseAppliedFilters,
} from "./appliedFilters";

const STAGES = ["applied", "track_interview", "track_rejection", "scored"];

describe("parseAppliedFilters", () => {
  it("uses the defaults for an empty query", () => {
    expect(parseAppliedFilters({}, STAGES)).toEqual({
      stage: null,
      days: null,
      sort: "newest",
      query: "",
      page: 1,
    });
  });

  it("reads every parameter", () => {
    expect(
      parseAppliedFilters(
        {
          stage: "track_interview",
          days: "7",
          sort: "fit",
          q: " grist ",
          page: "2",
        },
        STAGES,
      ),
    ).toEqual({
      stage: "track_interview",
      days: 7,
      sort: "fit",
      query: "grist",
      page: 2,
    });
  });

  it.each([
    [{ stage: "scored" }],
    [{ stage: "nonsense" }],
    [{ days: "3" }],
    [{ sort: "score" }],
    [{ page: "0" }],
    [{ min: "8" }],
    [{ tab: "applied" }],
    [{ q: ["a", "b"] }],
  ])("rejects %j", (params) => {
    expect(() => parseAppliedFilters(params, STAGES)).toThrow(InvalidFilter);
  });
});

describe("appliedHref", () => {
  it("is the bare path at the defaults", () => {
    expect(appliedHref(APPLIED_DEFAULTS, {})).toBe("/applied");
  });

  it("round-trips through parseAppliedFilters", () => {
    const filters: AppliedFilters = {
      stage: "track_rejection",
      days: 30,
      sort: "fit",
      query: "data eng",
      page: 3,
    };
    const href = appliedHref(APPLIED_DEFAULTS, filters);
    const params = Object.fromEntries(new URLSearchParams(href.split("?")[1]));
    expect(parseAppliedFilters(params, STAGES)).toEqual(filters);
  });
});
