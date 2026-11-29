"use client";

import { useTransition } from "react";
import { retailorJob } from "@/app/actions";

export function RetailorButton({ url }: { url: string }) {
  const [pending, startTransition] = useTransition();
  return (
    <button
      type="button"
      disabled={pending}
      onClick={() => startTransition(() => retailorJob(url))}
      className="rounded-full border border-line bg-soft px-3 py-0.5 text-[12.5px] text-ink transition-opacity hover:border-accent disabled:cursor-wait disabled:opacity-60"
    >
      {pending ? "Re-tailoring…" : "Re-tailor"}
    </button>
  );
}
