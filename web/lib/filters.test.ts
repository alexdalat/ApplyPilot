import { describe, expect, it } from "vitest";
import {
  defaultFilters,
  filtersHref,
  InvalidFilter,
  parseFilters,
} from "./filters";

const defaults = defaultFilters(7);

describe("parseFilters", () => {
  it("uses the defaults, including the launch min score, for an empty query", () => {
    expect(parseFilters({}, defaults)).toEqual({
      tab: "active",
      stage: null,
      minScore: 7,
      query: "",
      page: 1,
    });
  });

  it("reads every parameter", () => {
    const params = {
      tab: "archive",
      stage: "scored",
      min: "0",
      q: "  grist ",
      page: "3",
    };
    expect(parseFilters(params, defaults)).toEqual({
      tab: "archive",
      stage: "scored",
      minScore: 0,
      query: "grist",
      page: 3,
    });
  });

  it("treats an empty search box as no search", () => {
    expect(parseFilters({ q: "" }, defaults).query).toBe("");
  });

  it.each([
    [{ tab: "everything" }],
    [{ min: "-1" }],
    [{ min: "7.5" }],
    [{ page: "0" }],
    [{ page: "two" }],
    [{ tab: ["active", "archive"] }],
  ])("rejects %j", (params) => {
    expect(() => parseFilters(params, defaults)).toThrow(InvalidFilter);
  });
});

describe("filtersHref", () => {
  it("is the bare path when everything is at its default", () => {
    expect(filtersHref(defaults, {}, defaults)).toBe("/");
  });

  it("keeps a min score of 0 when the launch default is higher", () => {
    expect(filtersHref(defaults, { minScore: 0 }, defaults)).toBe("/?min=0");
  });

  it("round-trips through parseFilters", () => {
    const filters = {
      tab: "tracking",
      stage: "track_offer",
      minScore: 9,
      query: "data eng",
      page: 2,
    } as const;
    const href = filtersHref(defaults, filters, defaults);
    const params = Object.fromEntries(new URLSearchParams(href.slice(2)));
    expect(parseFilters(params, defaults)).toEqual(filters);
  });
});
