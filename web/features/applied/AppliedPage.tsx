import { notFound, redirect } from "next/navigation";
import { InvalidFilter, type SearchParams } from "@/features/jobs/filters";
import { JobList } from "@/features/jobs/JobList";
import { getPipeline } from "@/server/snapshot";
import { relativeAge } from "@/shared/age";
import { localDay } from "@/shared/days";
import type { JobCard } from "@/shared/types";
import { Chip } from "@/ui/Chip";
import { Pager } from "@/ui/Pager";
import { AppliedFilterBar } from "./AppliedFilterBar";
import {
  APPLIED_STAGES,
  type AppliedFilters,
  appliedHref,
  parseAppliedFilters,
} from "./appliedFilters";
import { appliedDay, filterApplied } from "./filterApplied";

function readFilters(
  params: SearchParams,
  stages: readonly string[],
): AppliedFilters {
  try {
    return parseAppliedFilters(params, stages);
  } catch (error) {
    if (error instanceof InvalidFilter) notFound();
    throw error;
  }
}

export async function AppliedPage({
  searchParams,
}: {
  searchParams: Promise<SearchParams>;
}) {
  const params = await searchParams;
  const snapshot = await getPipeline();
  const filters = readFilters(params, Object.keys(snapshot.stages));
  const now = new Date();
  const today = localDay(now);
  const view = filterApplied(snapshot.jobs, filters, today);
  if (filters.page > view.pages)
    redirect(appliedHref(filters, { page: view.pages }));
  const href = (changes: Partial<AppliedFilters>) =>
    appliedHref(filters, { page: 1, ...changes });
  const pageHref = (page: number) => appliedHref(filters, { page });
  const ageOf = (job: JobCard) =>
    `applied ${relativeAge(job.appliedAt as string, now)}`;

  return (
    <main className="flex flex-col gap-3 px-3 py-4 sm:px-8 sm:py-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <AppliedFilterBar
          key={`${filters.stage ?? ""}|${filters.days ?? ""}|${filters.sort}|${filters.query}`}
          filters={filters}
        />
        <span className="text-[12.5px] text-muted tabular-nums">
          {view.matching.toLocaleString()} applied
        </span>
      </div>
      <div className="flex flex-wrap gap-1.5">
        <Chip href={href({ stage: null })} on={filters.stage === null}>
          All
        </Chip>
        {APPLIED_STAGES.filter((stage) => stage in view.stageCounts).map(
          (stage) => (
            <Chip
              key={stage}
              href={href({ stage })}
              on={filters.stage === stage}
              count={view.stageCounts[stage]}
            >
              {snapshot.stages[stage].label}
            </Chip>
          ),
        )}
      </div>
      <Pager page={filters.page} pages={view.pages} href={pageHref} />
      <JobList
        jobs={view.jobs}
        stages={snapshot.stages}
        dayCounts={filters.sort === "newest" ? view.dayCounts : null}
        today={today}
        now={now}
        dayOf={appliedDay}
        ageOf={ageOf}
      />
      <Pager page={filters.page} pages={view.pages} href={pageHref} />
    </main>
  );
}
