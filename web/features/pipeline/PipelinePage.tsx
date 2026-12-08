import Link from "next/link";
import { connection } from "next/server";
import { getActivity, getPipeline } from "@/server/snapshot";
import { localDay } from "@/shared/days";
import { jobHref } from "@/shared/names";
import { EmptyState } from "@/ui/EmptyState";
import { Section } from "@/ui/Section";
import { ActivityTable } from "./ActivityTable";
import { Funnel } from "./Funnel";
import { formatTime } from "./format";
import { Timers } from "./Timers";

const NEEDS_HUMAN = "needs_human";
const ACTIVITY_VERSION = 1;

export async function PipelinePage() {
  await connection();
  const [snapshot, activity] = await Promise.all([
    getPipeline(),
    getActivity(),
  ]);
  if (activity.version !== ACTIVITY_VERSION)
    throw new Error(
      `activity.json is version ${activity.version}, the dashboard reads ${ACTIVITY_VERSION}; press Refresh`,
    );
  const needsHuman = snapshot.jobs.filter((job) => job.stage === NEEDS_HUMAN);
  const today = localDay(new Date());

  return (
    <main className="mx-auto flex w-full max-w-5xl flex-col gap-4 px-3 py-4 sm:px-8 sm:py-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h1 className="text-[18px] font-semibold">Pipeline</h1>
        <span className="text-[12.5px] text-muted">
          Updated {formatTime(snapshot.generatedAt)}
        </span>
      </div>
      <Section title="Funnel">
        <Funnel steps={snapshot.funnel} />
      </Section>
      <Section title="Timers">
        <Timers timers={activity.timers} />
      </Section>
      <Section
        title="Needs human"
        aside={
          <span className="tabular-nums normal-case">
            {needsHuman.length.toLocaleString()}
          </span>
        }
      >
        {needsHuman.length === 0 ? (
          <EmptyState>None waiting</EmptyState>
        ) : (
          <ul className="flex flex-col divide-y divide-line">
            {needsHuman.map((job) => (
              <li key={job.id}>
                <Link
                  href={jobHref(job.id)}
                  className="flex min-h-10 flex-col justify-center py-1 hover:underline"
                >
                  <span className="font-medium wrap-anywhere">{job.title}</span>
                  {job.company && (
                    <span className="text-[12.5px] text-muted">
                      {job.company}
                    </span>
                  )}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Section>
      <Section title="Last 14 days">
        <ActivityTable days={activity.days} today={today} />
      </Section>
    </main>
  );
}
