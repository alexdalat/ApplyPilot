"use client";

import { useRef } from "react";
import { jobLabel } from "@/shared/jobName";

export function CoverLetter({
  company,
  title,
  text,
  pdf,
}: {
  company: string;
  title: string;
  text: string;
  pdf?: string;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  return (
    <>
      <button
        type="button"
        onClick={() => dialog.current?.showModal()}
        className="inline-flex min-h-10 items-center font-medium text-accent hover:underline"
      >
        Cover letter
      </button>
      <dialog
        ref={dialog}
        closedby="any"
        aria-label={jobLabel({ company, title })}
        className="m-auto w-[min(720px,92vw)] rounded-[10px] border border-line bg-panel p-0 text-ink backdrop:bg-black/40"
      >
        <header className="sticky top-0 flex items-center gap-3 border-b border-line bg-panel px-5 py-3">
          <h2 className="flex min-w-0 flex-1 items-baseline gap-2">
            {company && <span className="shrink-0 font-bold">{company}</span>}
            <span className="truncate font-medium">{title}</span>
          </h2>
          <button
            type="button"
            onClick={() => navigator.clipboard.writeText(text)}
            className="rounded-full border border-line bg-soft px-3 py-0.5 text-[12.5px] hover:border-accent"
          >
            Copy
          </button>
          {pdf && (
            <a
              href={pdf}
              className="rounded-full border border-line bg-soft px-3 py-0.5 text-[12.5px] text-ink hover:border-accent"
            >
              PDF
            </a>
          )}
          <button
            type="button"
            aria-label="Close"
            onClick={() => dialog.current?.close()}
            className="text-[18px] leading-none text-muted hover:text-ink"
          >
            ×
          </button>
        </header>
        <p className="whitespace-pre-wrap px-6 py-5 text-[14px] leading-relaxed">
          {text}
        </p>
      </dialog>
    </>
  );
}
