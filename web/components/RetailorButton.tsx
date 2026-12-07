"use client";

import { useState, useTransition } from "react";
import { retailorJob } from "@/app/actions";
import { NO_REPLY } from "@/lib/refresh";

export function RetailorButton({ url }: { url: string }) {
  const [pending, startTransition] = useTransition();
  const [kept, setKept] = useState<string | null>(null);
  return (
    <>
      <button
        type="button"
        disabled={pending}
        onClick={() =>
          startTransition(async () => {
            setKept(null);
            const reason = await retailorJob(url).catch(() => NO_REPLY);
            startTransition(() => setKept(reason));
          })
        }
        className="rounded-full border border-line bg-soft px-3 py-0.5 text-[12.5px] text-ink transition-opacity hover:border-accent disabled:cursor-wait disabled:opacity-60"
      >
        {pending ? "Re-tailoring…" : "Re-tailor"}
      </button>
      {kept && (
        <span title={kept} className="outdated">
          {kept === NO_REPLY ? NO_REPLY : "Kept previous resume"}
        </span>
      )}
    </>
  );
}
