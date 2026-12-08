import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { initialMinScore } from "@/server/env";
import { getPipeline } from "@/server/snapshot";
import { localDay } from "@/shared/days";
import { Pager } from "@/ui/Pager";
import { TOUCH } from "@/ui/styles";
import { FilterBar } from "./FilterBar";
import { filterJobs } from "./filterJobs";
import {
  defaultFilters,
  filtersHref,
  InvalidFilter,
  JOB_TABS,
  type JobFilters,
  type JobTab,
  lastPageRedirect,
  parseFilters,
} from "./filters";
import { JobList } from "./JobList";
import { StageChips } from "./StageChips";

type SearchParams = Record<string, string | string[] | undefined>;

const TAB_LABELS: Record<JobTab, string> = {
  active: "Active",
  archive: "Archive",
};

function readFilters(
  params: SearchParams,
  defaults: JobFilters,
  stages: readonly string[],
): JobFilters {
  try {
    return parseFilters(params, defaults, stages);
  } catch (error) {
    if (error instanceof InvalidFilter) notFound();
    throw error;
  }
}

export async function JobsPage({
  searchParams,
}: {
  searchParams: Promise<SearchParams>;
}) {
  const params = await searchParams;
  const defaults = defaultFilters(initialMinScore());
  const snapshot = await getPipeline();
  const filters = readFilters(params, defaults, Object.keys(snapshot.stages));
  const now = new Date();
  const today = localDay(now);
  const view = filterJobs(snapshot.jobs, filters, today);
  const past = lastPageRedirect(filters, view.pages, defaults);
  if (past) redirect(past);
  const href = (changes: Partial<JobFilters>) =>
    filtersHref(filters, { page: 1, ...changes }, defaults);
  const pageHref = (page: number) => filtersHref(filters, { page }, defaults);

  return (
    <main className="flex flex-col gap-3 px-3 py-4 sm:px-8 sm:py-5">
      {/* An inset line instead of a border: overflow-x clips the -1px overlap a tab underline would need. */}
      <nav className="flex gap-1 overflow-x-auto shadow-[inset_0_-1px_0_var(--line)]">
        {JOB_TABS.map((tab) => (
          <Link
            key={tab}
            href={href({ tab, stage: null })}
            aria-current={tab === filters.tab ? "page" : undefined}
            className={`${TOUCH} shrink-0 gap-1.5 whitespace-nowrap border-b-2 px-3 text-[13.5px] font-medium ${tab === filters.tab ? "border-accent text-ink" : "border-transparent text-muted hover:text-ink"}`}
          >
            {TAB_LABELS[tab]}
            <span className="tabular-nums text-muted">
              {view.tabCounts[tab].toLocaleString()}
            </span>
          </Link>
        ))}
      </nav>

      <div className="flex flex-wrap items-center justify-between gap-3">
        {/* Search params keep this segment's state, so remount to reset the uncontrolled inputs to the URL after back/forward. */}
        <FilterBar
          key={`${filters.tab}|${filters.stage ?? ""}|${filters.minScore}|${filters.days ?? ""}|${filters.sort}|${filters.query}|${filters.resumeReady}`}
          filters={filters}
        />
        <span className="text-[12.5px] text-muted tabular-nums">
          {view.matching.toLocaleString()} jobs
          {view.omitted > 0 &&
            ` · ${view.omitted.toLocaleString()} below min score`}
        </span>
      </div>

      <StageChips
        counts={view.stageCounts}
        stages={snapshot.stages}
        selected={filters.stage}
        href={(stage) => href({ stage })}
        resume={{
          on: filters.resumeReady,
          count: view.resumeReady,
          href: href({ resumeReady: !filters.resumeReady }),
        }}
      />

      <Pager page={filters.page} pages={view.pages} href={pageHref} />
      <JobList
        jobs={view.jobs}
        stages={snapshot.stages}
        dayCounts={filters.sort === "newest" ? view.dayCounts : null}
        today={today}
        now={now}
      />
      <Pager page={filters.page} pages={view.pages} href={pageHref} />
    </main>
  );
}
