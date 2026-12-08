import { Fragment } from "react";
import { jobAge } from "@/shared/age";
import { dayLabel } from "@/shared/days";
import type { JobCard as Card, StageMeta } from "@/shared/types";
import { DayHeading } from "@/ui/DayHeading";
import { EmptyState } from "@/ui/EmptyState";
import { JobCard } from "./JobCard";

const announced = (job: Card) => job.announcedOn;

/** Cards in a grid; with `dayCounts`, a heading opens each day `dayOf` gives (the announced day by default). */
export function JobList({
  jobs,
  stages,
  dayCounts,
  today,
  now,
  dayOf = announced,
  ageOf,
}: {
  jobs: Card[];
  stages: Record<string, StageMeta>;
  dayCounts: Record<string, number> | null;
  today: string;
  now: Date;
  dayOf?: (job: Card) => string;
  /** The card's age tag; the posting age by default. */
  ageOf?: (job: Card) => string | null;
}) {
  if (jobs.length === 0) return <EmptyState>No jobs match</EmptyState>;
  return (
    <div className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,360px),1fr))] gap-2.5">
      {jobs.map((job, i) => (
        <Fragment key={job.id}>
          {dayCounts && (i === 0 || dayOf(job) !== dayOf(jobs[i - 1])) && (
            <DayHeading
              label={dayLabel(dayOf(job), today)}
              count={dayCounts[dayOf(job)]}
            />
          )}
          <JobCard
            job={job}
            stage={stages[job.stage]}
            age={ageOf ? ageOf(job) : jobAge(job, now)}
          />
        </Fragment>
      ))}
    </div>
  );
}
