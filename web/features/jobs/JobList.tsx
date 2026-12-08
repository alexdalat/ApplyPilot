import { Fragment } from "react";
import { dayLabel } from "@/shared/days";
import type { JobCard as Card, StageMeta } from "@/shared/types";
import { DayHeading } from "@/ui/DayHeading";
import { EmptyState } from "@/ui/EmptyState";
import { JobCard } from "./JobCard";

/** Cards in a grid; with `dayCounts`, a heading opens each announced day. */
export function JobList({
  jobs,
  stages,
  dayCounts,
  today,
  now,
}: {
  jobs: Card[];
  stages: Record<string, StageMeta>;
  dayCounts: Record<string, number> | null;
  today: string;
  now: Date;
}) {
  if (jobs.length === 0) return <EmptyState>No jobs match</EmptyState>;
  return (
    <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,360px),1fr))] gap-2.5">
      {jobs.map((job, i) => (
        <Fragment key={job.id}>
          {dayCounts && job.announcedOn !== jobs[i - 1]?.announcedOn && (
            <DayHeading
              label={dayLabel(job.announcedOn, today)}
              count={dayCounts[job.announcedOn]}
            />
          )}
          <JobCard job={job} stage={stages[job.stage]} now={now} />
        </Fragment>
      ))}
    </div>
  );
}
