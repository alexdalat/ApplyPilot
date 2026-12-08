import { jobAge } from "@/shared/age";
import { sourceTag } from "@/shared/jobName";
import { documentHref, isWebUrl } from "@/shared/names";
import type { JobCard, StageMeta } from "@/shared/types";
import { LinkButton } from "@/ui/LinkButton";
import { ScoreBadge } from "@/ui/ScoreBadge";
import { StageBadge } from "@/ui/StageBadge";
import { CoverLetterDialog } from "./CoverLetterDialog";

const TAILORED_AT = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
});

export function JobHeader({
  job,
  stage,
  now,
}: {
  job: JobCard;
  stage: StageMeta;
  now: Date;
}) {
  const age = jobAge(job, now);
  const facts = [job.location, job.salary, sourceTag(job)].filter(Boolean);
  return (
    <header className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2 text-[12.5px] text-muted">
        <ScoreBadge score={job.score} />
        <StageBadge stage={stage} />
        {age && <span>{age}</span>}
        {job.tailoring && (
          <span className={job.tailoring.outdated ? "text-gd" : undefined}>
            Tailored {TAILORED_AT.format(new Date(job.tailoring.at))}
            {job.tailoring.outdated && " (outdated)"}
          </span>
        )}
      </div>
      <h1 className="flex flex-col leading-snug">
        {job.company && (
          <span className="text-[14px] font-semibold text-muted">
            {job.company}
          </span>
        )}
        <span className="text-[21px] font-bold wrap-anywhere">{job.title}</span>
      </h1>
      {facts.length > 0 && (
        <p className="text-[13px] text-muted wrap-anywhere">
          {facts.join(" · ")}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        {isWebUrl(job.url) && (
          <LinkButton href={job.url} external>
            Posting ↗
          </LinkButton>
        )}
        {job.applicationUrl && (
          <LinkButton href={job.applicationUrl} external>
            Apply ↗
          </LinkButton>
        )}
        {job.resume && (
          <LinkButton href={documentHref(job.resume)} download>
            Resume PDF
          </LinkButton>
        )}
        {job.coverLetter && (
          <CoverLetterDialog
            text={job.coverLetter}
            pdfHref={job.letter ? documentHref(job.letter) : null}
          />
        )}
      </div>
    </header>
  );
}
