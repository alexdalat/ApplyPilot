import Link from "next/link";
import { CoverLetter } from "@/components/CoverLetter";
import { jobAge } from "@/shared/age";
import { sourceTag } from "@/shared/jobName";
import { isWebUrl } from "@/lib/paste";
import type { JobCard, StageMeta } from "@/lib/types";

const HIGH_FIT = 7;
const MID_FIT = 5;

function scoreColor(score: number): string {
  if (score >= HIGH_FIT) return "#10b981";
  if (score >= MID_FIT) return "#f59e0b";
  return "#ef4444";
}

function Tag({ children }: { children: React.ReactNode }) {
  return (
    <span className="rounded bg-soft px-1.5 py-px text-[11.5px] text-muted">
      {children}
    </span>
  );
}

export function JobCardView({
  job,
  stage,
  now,
}: {
  job: JobCard;
  stage: StageMeta;
  now: Date;
}) {
  const age = jobAge(job, now);
  const source = sourceTag(job);
  return (
    <article
      className="flex flex-col gap-1.5 rounded-[10px] border border-line border-l-[3px] bg-panel p-3.5"
      style={{ borderLeftColor: stage.bg }}
    >
      <div className="flex flex-wrap items-center gap-2">
        {job.score !== null && (
          <span
            className="rounded-full px-2 text-[12px] font-bold text-white"
            style={{ background: scoreColor(job.score) }}
          >
            {job.score}
          </span>
        )}
        {age && <span className="text-[12px] text-muted">{age}</span>}
        <span
          className="rounded px-1.5 text-[11px] font-semibold"
          style={{ background: stage.bg, color: stage.fg }}
        >
          {stage.label}
        </span>
      </div>
      <div className="flex min-w-0 flex-col">
        {job.company && (
          <span className="text-[15px] font-bold leading-snug text-ink">
            {job.company}
          </span>
        )}
        {isWebUrl(job.url) ? (
          <a
            href={job.url}
            target="_blank"
            rel="noopener"
            className="flex min-h-10 items-center font-medium leading-snug text-ink hover:underline sm:block sm:min-h-0"
          >
            {job.title}
          </a>
        ) : (
          <span className="font-medium leading-snug text-ink">{job.title}</span>
        )}
      </div>
      <div className="flex flex-wrap gap-1.5">
        {source && <Tag>{source}</Tag>}
        {job.location && <Tag>{job.location}</Tag>}
        {job.salary && <Tag>{job.salary}</Tag>}
      </div>
      {job.keywords && <p className="text-[12.5px] text-ink">{job.keywords}</p>}
      {job.reasoning && (
        <p className="text-[12.5px] text-muted italic">{job.reasoning}</p>
      )}
      {job.preview && (
        <p className="line-clamp-3 text-[12.5px] text-muted">{job.preview}</p>
      )}
      <div className="mt-auto flex flex-wrap gap-x-4 text-[12.5px] font-medium">
        {job.applicationUrl && (
          <a
            href={job.applicationUrl}
            target="_blank"
            rel="noopener"
            className="inline-flex min-h-10 items-center"
          >
            Apply ↗
          </a>
        )}
        {job.skillStem && (
          <Link
            href={`/skills/${job.skillStem}`}
            className="inline-flex min-h-10 items-center"
          >
            Skill match →
          </Link>
        )}
        {job.coverLetter && (
          <CoverLetter
            company={job.company}
            title={job.title}
            text={job.coverLetter}
          />
        )}
      </div>
    </article>
  );
}
