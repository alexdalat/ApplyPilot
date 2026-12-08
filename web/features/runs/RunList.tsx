"use client";

import { useStatus } from "@/features/shell/StatusProvider";
import { sortRuns } from "@/shared/runView";
import type { PasteInput } from "@/shared/types";
import { EmptyState } from "@/ui/EmptyState";
import { RunRow } from "./RunRow";

/**
 * Runs as the status poll last saw them; `listedJobIds` are the run jobs the snapshot has a page for,
 * `tryAgain` the form input of each failed tailor run, by run id.
 */
export function RunList({
  listedJobIds,
  tryAgain,
}: {
  listedJobIds: string[];
  tryAgain: Record<string, PasteInput>;
}) {
  const { runs } = useStatus();
  if (runs.length === 0) return <EmptyState>No runs yet</EmptyState>;
  const listed = new Set(listedJobIds);
  return (
    <ul className="flex flex-col gap-2">
      {sortRuns(runs).map((run) => (
        <RunRow
          key={run.id}
          run={run}
          jobListed={run.jobId !== null && listed.has(run.jobId)}
          retry={tryAgain[run.id] ?? null}
        />
      ))}
    </ul>
  );
}
