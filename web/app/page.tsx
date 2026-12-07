import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { FilterBar } from "@/components/FilterBar";
import { JobCardView } from "@/components/JobCardView";
import { Loading } from "@/components/Loading";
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
): PipelineFilters {
  try {
    return parseFilters(params, defaults);
  } catch (error) {
    if (error instanceof InvalidFilter) notFound();
    throw error;
  }
}

function chipClass(on: boolean): string {
  return `rounded-full border px-2.5 py-0.5 text-[12.5px] ${on ? "border-accent bg-soft text-ink" : "border-transparent bg-soft text-muted hover:text-ink"}`;
}

async function Overview({
  searchParams,
}: Pick<PageProps<"/">, "searchParams">) {
  const params = await searchParams;
  const defaults = defaultFilters(initialMinScore());
  const filters = readFilters(params, defaults);
  const snapshot = await getPipeline();
  const view = filterPipeline(snapshot.jobs, filters);
  const now = new Date();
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
    <main className="flex flex-col gap-5 px-8 py-6">
      <section className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-6 rounded-[10px] border border-line bg-panel px-5 py-4">
        <div className="flex flex-col gap-1.5">
          {snapshot.funnel.map((step) => (
            <div
              key={step.label}
              className="grid grid-cols-[110px_1fr_70px] items-center gap-3 text-[12.5px]"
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
        <div className="text-right text-[12px] text-muted">
          Updated
          <br />
          {updated}
        </div>
      </section>

      <nav className="flex gap-1 border-b border-line">
        {TABS.map((tab) => (
          <Link
            key={tab}
            href={href({ tab, stage: null })}
            className={`-mb-px border-b-2 px-3 py-1.5 text-[13px] font-medium ${tab === filters.tab ? "border-accent text-ink" : "border-transparent text-muted hover:text-ink"}`}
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
          key={`${filters.tab}|${filters.stage ?? ""}|${filters.minScore}|${filters.query}`}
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

      <div className="grid grid-cols-[repeat(auto-fill,minmax(400px,1fr))] gap-3">
        {view.jobs.map((job) => (
          <JobCardView
            key={job.url}
            job={job}
            stage={snapshot.stages[job.stage]}
            now={now}
          />
        ))}
      </div>

      {view.pages > 1 && (
        <nav className="flex items-center justify-center gap-4 text-[13px]">
          {filters.page > 1 ? (
            <Link href={href({ page: filters.page - 1 })}>← Previous</Link>
          ) : (
            <span />
          )}
          <span className="text-muted tabular-nums">
            Page {filters.page} of {view.pages}
          </span>
          {filters.page < view.pages ? (
            <Link href={href({ page: filters.page + 1 })}>Next →</Link>
          ) : (
            <span />
          )}
        </nav>
      )}
    </main>
  );
}
