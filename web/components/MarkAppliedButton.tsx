"use client";

import { useState, useTransition } from "react";
import { markApplied } from "@/app/actions";
import { NO_REPLY } from "@/lib/refresh";

export function MarkAppliedButton({ url }: { url: string }) {
  const [pending, startTransition] = useTransition();
  const [failed, setFailed] = useState<string | null>(null);
  return (
    <>
      <button
        type="button"
        disabled={pending}
        onClick={() =>
          startTransition(async () => {
            setFailed(null);
            const reason = await markApplied(url).catch(() => NO_REPLY);
            startTransition(() => setFailed(reason));
          })
        }
        className="rounded-full border border-line bg-soft px-3 py-0.5 text-[12.5px] text-ink transition-opacity hover:border-accent disabled:cursor-wait disabled:opacity-60"
      >
        {pending ? "Marking…" : "Mark applied"}
      </button>
      {failed && <span className="outdated">Not marked: {failed}</span>}
    </>
  );
}
