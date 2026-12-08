import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { tailorPrefill } from "@/features/runs/pastedJob";
import { getJobDetail } from "@/server/detail";
import { jobById } from "@/server/jobIndex";
import { getPipeline } from "@/server/snapshot";
import { isJobId } from "@/shared/names";
import type { JobCard, JobDetail } from "@/shared/types";
import { Section } from "@/ui/Section";
import { TOUCH } from "@/ui/styles";
import { DetailSections } from "./DetailSections";
import { FitSection } from "./FitSection";
import { JobActions } from "./JobActions";
import { JobHeader } from "./JobHeader";
import { SkillSummary } from "./SkillSummary";

function actionJob(job: JobCard) {
  const { id, url, title, company, tailoring, markable } = job;
  return { id, url, title, company, tailoring, markable };
}

/** The actions once the description is read, so Tailor opens prefilled; without it Tailor stays off. */
async function PrefilledActions({
  job,
  detail,
}: {
  job: JobCard;
  detail: Promise<JobDetail>;
}) {
  const prefill = await detail.then(
    (read) => tailorPrefill(job, read),
    // The detail sections below show why it failed.
    () => null,
  );
  return <JobActions job={actionJob(job)} prefill={prefill} />;
}

export async function JobPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!isJobId(id)) notFound();
  const job = await jobById(id);
  if (!job) notFound();
  const { stages } = await getPipeline();
  const detail = getJobDetail(job.url);
  // Both consumers below await it; this keeps a rejection from being reported before they do.
  detail.catch(() => {});

  return (
    <main className="mx-auto flex w-full max-w-5xl flex-col gap-4 px-3 py-4 sm:px-8 sm:py-5">
      <Link href="/" className={`${TOUCH} self-start text-[13px] font-medium`}>
        ← Jobs
      </Link>
      <JobHeader job={job} stage={stages[job.stage]} now={new Date()} />
      <Suspense fallback={<JobActions job={actionJob(job)} prefill={null} />}>
        <PrefilledActions job={job} detail={detail} />
      </Suspense>
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
        <FitSection job={job} />
        <Suspense
          fallback={
            <Section title="Skill match">
              <p className="text-[13.5px] text-muted">Loading…</p>
            </Section>
          }
        >
          <SkillSummary job={job} />
        </Suspense>
        <Suspense
          fallback={
            <Section title="Timeline">
              <p className="text-[13.5px] text-muted">Loading…</p>
            </Section>
          }
        >
          <DetailSections detail={detail} />
        </Suspense>
      </div>
    </main>
  );
}
