import type { PipelineFilters } from "./filters";
import { type JobCard, TABS, type Tab } from "./types";

export const PAGE_SIZE = 60;
const SEARCH_FIELDS = ["title", "company", "site", "location"] as const;

export interface PipelineView {
  tabCounts: Record<Tab, number>;
  stageCounts: Record<string, number>;
  omitted: number;
  matching: number;
  pages: number;
  jobs: JobCard[];
}

/** Jobs past scoring stay listed whatever the minimum, so the Applied and Tracking tabs never go empty. */
export function passesMinScore(job: JobCard, minScore: number): boolean {
  return (
    minScore <= 0 ||
    job.alwaysShown ||
    (job.score !== null && job.score >= minScore)
  );
}

function matchesQuery(job: JobCard, needle: string): boolean {
  return SEARCH_FIELDS.some((field) =>
    job[field].toLocaleLowerCase().includes(needle),
  );
}

/** Tab and stage counts reflect the score gate; the job list is one page of the selected tab, stage and search. */
export function filterPipeline(
  jobs: JobCard[],
  filters: PipelineFilters,
  pageSize = PAGE_SIZE,
): PipelineView {
  const tabCounts = Object.fromEntries(TABS.map((tab) => [tab, 0])) as Record<
    Tab,
    number
  >;
  const stageCounts: Record<string, number> = {};
  const needle = filters.query.toLocaleLowerCase();
  const selected: JobCard[] = [];
  let omitted = 0;
  for (const job of jobs) {
    if (!passesMinScore(job, filters.minScore)) {
      omitted += 1;
      continue;
    }
    tabCounts[job.tab] += 1;
    if (job.tab !== filters.tab) continue;
    stageCounts[job.stage] = (stageCounts[job.stage] ?? 0) + 1;
    if (
      (filters.stage === null || job.stage === filters.stage) &&
      (!needle || matchesQuery(job, needle))
    ) {
      selected.push(job);
    }
  }
  const start = (filters.page - 1) * pageSize;
  return {
    tabCounts,
    stageCounts,
    omitted,
    matching: selected.length,
    pages: Math.max(1, Math.ceil(selected.length / pageSize)),
    jobs: selected.slice(start, start + pageSize),
  };
}
