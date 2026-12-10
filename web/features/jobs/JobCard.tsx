import Link from "next/link";
import { MarkAppliedDialog } from "@/features/job/MarkAppliedDialog";
import { JobRunBadge } from "@/features/runs/JobRunBadge";
import { emailKindLabel, latestEmail } from "@/shared/emails";
import { cardFacts } from "@/shared/jobName";
import { documentHref, jobHref } from "@/shared/names";
import type { JobCard as Card, StageMeta } from "@/shared/types";
import { LinkButton } from "@/ui/LinkButton";
import { ScoreBadge } from "@/ui/ScoreBadge";
import { StageBadge } from "@/ui/StageBadge";
import { EmailList, emailDay } from "./EmailList";

export function JobCard({
  job,
  stage,
  age,
}: {
  job: Card;
  stage: StageMeta;
  age: string | null;
}) {
  const fit = [job.keywords, job.reasoning, job.preview].some(Boolean);
  const facts = cardFacts(job);
  const lastEmail = latestEmail(job.emails);
  return (
    <article
      className="flex min-w-0 flex-col gap-1 rounded-[10px] border border-line border-l-[3px] bg-panel px-3.5 py-2.5"
      style={{ borderLeftColor: stage.bg }}
    >
      <div className="flex flex-wrap items-center gap-2">
        <ScoreBadge score={job.score} />
        {age && <span className="text-[12px] text-muted">{age}</span>}
        <StageBadge stage={stage} />
        <JobRunBadge jobId={job.id} />
      </div>
      {job.company && (
        <p className="text-[15px] font-bold leading-snug text-ink wrap-anywhere">
          {job.company}
        </p>
      )}
      <Link
        href={jobHref(job.id)}
        className="flex min-h-10 items-center text-[15px] font-medium leading-snug text-ink hover:underline wrap-anywhere"
      >
        {job.title}
      </Link>
      {facts && (
        <p className="text-[12.5px] text-muted wrap-anywhere">{facts}</p>
      )}
      {lastEmail && (
        <details className="text-[12.5px]">
          <summary className="flex min-h-10 cursor-pointer items-center gap-1.5 text-muted">
            <span className="tabular-nums">{emailDay(lastEmail)}</span>
            <span className="font-medium text-ink">
              {emailKindLabel(lastEmail.kind)}
            </span>
            <span className="min-w-0 truncate">{lastEmail.subject}</span>
            {job.emails.length > 1 && (
              <span className="shrink-0 tabular-nums">
                · {job.emails.length} emails
              </span>
            )}
          </summary>
          <div className="pb-1">
            <EmailList emails={job.emails} />
          </div>
        </details>
      )}
      {fit && (
        <details className="text-[12.5px]">
          <summary className="flex min-h-10 cursor-pointer items-center text-muted">
            Fit
          </summary>
          <div className="flex flex-col gap-1 pb-1">
            {job.keywords && <p className="text-ink">{job.keywords}</p>}
            {job.reasoning && (
              <p className="text-muted italic">{job.reasoning}</p>
            )}
            {job.preview && <p className="text-muted">{job.preview}</p>}
          </div>
        </details>
      )}
      {(job.resume || job.applicationUrl || job.markable) && (
        <div className="mt-auto flex flex-wrap gap-2 pt-1">
          {job.resume && (
            <LinkButton href={documentHref(job.resume)} download>
              Resume PDF
            </LinkButton>
          )}
          {job.applicationUrl && (
            <LinkButton href={job.applicationUrl} external>
              Apply ↗
            </LinkButton>
          )}
          {job.markable && (
            <MarkAppliedDialog
              job={{
                id: job.id,
                url: job.url,
                title: job.title,
                company: job.company,
              }}
            />
          )}
        </div>
      )}
    </article>
  );
}
