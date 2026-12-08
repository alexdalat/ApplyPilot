"use client";

import { type FormEvent, useState, useTransition } from "react";
import { useStatus } from "@/features/shell/StatusProvider";
import { NO_REPLY } from "@/shared/status";
import type { PasteInput } from "@/shared/types";
import { Button } from "@/ui/Button";
import { Field, INPUT } from "@/ui/Field";
import { Modal } from "@/ui/Modal";
import { startTailor } from "./actions";

const EMPTY: PasteInput = {
  title: "",
  company: "",
  link: "",
  description: "",
  coverLetter: true,
};

/** A button opening the Tailor job form; the form closes as soon as the run is queued, so another can follow at once. */
export function TailorJobDialog({
  label = "Tailor job",
  defaults = EMPTY,
  disabled = false,
}: {
  label?: string;
  defaults?: PasteInput;
  disabled?: boolean;
}) {
  const { track } = useStatus();
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [starting, startTransition] = useTransition();

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    startTransition(async () => {
      setError(null);
      const result = await track(startTailor(data)).catch(() => ({
        error: NO_REPLY,
      }));
      if ("error" in result) setError(result.error);
      else setOpen(false);
    });
  }

  return (
    <>
      <Button
        disabled={disabled}
        onClick={() => {
          setError(null);
          setOpen(true);
        }}
      >
        {label}
      </Button>
      <Modal
        open={open}
        onClose={() => setOpen(false)}
        title="Tailor job"
        dismissable={false}
      >
        <form onSubmit={submit} className="flex flex-col gap-3 px-4 py-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field label="Title">
              <input
                name="title"
                required
                defaultValue={defaults.title}
                className={INPUT}
              />
            </Field>
            <Field label="Company">
              <input
                name="company"
                required
                defaultValue={defaults.company}
                className={INPUT}
              />
            </Field>
          </div>
          <Field label="Link">
            <input
              name="link"
              type="url"
              defaultValue={defaults.link}
              className={INPUT}
            />
          </Field>
          <Field label="Description">
            <textarea
              name="description"
              required
              rows={12}
              defaultValue={defaults.description}
              className={`${INPUT} min-h-[35dvh] resize-y`}
            />
          </Field>
          <div className="flex flex-wrap items-center gap-3 text-[13.5px]">
            <label className="inline-flex min-h-10 items-center gap-2">
              <input
                name="coverLetter"
                type="checkbox"
                defaultChecked={defaults.coverLetter}
                className="size-5"
              />
              Cover letter
            </label>
            {error && (
              <span className="min-w-0 flex-1 text-gd wrap-anywhere">
                Not started: {error}
              </span>
            )}
            <Button
              type="submit"
              primary
              disabled={starting}
              className="ml-auto"
            >
              {starting ? "Starting" : "Tailor"}
            </Button>
          </div>
        </form>
      </Modal>
    </>
  );
}
