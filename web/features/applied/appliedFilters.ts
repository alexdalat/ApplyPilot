import {
  DAY_WINDOWS,
  type DayWindow,
  InvalidFilter,
  integerAtLeast,
  oneOf,
  type SearchParams,
  SORTS,
  type Sort,
  single,
} from "@/features/jobs/filters";

export const APPLIED_PATH = "/applied";
/** Stages of applied jobs in chip order: sent, then what email tracking heard back. */
export const APPLIED_STAGES = [
  "applied",
  "track_confirmation",
  "track_interview",
  "track_follow_up",
  "track_offer",
  "track_rejection",
  "track_ghosted",
] as const;
const PARAMS = new Set(["stage", "days", "sort", "q", "page"]);

export interface AppliedFilters {
  stage: string | null;
  /** Applied within this many days, today included; null for any day. */
  days: DayWindow | null;
  sort: Sort;
  query: string;
  page: number;
}

export const APPLIED_DEFAULTS: AppliedFilters = {
  stage: null,
  days: null,
  sort: "newest",
  query: "",
  page: 1,
};

/** Reads the Applied page query string; `stages` are the stage keys the snapshot defines. */
export function parseAppliedFilters(
  params: SearchParams,
  stages: readonly string[],
): AppliedFilters {
  for (const key of Object.keys(params))
    if (!PARAMS.has(key)) throw new InvalidFilter(`unknown parameter ${key}`);
  const stage = single(params, "stage");
  if (
    stage !== undefined &&
    !(
      (APPLIED_STAGES as readonly string[]).includes(stage) &&
      stages.includes(stage)
    )
  )
    throw new InvalidFilter(`unknown stage ${stage}`);
  const days = single(params, "days");
  const sort = single(params, "sort");
  const page = single(params, "page");
  return {
    stage: stage ?? APPLIED_DEFAULTS.stage,
    days:
      days === undefined
        ? APPLIED_DEFAULTS.days
        : oneOf(days, "days", DAY_WINDOWS),
    sort:
      sort === undefined ? APPLIED_DEFAULTS.sort : oneOf(sort, "sort", SORTS),
    query: single(params, "q")?.trim() ?? APPLIED_DEFAULTS.query,
    page:
      page === undefined
        ? APPLIED_DEFAULTS.page
        : integerAtLeast(page, "page", 1),
  };
}

/** Applied page URL for `current` with `changes` applied; defaults stay out of the query string. */
export function appliedHref(
  current: AppliedFilters,
  changes: Partial<AppliedFilters>,
): string {
  const next = { ...current, ...changes };
  const params = new URLSearchParams();
  if (next.stage) params.set("stage", next.stage);
  if (next.days !== null) params.set("days", String(next.days));
  if (next.sort !== APPLIED_DEFAULTS.sort) params.set("sort", next.sort);
  if (next.query) params.set("q", next.query);
  if (next.page !== APPLIED_DEFAULTS.page)
    params.set("page", String(next.page));
  const query = params.toString();
  return query ? `${APPLIED_PATH}?${query}` : APPLIED_PATH;
}
