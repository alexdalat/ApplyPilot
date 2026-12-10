import { connection } from "next/server";
import type { ReactNode } from "react";
import { getStats, getStatsError, statsWrittenAt } from "@/server/snapshot";
import { localDay } from "@/shared/days";
import type { Stats } from "@/shared/types";
import { EmptyState } from "@/ui/EmptyState";
import { Section } from "@/ui/Section";
import { AppliedCalendar } from "./AppliedCalendar";
import { Attempts } from "./Attempts";
import { Conversion } from "./Conversion";
import { Employers } from "./Employers";
import { NextRuns } from "./NextRuns";
import { StatsWatcher } from "./StatsWatcher";
import { clock, isStale, percent } from "./stats";
import { WeekOutcomes } from "./WeekOutcomes";

function Tile({
  label,
  value,
  note,
}: {
  label: string;
  value: string;
  note?: string;
}) {
  return (
    <div className="flex flex-col rounded-lg border border-line px-3 py-2">
      <span className="text-[12px] text-muted">{label}</span>
      <b className="text-[18px] tabular-nums">{value}</b>
      {note && (
        <span className="text-[12px] text-muted tabular-nums">{note}</span>
      )}
    </div>
  );
}

function Totals({ stats }: { stats: Stats }) {
  const { totals } = stats;
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
      <Tile
        label="Applied"
        value={totals.applied.toLocaleString()}
        note={`Auto ${totals.auto} · By hand ${totals.hand}`}
      />
      <Tile
        label="Replied"
        value={totals.replied.toLocaleString()}
        note={percent(totals.replied, totals.applied) ?? undefined}
      />
      <Tile label="Interviews" value={totals.interviews.toLocaleString()} />
      <Tile label="Offers" value={totals.offers.toLocaleString()} />
      <Tile
        label="Posted → applied"
        value={
          stats.postedToAppliedDays === null
            ? "–"
            : `${stats.postedToAppliedDays} d`
        }
        note="median"
      />
    </div>
  );
}

function Sections({ stats, now }: { stats: Stats; now: Date }): ReactNode {
  return (
    <>
      <Section title="Next runs">
        <NextRuns stats={stats} now={now} />
      </Section>
      <Section title="Applied">
        <Totals stats={stats} />
        <AppliedCalendar days={stats.days} today={localDay(now)} />
      </Section>
      <Section title="Outcomes by week">
        {stats.weeks.length === 0 ? (
          <EmptyState>No applications yet</EmptyState>
        ) : (
          <WeekOutcomes weeks={stats.weeks} legend={stats.outcomes} />
        )}
      </Section>
      <Section title="Last 30 days">
        <Attempts attempts={stats.attempts} />
      </Section>
      <Section title="Conversion">
        <Conversion conversion={stats.conversion} />
      </Section>
      <Section title="Employers">
        {stats.employers.length === 0 ? (
          <EmptyState>No applications yet</EmptyState>
        ) : (
          <Employers employers={stats.employers} />
        )}
      </Section>
    </>
  );
}

export async function StatsPage() {
  await connection();
  const [stats, failure, writtenAt] = await Promise.all([
    getStats(),
    getStatsError(),
    statsWrittenAt(),
  ]);
  const now = new Date();
  const stale = stats !== null && isStale(stats.generatedAt, now);
  return (
    <main className="mx-auto flex w-full max-w-5xl flex-col gap-4 px-3 py-4 sm:px-8 sm:py-5">
      <StatsWatcher shownStatsAt={writtenAt} />
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h1 className="text-[18px] font-semibold">Stats</h1>
        {stats && (
          <span className={`text-[12.5px] ${stale ? "text-gd" : "text-muted"}`}>
            Updated {clock(stats.generatedAt)}
            {stale && " · stale"}
          </span>
        )}
      </div>
      {failure && (
        <p className="text-[12.5px] text-gd wrap-anywhere">
          Stats update failed: {failure.error}
        </p>
      )}
      {stats === null ? (
        <EmptyState>Not computed yet</EmptyState>
      ) : (
        <Sections stats={stats} now={now} />
      )}
    </main>
  );
}
