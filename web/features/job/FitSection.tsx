import type { JobCard } from "@/shared/types";
import { Section } from "@/ui/Section";

export function FitSection({ job }: { job: JobCard }) {
  return (
    <Section title="Fit">
      {job.keywords || job.reasoning ? (
        <>
          {job.keywords && <p className="text-[13.5px]">{job.keywords}</p>}
          {job.reasoning && (
            <p className="text-[13.5px] text-muted italic">{job.reasoning}</p>
          )}
        </>
      ) : (
        <p className="text-[13.5px] text-muted">Not scored</p>
      )}
    </Section>
  );
}
