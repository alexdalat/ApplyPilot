import type { ReactNode } from "react";
import { EmailList } from "@/features/jobs/EmailList";
import type { JobDetail } from "@/shared/types";
import { Section } from "@/ui/Section";

const WHEN = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  year: "numeric",
  hour: "numeric",
  minute: "2-digit",
});
const SECOND_MS = 1000;
const MINUTE_S = 60;

const when = (iso: string) => WHEN.format(new Date(iso));

export function duration(ms: number): string {
  const seconds = Math.round(ms / SECOND_MS);
  const minutes = Math.floor(seconds / MINUTE_S);
  return minutes > 0 ? `${minutes}m ${seconds % MINUTE_S}s` : `${seconds}s`;
}

function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-[13.5px]">
      {rows.map(([label, value]) => (
        <div key={label} className="contents">
          <dt className="text-muted">{label}</dt>
          <dd className="min-w-0 wrap-anywhere">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function present(rows: [string, ReactNode][]): [string, ReactNode][] {
  return rows.filter(([, value]) => value !== null && value !== "");
}

/** Timeline, apply, tracking, emails and description from the job's DB row, or why they could not be read. */
export async function DetailSections({
  detail,
}: {
  detail: Promise<JobDetail>;
}) {
  let job: JobDetail;
  try {
    job = await detail;
  } catch (error) {
    return (
      <Section title="Details">
        <p className="text-[13.5px] text-gd wrap-anywhere">
          Not loaded: {(error as Error).message}
        </p>
      </Section>
    );
  }
  const apply = present([
    ["Status", job.apply.status],
    ["Attempts", job.apply.attempts > 0 ? String(job.apply.attempts) : null],
    ["Error", job.apply.error],
    ["Needs human", job.apply.needsHumanReason],
    [
      "Last run",
      job.apply.durationMs === null ? null : duration(job.apply.durationMs),
    ],
  ]);
  const tracking = present([
    ["Status", job.tracking.status],
    [
      "Last email",
      job.tracking.lastEmailAt === null ? null : when(job.tracking.lastEmailAt),
    ],
    ["Next", job.tracking.nextAction],
    ["Due", job.tracking.nextActionDue],
  ]);
  return (
    <>
      <Section title="Timeline">
        <Facts rows={job.timeline.map(({ label, at }) => [label, when(at)])} />
      </Section>
      <Section title="Apply">
        {apply.length > 0 ? (
          <Facts rows={apply} />
        ) : (
          <p className="text-[13.5px] text-muted">Not attempted</p>
        )}
      </Section>
      <Section title="Tracking">
        {tracking.length > 0 ? (
          <Facts rows={tracking} />
        ) : (
          <p className="text-[13.5px] text-muted">No emails</p>
        )}
      </Section>
      {job.emails.length > 0 && (
        <Section title="Emails">
          <EmailList emails={job.emails} />
        </Section>
      )}
      <div className="lg:col-span-2">
        <Section title="Description">
          {job.description ? (
            <p className="whitespace-pre-wrap text-[14px] leading-relaxed wrap-anywhere">
              {job.description}
            </p>
          ) : (
            <p className="text-[13.5px] text-muted">None stored</p>
          )}
        </Section>
      </div>
    </>
  );
}
