"use client";

import Link from "next/link";
import { jobHref } from "@/shared/names";
import { failureReason } from "@/shared/runView";
import type {
  PasteInput,
  RunKind,
  RunStatus,
  RunSummary,
} from "@/shared/types";
import { TailorJobDialog } from "./TailorJobDialog";

const KIND_LABEL: Record<RunKind, string> = {
  tailor: "Tailor",
  retailor: "Re-tailor",
  "mark-applied": "Mark applied",
  refresh: "Refresh",
};
const STATUS_LABEL: Record<RunStatus, string> = {
  waiting: "Waiting",
  running: "Running",
  succeeded: "Done",
  failed: "Failed",
  interrupted: "Interrupted",
};
const STATUS_CLASS: Record<RunStatus, string> = {
  waiting: "bg-soft text-muted",
  running: "bg-accent text-white",
  succeeded: "bg-emerald-600 text-white",
  failed: "bg-rose-600 text-white",
  interrupted: "bg-amber-600 text-white",
};
const TIME = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
});

function Time({ label, at }: { label: string; at: string | null }) {
  if (!at) return null;
  return (
    <span>
      {label}{" "}
      <time dateTime={at} suppressHydrationWarning>
        {TIME.format(new Date(at))}
      </time>
    </span>
  );
}

export function RunRow({
  run,
  jobListed,
  retry,
}: {
  run: RunSummary;
  jobListed: boolean;
  /** The form a Try again opens with; null when the run cannot be retried. */
  retry: PasteInput | null;
}) {
  const reason = failureReason(run);
  return (
    <li className="flex flex-col gap-1 rounded-[10px] border border-line bg-panel px-4 py-3">
      <div className="flex flex-wrap items-center gap-2">
        <span
          className={`rounded px-1.5 text-[11.5px] font-semibold ${STATUS_CLASS[run.status]}`}
        >
          {STATUS_LABEL[run.status]}
        </span>
        <span className="text-[12.5px] font-medium text-muted">
          {KIND_LABEL[run.kind]}
        </span>
        {run.step && <span className="text-[12.5px] text-ink">{run.step}</span>}
      </div>
      <p className="font-medium leading-snug wrap-anywhere">{run.label}</p>
      {reason && <p className="text-[13px] text-gd wrap-anywhere">{reason}</p>}
      {run.notice && (
        <p className="text-[13px] text-gd wrap-anywhere">{run.notice}</p>
      )}
      <div className="flex flex-wrap items-center gap-x-4 text-[12.5px] text-muted">
        <Time label="Started" at={run.startedAt ?? run.createdAt} />
        <Time label="Finished" at={run.finishedAt} />
        {jobListed && run.jobId && (
          <Link
            href={jobHref(run.jobId)}
            className="inline-flex min-h-10 items-center font-medium"
          >
            Open job
          </Link>
        )}
        {retry && reason && (
          <TailorJobDialog label="Try again" defaults={retry} />
        )}
      </div>
    </li>
  );
}
