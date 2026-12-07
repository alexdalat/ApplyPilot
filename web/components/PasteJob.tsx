"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useRef, useState, useTransition } from "react";
import { tailorPastedJob } from "@/app/actions";
import type { PasteOutcome } from "@/lib/paste";
import { NO_REPLY } from "@/lib/refresh";

const PILL =
  "inline-flex min-h-10 items-center whitespace-nowrap rounded-full border border-line bg-soft px-3 py-0.5 text-[12.5px] text-ink transition-opacity hover:border-accent disabled:cursor-wait disabled:opacity-60";
const FIELD =
  "rounded-md border border-line bg-panel px-3 py-1.5 text-[13px] text-ink";
const LABEL = "flex flex-col gap-1 text-[12.5px] text-muted";

export function PasteJob() {
  const dialog = useRef<HTMLDialogElement>(null);
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const [outcome, setOutcome] = useState<PasteOutcome | null>(null);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    startTransition(async () => {
      setOutcome(null);
      const result = await tailorPastedJob(data).catch(
        (): PasteOutcome => ({ error: NO_REPLY }),
      );
      startTransition(() => {
        if ("stem" in result && result.coverError === null) {
          form.reset();
          dialog.current?.close();
          router.push(`/skills/${result.stem}`);
          return;
        }
        setOutcome(result);
        // The owner may have closed the dialog during a run that takes minutes.
        if (!dialog.current?.open) dialog.current?.showModal();
      });
    });
  }

  return (
    <>
      <button
        type="button"
        onClick={() => dialog.current?.showModal()}
        className={PILL}
      >
        {pending ? "Tailoring…" : "Tailor job"}
      </button>
      <dialog
        ref={dialog}
        closedby="closerequest"
        className="m-auto w-[min(720px,92vw)] rounded-[10px] border border-line bg-panel p-0 text-ink backdrop:bg-black/40"
      >
        <form onSubmit={submit}>
          <header className="sticky top-0 flex items-center gap-3 border-b border-line bg-panel px-5 py-3">
            <h2 className="flex-1 truncate font-semibold">Tailor job</h2>
            <button
              type="button"
              onClick={() => dialog.current?.close()}
              className={PILL}
            >
              Close
            </button>
          </header>
          <div className="flex flex-col gap-3 px-5 py-4">
            <div className="grid grid-cols-2 gap-3">
              <label className={LABEL}>
                Title
                <input name="title" required className={FIELD} />
              </label>
              <label className={LABEL}>
                Company
                <input name="company" required className={FIELD} />
              </label>
            </div>
            <label className={LABEL}>
              Link
              <input name="link" type="url" className={FIELD} />
            </label>
            <label className={LABEL}>
              Description
              <textarea
                name="description"
                required
                rows={14}
                className={`${FIELD} min-h-[40vh] resize-y`}
              />
            </label>
            <div className="flex items-center gap-3 text-[13px]">
              <label className="flex items-center gap-2">
                <input name="coverLetter" type="checkbox" defaultChecked />
                Cover letter
              </label>
              {outcome && "error" in outcome && (
                <span className="text-gd">Failed: {outcome.error}</span>
              )}
              {outcome && "stem" in outcome && (
                <span className="text-gd">
                  Cover letter failed: {outcome.coverError}{" "}
                  <Link
                    href={`/skills/${outcome.stem}`}
                    onClick={() => dialog.current?.close()}
                    className="font-medium text-accent hover:underline"
                  >
                    Open job
                  </Link>
                </span>
              )}
              <button
                type="submit"
                disabled={pending}
                className={`ml-auto ${PILL}`}
              >
                {pending ? "Tailoring…" : "Tailor"}
              </button>
            </div>
          </div>
        </form>
      </dialog>
    </>
  );
}
