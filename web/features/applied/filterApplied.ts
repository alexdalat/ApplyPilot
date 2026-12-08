import { matchesQuery, PAGE_SIZE } from "@/features/jobs/filterJobs";
import { localDay, withinDays } from "@/shared/days";
import type { JobCard } from "@/shared/types";
import type { AppliedFilters } from "./appliedFilters";

export interface AppliedView {
  stageCounts: Record<string, number>;
  matching: number;
  pages: number;
  jobs: JobCard[];
  /** Matching jobs per applied day, across every page. */
  dayCounts: Record<string, number>;
}

function appliedTime(job: JobCard): number {
  if (job.appliedAt === null)
    throw new Error(`applied job ${job.url} has no appliedAt`);
  return Date.parse(job.appliedAt);
}

/** The host-local day the application went out. */
export function appliedDay(job: JobCard): string {
  return localDay(new Date(appliedTime(job)));
}

// The snapshot array is reused until its file changes, so the applied-first order is sorted once per snapshot.
const latestOrders = new WeakMap<JobCard[], JobCard[]>();

function latestApplied(jobs: JobCard[]): JobCard[] {
  const cached = latestOrders.get(jobs);
  if (cached) return cached;
  const order = jobs
    .filter((job) => job.tab === "applied")
    .map((job) => ({ job, at: appliedTime(job) }))
    .sort((a, b) => b.at - a.at)
    .map(({ job }) => job);
  latestOrders.set(jobs, order);
  return order;
}

/** Search and the applied window shape every count; the stage filter narrows only the list. */
export function filterApplied(
  jobs: JobCard[],
  filters: AppliedFilters,
  today: string,
  pageSize = PAGE_SIZE,
): AppliedView {
  const ordered =
    filters.sort === "newest"
      ? latestApplied(jobs)
      : jobs.filter((job) => job.tab === "applied");
  const stageCounts: Record<string, number> =
    filters.stage === null ? {} : { [filters.stage]: 0 };
  const dayCounts: Record<string, number> = {};
  const needle = filters.query.toLocaleLowerCase();
  const selected: JobCard[] = [];
  for (const job of ordered) {
    if (needle && !matchesQuery(job, needle)) continue;
    const day = appliedDay(job);
    if (filters.days !== null && !withinDays(day, filters.days, today))
      continue;
    stageCounts[job.stage] = (stageCounts[job.stage] ?? 0) + 1;
    if (filters.stage !== null && job.stage !== filters.stage) continue;
    selected.push(job);
    dayCounts[day] = (dayCounts[day] ?? 0) + 1;
  }
  const start = (filters.page - 1) * pageSize;
  return {
    stageCounts,
    matching: selected.length,
    pages: Math.max(1, Math.ceil(selected.length / pageSize)),
    jobs: selected.slice(start, start + pageSize),
    dayCounts,
  };
}
