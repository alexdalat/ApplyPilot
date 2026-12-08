"use client";

import Link from "next/link";
import { useState, useTransition } from "react";
import { startRetailor } from "@/features/runs/actions";
import { TailorJobDialog } from "@/features/runs/TailorJobDialog";
import { useStatus } from "@/features/shell/StatusProvider";
import { activeRunFor, failureReason, latestRunFor } from "@/shared/runView";
import { NO_REPLY } from "@/shared/status";
import type { JobCard, PasteInput, RunKind } from "@/shared/types";
import { Button } from "@/ui/Button";
import { MarkAppliedDialog } from "./MarkAppliedDialog";

const RUN_LABEL: Record<RunKind, string> = {
  tailor: "Tailoring",
  retailor: "Re-tailoring",
  "mark-applied": "Marking applied",
  refresh: "Refresh",
};

type ActionJob = Pick<
  JobCard,
  "id" | "url" | "title" | "company" | "tailoring" | "markable"
>;

/** Tailor (prefilled), Re-tailor and Mark applied; all off while a run works on the job. `prefill` is null until the job's description is read. */
export function JobActions({
  job,
  prefill,
}: {
  job: ActionJob;
  prefill: PasteInput | null;
}) {
  const { runs, track } = useStatus();
  const active = activeRunFor(runs, job.id);
  const latest = latestRunFor(runs, job.id);
  const [starting, startTransition] = useTransition();
  const [notStarted, setNotStarted] = useState<string | null>(null);
  const busy = active !== undefined || starting;
  const lastOutcome =
    !active && latest ? (failureReason(latest) ?? latest.notice) : null;

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <TailorJobDialog
          label="Tailor"
          defaults={prefill ?? undefined}
          disabled={busy || prefill === null}
        />
        {job.tailoring?.retailorable && (
          <Button
            disabled={busy}
            onClick={() =>
              startTransition(async () => {
                setNotStarted(null);
                const result = await track(startRetailor(job.url)).catch(
                  () => ({ error: NO_REPLY }),
                );
                if ("error" in result) setNotStarted(result.error);
              })
            }
          >
            Re-tailor
          </Button>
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
      {active && (
        <p className="text-[13px] text-accent">
          {RUN_LABEL[active.kind]}: {active.step ?? "Running"}
        </p>
      )}
      {notStarted && (
        <p className="text-[13px] text-gd wrap-anywhere">
          Not started: {notStarted}
        </p>
      )}
      {latest && lastOutcome && (
        <p className="text-[13px] text-gd wrap-anywhere">
          {RUN_LABEL[latest.kind]}: {lastOutcome}{" "}
          <Link href="/runs" className="font-medium">
            Runs
          </Link>
        </p>
      )}
    </div>
  );
}
