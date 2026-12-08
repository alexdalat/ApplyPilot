"use client";

import { useState, useTransition } from "react";
import { startMarkApplied } from "@/features/runs/actions";
import { useStatus } from "@/features/shell/StatusProvider";
import { jobLabel } from "@/shared/jobName";
import { activeRunFor } from "@/shared/runView";
import { NO_REPLY } from "@/shared/status";
import type { JobCard } from "@/shared/types";
import { Button } from "@/ui/Button";
import { Modal } from "@/ui/Modal";

/** Mark applied, after a confirmation; off while a run works on the job. */
export function MarkAppliedDialog({
  job,
}: {
  job: Pick<JobCard, "id" | "url" | "title" | "company">;
}) {
  const { runs, track } = useStatus();
  const busy = activeRunFor(runs, job.id) !== undefined;
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [starting, startTransition] = useTransition();

  function confirm() {
    startTransition(async () => {
      setError(null);
      const result = await track(startMarkApplied(job.url)).catch(() => ({
        error: NO_REPLY,
      }));
      if ("error" in result) setError(result.error);
      else setOpen(false);
    });
  }

  return (
    <>
      <Button
        disabled={busy}
        onClick={() => {
          setError(null);
          setOpen(true);
        }}
      >
        Mark applied
      </Button>
      <Modal open={open} onClose={() => setOpen(false)} title="Mark applied">
        <div className="flex flex-col gap-3 px-4 py-4">
          <p className="wrap-anywhere">{jobLabel(job)}</p>
          {error && (
            <p className="text-[13px] text-gd wrap-anywhere">
              Not started: {error}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button onClick={() => setOpen(false)}>Cancel</Button>
            <Button primary disabled={starting || busy} onClick={confirm}>
              {starting ? "Starting" : "Mark applied"}
            </Button>
          </div>
        </div>
      </Modal>
    </>
  );
}
