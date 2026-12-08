import { withinDays } from "@/shared/days";
import type { JobCard } from "@/shared/types";
import { JOB_TABS, type JobFilters, type JobTab } from "./filters";

export const PAGE_SIZE = 60;
const SEARCH_FIELDS = [
  "title",
  "company",
  "site",
  "location",
  "keywords",
] as const;

export interface JobsView {
  tabCounts: Record<JobTab, number>;
  stageCounts: Record<string, number>;
  omitted: number;
  matching: number;
  pages: number;
  jobs: JobCard[];
  /** Jobs of the tab with a resume, before the stage filter. */
  resumeReady: number;
  /** Matching jobs per `announcedOn` day, across every page. */
  dayCounts: Record<string, number>;
}

/** Jobs past scoring stay listed whatever the minimum, so a job in hand never drops out of view. */
export function passesMinScore(job: JobCard, minScore: number): boolean {
  return (
    minScore <= 0 ||
    job.alwaysShown ||
    (job.score !== null && job.score >= minScore)
  );
}

/** Whether a lowercased search term appears in the card's title, company, site, location or keywords. */
export function matchesQuery(job: JobCard, needle: string): boolean {
  return SEARCH_FIELDS.some((field) =>
    job[field].toLocaleLowerCase().includes(needle),
  );
}

// The snapshot array is reused until its file changes, so its newest-first order is sorted once per snapshot.
const newestOrders = new WeakMap<JobCard[], JobCard[]>();

function laterFirst(a: string, b: string): number {
  if (a === b) return 0;
  return a < b ? 1 : -1;
}

/** Latest `announcedOn` first, then higher score (unscored last), then snapshot order. */
export function newestFirst(jobs: JobCard[]): JobCard[] {
  const cached = newestOrders.get(jobs);
  if (cached) return cached;
  const order = jobs
    .map((job, index) => ({ job, index }))
    .sort(
      (a, b) =>
        laterFirst(a.job.announcedOn, b.job.announcedOn) ||
        (b.job.score ?? -1) - (a.job.score ?? -1) ||
        a.index - b.index,
    )
    .map(({ job }) => job);
  newestOrders.set(jobs, order);
  return order;
}

/**
 * Search, the posted window and the score gate shape every count; the resume chip narrows the stage counts
 * and the list, the stage filter only the list.
 * `today` is the host's local date.
 */
export function filterJobs(
  jobs: JobCard[],
  filters: JobFilters,
  today: string,
  pageSize = PAGE_SIZE,
): JobsView {
  const tabCounts = Object.fromEntries(
    JOB_TABS.map((tab) => [tab, 0]),
  ) as Record<JobTab, number>;
  // The selected stage keeps its chip at 0, so the filter that emptied the list stays visible.
  const stageCounts: Record<string, number> =
    filters.stage === null ? {} : { [filters.stage]: 0 };
  const dayCounts: Record<string, number> = {};
  const needle = filters.query.toLocaleLowerCase();
  const selected: JobCard[] = [];
  let omitted = 0;
  let resumeReady = 0;
  const ordered = filters.sort === "newest" ? newestFirst(jobs) : jobs;
  for (const job of ordered) {
    if (job.tab === "applied") continue;
    if (needle && !matchesQuery(job, needle)) continue;
    if (
      filters.days !== null &&
      !withinDays(job.announcedOn, filters.days, today)
    )
      continue;
    if (!passesMinScore(job, filters.minScore)) {
      omitted += 1;
      continue;
    }
    tabCounts[job.tab] += 1;
    if (job.tab !== filters.tab) continue;
    if (job.resume) resumeReady += 1;
    else if (filters.resumeReady) continue;
    stageCounts[job.stage] = (stageCounts[job.stage] ?? 0) + 1;
    if (filters.stage !== null && job.stage !== filters.stage) continue;
    selected.push(job);
    dayCounts[job.announcedOn] = (dayCounts[job.announcedOn] ?? 0) + 1;
  }
  const start = (filters.page - 1) * pageSize;
  return {
    tabCounts,
    stageCounts,
    omitted,
    matching: selected.length,
    pages: Math.max(1, Math.ceil(selected.length / pageSize)),
    jobs: selected.slice(start, start + pageSize),
    resumeReady,
    dayCounts,
  };
}
