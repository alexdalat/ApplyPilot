import { TABS, type Tab } from "./types";

export const MIN_SCORE_OPTIONS = [0, 5, 6, 7, 8, 9, 10] as const;
export const DAY_WINDOWS = [1, 2, 7, 14, 30] as const;
export type DayWindow = (typeof DAY_WINDOWS)[number];
export const SORTS = ["newest", "fit"] as const;
export type Sort = (typeof SORTS)[number];

export interface PipelineFilters {
  tab: Tab;
  stage: string | null;
  minScore: number;
  /** Announced within this many days, today included; null for any day. */
  days: DayWindow | null;
  sort: Sort;
  query: string;
  page: number;
}

export function defaultFilters(minScore: number): PipelineFilters {
  return {
    tab: "active",
    stage: null,
    minScore,
    days: null,
    sort: "newest",
    query: "",
    page: 1,
  };
}

type SearchParams = Record<string, string | string[] | undefined>;

export class InvalidFilter extends Error {}

function single(params: SearchParams, key: string): string | undefined {
  const value = params[key];
  if (Array.isArray(value))
    throw new InvalidFilter(`${key} given more than once`);
  return value === "" ? undefined : value;
}

function integerAtLeast(raw: string, key: string, min: number): number {
  if (!/^\d+$/.test(raw) || Number(raw) < min)
    throw new InvalidFilter(`${key} must be an integer >= ${min}`);
  return Number(raw);
}

function oneOf<T extends string | number>(
  raw: string,
  key: string,
  allowed: readonly T[],
): T {
  const value = allowed.find((option) => String(option) === raw);
  if (value === undefined)
    throw new InvalidFilter(`${key} must be one of ${allowed.join(", ")}`);
  return value;
}

/** Reads the overview query string; `stages` are the stage keys the snapshot defines. */
export function parseFilters(
  params: SearchParams,
  defaults: PipelineFilters,
  stages: readonly string[],
): PipelineFilters {
  const tab = single(params, "tab");
  if (tab !== undefined && !(TABS as readonly string[]).includes(tab))
    throw new InvalidFilter(`unknown tab ${tab}`);
  const stage = single(params, "stage");
  if (stage !== undefined && !stages.includes(stage))
    throw new InvalidFilter(`unknown stage ${stage}`);
  const min = single(params, "min");
  const days = single(params, "days");
  const sort = single(params, "sort");
  const page = single(params, "page");
  return {
    tab: (tab as Tab | undefined) ?? defaults.tab,
    stage: stage ?? defaults.stage,
    minScore:
      min === undefined ? defaults.minScore : integerAtLeast(min, "min", 0),
    days: days === undefined ? defaults.days : oneOf(days, "days", DAY_WINDOWS),
    sort: sort === undefined ? defaults.sort : oneOf(sort, "sort", SORTS),
    query: single(params, "q")?.trim() ?? defaults.query,
    page: page === undefined ? defaults.page : integerAtLeast(page, "page", 1),
  };
}

/** Overview URL for `current` with `changes` applied; values equal to the defaults stay out of the query string. */
export function filtersHref(
  current: PipelineFilters,
  changes: Partial<PipelineFilters>,
  defaults: PipelineFilters,
): string {
  const next = { ...current, ...changes };
  const params = new URLSearchParams();
  if (next.tab !== defaults.tab) params.set("tab", next.tab);
  if (next.stage) params.set("stage", next.stage);
  if (next.minScore !== defaults.minScore)
    params.set("min", String(next.minScore));
  if (next.days !== null) params.set("days", String(next.days));
  if (next.sort !== defaults.sort) params.set("sort", next.sort);
  if (next.query) params.set("q", next.query);
  if (next.page !== defaults.page) params.set("page", String(next.page));
  const query = params.toString();
  return query ? `/?${query}` : "/";
}
