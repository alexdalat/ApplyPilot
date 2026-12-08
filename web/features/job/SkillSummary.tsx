import Link from "next/link";
import { getSkillPage } from "@/server/snapshot";
import { jobHref } from "@/shared/names";
import type { JobCard } from "@/shared/types";
import { Section } from "@/ui/Section";
import { TOUCH } from "@/ui/styles";

function Count({ value, label }: { value: number; label: string }) {
  return (
    <div className="flex flex-col items-center">
      <b className="text-[17px] tabular-nums">{value}</b>
      <span className="text-[11.5px] text-muted">{label}</span>
    </div>
  );
}

/** Match ring and counts when the job's skill page exists; a link that builds it when it can be built. */
export async function SkillSummary({ job }: { job: JobCard }) {
  const page = job.skillStem ? await getSkillPage(job.skillStem) : null;
  const board = `${jobHref(job.id)}/skills`;
  if (!page)
    return (
      <Section title="Skill match">
        {job.skillStem ? (
          <Link href={board} className={`${TOUCH} font-medium`}>
            Match skills
          </Link>
        ) : (
          <p className="text-[13.5px] text-muted">Not available</p>
        )}
      </Section>
    );
  return (
    <Section title="Skill match">
      <Link href={board} className="flex flex-wrap items-center gap-4">
        <svg
          className="size-16 -rotate-90"
          viewBox="0 0 36 36"
          role="img"
          aria-label={`${page.matchPercent}% matched`}
        >
          <circle
            cx="18"
            cy="18"
            r="15.9"
            fill="none"
            stroke="var(--soft)"
            strokeWidth="3.5"
          />
          <circle
            cx="18"
            cy="18"
            r="15.9"
            fill="none"
            stroke="var(--accent)"
            strokeWidth="3.5"
            pathLength={100}
            strokeDasharray={`${page.matchPercent} 100`}
          />
          <text
            x="18"
            y="20.5"
            textAnchor="middle"
            className="rotate-90 fill-current text-[9px] font-bold"
            style={{ transformOrigin: "18px 18px" }}
          >
            {page.matchPercent}%
          </text>
        </svg>
        <div className="flex gap-4 text-ink">
          <Count value={page.counts.matched} label="Matched" />
          <Count value={page.counts.implied} label="By meaning" />
          {page.resumeSource === "tailored" && (
            <Count value={page.counts.dropped} label="Dropped" />
          )}
          <Count value={page.counts.absent} label="Missing" />
        </div>
      </Link>
    </Section>
  );
}
