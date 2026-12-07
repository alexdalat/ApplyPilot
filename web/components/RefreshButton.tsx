"use client";

import { useState, useTransition } from "react";
import { refreshData } from "@/app/actions";
import { NO_REPLY } from "@/lib/refresh";

export function RefreshButton() {
  const [pending, startTransition] = useTransition();
  const [failed, setFailed] = useState<string | null>(null);
  return (
    <div className="flex items-center gap-3">
      {failed && (
        <span title={failed} className="text-[12.5px] text-gd">
          Refresh failed
        </span>
      )}
      <button
        type="button"
        disabled={pending}
        onClick={() =>
          startTransition(async () => {
            setFailed(null);
            const reason = await refreshData().catch(() => NO_REPLY);
            startTransition(() => setFailed(reason));
          })
        }
        className="rounded-full border border-line bg-soft px-3 py-0.5 text-[12.5px] text-ink transition-opacity hover:border-accent disabled:cursor-wait disabled:opacity-60"
      >
        {pending ? "Refreshing…" : "Refresh"}
      </button>
    </div>
  );
}
