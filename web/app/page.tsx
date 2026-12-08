import Link from "next/link";
import { notFound } from "next/navigation";
import { Fragment, Suspense } from "react";
import { FilterBar } from "@/components/FilterBar";
import { JobCardView } from "@/components/JobCardView";
import { Loading } from "@/components/Loading";
import { dayLabel, localDay } from "@/shared/days";
import {
  defaultFilters,
  filtersHref,
  InvalidFilter,
  type PipelineFilters,
  parseFilters,
} from "@/lib/filters";
import { filterPipeline } from "@/lib/pipeline";
import { getPipeline, initialMinScore } from "@/lib/snapshot";
import { TABS, type Tab } from "@/lib/types";

const TAB_LABELS: Record<Tab, string> = {
  active: "Active",
  archive: "Archive",
  applied: "Applied",
  tracking: "Tracking",
};
const ACTIVE_STAGE_ORDER = [
  "needs_human",
  "apply_manually",
  "blocked_auth",
  "blocked_technical",
  "enriched",
  "scored_high",
  "manual_only",
  "tailored",
  "cover_ready",
];

export default function Page({ searchParams }: PageProps<"/">) {
  return (
    <Suspense fallback={<Loading />}>
      <Overview searchParams={searchParams} />
    </Suspense>
  );
}

function readFilters(
  params: Awaited<PageProps<"/">["searchParams"]>,
  defaults: PipelineFilters,
  stages: readonly string[],
): PipelineFilters {
  try {
    return parseFilters(params, defaults, stages);
  } catch (error) {
    if (error instanceof InvalidFilter) notFound();
    throw error;
  }
}

const TOUCH = "inline-flex min-h-10 items-center gap-1";

function chipClass(on: boolean): string {
  return `${TOUCH} rounded-full border px-3 text-[12.5px] ${on ? "border-accent bg-soft text-ink" : "border-transparent bg-soft text-muted hover:text-ink"}`;
}

async function Overview({
  searchParams,
}: Pick<PageProps<"/">, "searchParams">) {
  const params = await searchParams;
  const defaults = defaultFilters(initialMinScore());
  const snapshot = await getPipeline();
  const filters = readFilters(params, defaults, Object.keys(snapshot.stages));
  const now = new Date();
  const today = localDay(now);
  const view = filterPipeline(snapshot.jobs, filters, today);
  const href = (changes: Partial<PipelineFilters>) =>
    filtersHref(filters, { page: 1, ...changes }, defaults);
  const funnelMax = Math.max(1, ...snapshot.funnel.map((step) => step.count));
  const stageKeys = Object.keys(view.stageCounts).sort((a, b) => {
    const rank = (key: string) => {
      const i = ACTIVE_STAGE_ORDER.indexOf(key);
      return i === -1 ? ACTIVE_STAGE_ORDER.length : i;
    };
    return rank(a) - rank(b) || view.stageCounts[b] - view.stageCounts[a];
  });
  const updated = new Date(snapshot.generatedAt).toLocaleString();

  return (
    <main className="flex flex-col gap-5 px-3 py-6 sm:px-8">
      <section className="grid grid-cols-1 items-start gap-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:gap-6 rounded-[10px] border border-line bg-panel px-5 py-4">
        <div className="flex flex-col gap-1.5">
          {snapshot.funnel.map((step) => (
            <div
              key={step.label}
              className="grid grid-cols-[90px_1fr_auto] items-center sm:grid-cols-[110px_1fr_70px] gap-3 text-[12.5px]"
            >
              <span className="text-muted">{step.label}</span>
              <span className="h-2.5 overflow-hidden rounded bg-soft">
                <span
                  className="block h-full rounded"
                  style={{
                    width: `${Math.max((100 * step.count) / funnelMax, 1)}%`,
                    background: step.color,
                  }}
                />
              </span>
              <b className="text-right tabular-nums">
                {step.count.toLocaleString()}
              </b>
            </div>
          ))}
        </div>
        <div className="text-[12px] text-muted sm:text-right">
          Updated <span className="sm:block">{updated}</span>
        </div>
      </section>

      {/* An inset line instead of a border: overflow-x clips the -1px overlap a tab underline would need. */}
      <nav className="flex gap-1 overflow-x-auto shadow-[inset_0_-1px_0_var(--line)]">
        {TABS.map((tab) => (
          <Link
            key={tab}
            href={href({ tab, stage: null })}
            className={`${TOUCH} shrink-0 whitespace-nowrap border-b-2 px-3 text-[13px] font-medium ${tab === filters.tab ? "border-accent text-ink" : "border-transparent text-muted hover:text-ink"}`}
          >
            {TAB_LABELS[tab]}{" "}
            <span className="tabular-nums text-muted">
              {view.tabCounts[tab].toLocaleString()}
            </span>
          </Link>
        ))}
      </nav>

      <div className="flex flex-wrap items-center justify-between gap-3">
        {/* Search params keep this segment's state, so remount to reset the uncontrolled inputs to the URL after back/forward. */}
        <FilterBar
          key={`${filters.tab}|${filters.stage ?? ""}|${filters.minScore}|${filters.days ?? ""}|${filters.sort}|${filters.query}`}
          filters={filters}
        />
        <span className="text-[12.5px] text-muted tabular-nums">
          {view.matching.toLocaleString()} jobs
          {view.omitted > 0 &&
            ` · ${view.omitted.toLocaleString()} below min score`}
        </span>
      </div>

      <div className="flex flex-wrap gap-1.5">
        <Link
          href={href({ stage: null })}
          className={chipClass(filters.stage === null)}
        >
          All
        </Link>
        {stageKeys.map((stage) => (
          <Link
            key={stage}
            href={href({ stage })}
            className={chipClass(filters.stage === stage)}
          >
            {snapshot.stages[stage].label}{" "}
            <span className="tabular-nums">{view.stageCounts[stage]}</span>
          </Link>
        ))}
      </div>

      {view.jobs.length > 0 && (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,400px),1fr))] gap-3">
          {view.jobs.map((job, i) => (
            <Fragment key={job.url}>
              {filters.sort === "newest" &&
                job.announcedOn !== view.jobs[i - 1]?.announcedOn && (
                  <h2 className="col-span-full mt-2 border-b border-line pb-1 text-[13px] font-semibold text-muted first:mt-0">
                    {dayLabel(job.announcedOn, today)} ·{" "}
                    <span className="tabular-nums">
                      {view.dayCounts[job.announcedOn].toLocaleString()}
                    </span>
                  </h2>
                )}
              <JobCardView
                job={job}
                stage={snapshot.stages[job.stage]}
                now={now}
              />
            </Fragment>
          ))}
        </div>
      )}

      {view.pages > 1 && (
        <nav className="flex items-center justify-center gap-4 text-[13px]">
          {filters.page > 1 ? (
            <Link className={TOUCH} href={href({ page: filters.page - 1 })}>
              ← Previous
            </Link>
          ) : (
            <span />
          )}
          <span className="text-muted tabular-nums">
            Page {filters.page} of {view.pages}
          </span>
          {filters.page < view.pages ? (
            <Link className={TOUCH} href={href({ page: filters.page + 1 })}>
              Next →
            </Link>
          ) : (
            <span />
          )}
        </nav>
      )}
    </main>
  );
}
