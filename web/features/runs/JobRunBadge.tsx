"use client";

import { useStatus } from "@/features/shell/StatusProvider";
import { activeRunFor } from "@/shared/runView";

/** The step of the run working on this job right now; nothing when none is. */
export function JobRunBadge({ jobId }: { jobId: string }) {
  const run = activeRunFor(useStatus().runs, jobId);
  if (!run) return null;
  return (
    <span className="rounded bg-accent px-1.5 text-[11.5px] font-semibold text-white">
      {run.step ?? "Running"}
    </span>
  );
}
