import { describe, expect, it } from "vitest";
import {
  defaultFilters,
  filtersHref,
  InvalidFilter,
  type JobFilters,
  lastPageRedirect,
  parseFilters,
} from "./filters";

const defaults = defaultFilters(7);
const STAGES = ["scored", "scored_high", "manual_only", "track_offer"];

describe("parseFilters", () => {
  it("uses the defaults, including the launch min score, for an empty query", () => {
    expect(parseFilters({}, defaults, STAGES)).toEqual({
      tab: "active",
      stage: null,
      minScore: 7,
      days: null,
      sort: "newest",
      query: "",
      page: 1,
      resumeReady: false,
    });
  });

  it("reads every parameter", () => {
    const params = {
      tab: "archive",
      stage: "scored",
      min: "0",
      days: "14",
      sort: "fit",
      q: "  grist ",
      page: "3",
      resume: "1",
    };
    expect(parseFilters(params, defaults, STAGES)).toEqual({
      tab: "archive",
      stage: "scored",
      minScore: 0,
      days: 14,
      sort: "fit",
      query: "grist",
      page: 3,
      resumeReady: true,
    });
  });

  it("treats empty fields, as the filter form submits them, as the defaults", () => {
    const parsed = parseFilters(
      { q: "", days: "", sort: "" },
      defaults,
      STAGES,
    );
    expect(parsed.query).toBe("");
    expect(parsed.days).toBeNull();
    expect(parsed.sort).toBe("newest");
  });

  it.each([
    [{ tab: "everything" }],
    [{ tab: "tracking" }],
    [{ tab: "applied" }],
    [{ stage: "nonsense" }],
    [{ min: "-1" }],
    [{ min: "7.5" }],
    [{ days: "3" }],
    [{ days: "0" }],
    [{ days: "week" }],
    [{ sort: "score" }],
    [{ page: "0" }],
    [{ page: "two" }],
    [{ tab: ["active", "archive"] }],
    [{ resume: "0" }],
    [{ resume: "yes" }],
  ])("rejects %j", (params) => {
    expect(() => parseFilters(params, defaults, STAGES)).toThrow(InvalidFilter);
  });
});

describe("filtersHref", () => {
  it("is the bare path when everything is at its default", () => {
    expect(filtersHref(defaults, {}, defaults)).toBe("/");
  });

  it("keeps a min score of 0 when the launch default is higher", () => {
    expect(filtersHref(defaults, { minScore: 0 }, defaults)).toBe("/?min=0");
  });

  it("writes a posted window and the best-fit sort", () => {
    expect(filtersHref(defaults, { days: 2, sort: "fit" }, defaults)).toBe(
      "/?days=2&sort=fit",
    );
  });

  it("round-trips through parseFilters", () => {
    const filters: JobFilters = {
      tab: "archive",
      stage: "scored",
      minScore: 9,
      days: 7,
      sort: "fit",
      query: "data eng",
      page: 2,
      resumeReady: true,
    };
    const href = filtersHref(defaults, filters, defaults);
    const params = Object.fromEntries(new URLSearchParams(href.slice(2)));
    expect(parseFilters(params, defaults, STAGES)).toEqual(filters);
  });
});

describe("filtersHref resume ready", () => {
  it("writes resume=1 only when the chip is on", () => {
    expect(filtersHref(defaults, { resumeReady: true }, defaults)).toBe(
      "/?resume=1",
    );
    expect(filtersHref(defaults, { resumeReady: false }, defaults)).toBe("/");
  });
});

describe("lastPageRedirect", () => {
  it("sends a page past the end to the last page, keeping the other filters", () => {
    const current = {
      ...defaults,
      tab: "archive" as const,
      query: "rust",
      page: 9,
    };
    expect(lastPageRedirect(current, 3, defaults)).toBe(
      "/?tab=archive&q=rust&page=3",
    );
  });

  it("sends a page past a single page to the bare list", () => {
    expect(lastPageRedirect({ ...defaults, page: 2 }, 1, defaults)).toBe("/");
  });

  it("is null for the last page itself", () => {
    expect(lastPageRedirect({ ...defaults, page: 3 }, 3, defaults)).toBeNull();
  });
});
