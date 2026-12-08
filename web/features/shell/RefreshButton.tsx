"use client";

import { useState, useTransition } from "react";
import { startRefresh } from "@/features/runs/actions";
import { NO_REPLY, refreshState } from "@/shared/status";
import { Button } from "@/ui/Button";
import { useStatus } from "./StatusProvider";

export function RefreshButton() {
  const { runs, track } = useStatus();
  const { updating } = refreshState(runs);
  const [starting, startTransition] = useTransition();
  const [notStarted, setNotStarted] = useState<string | null>(null);
  return (
    <>
      {notStarted && (
        <span className="min-w-0 text-[12.5px] text-gd wrap-anywhere">
          {notStarted}
        </span>
      )}
      <Button
        disabled={updating || starting}
        onClick={() =>
          startTransition(async () => {
            setNotStarted(null);
            const result = await track(startRefresh()).catch(() => ({
              error: NO_REPLY,
            }));
            if ("error" in result) setNotStarted(result.error);
          })
        }
      >
        {updating || starting ? "Updating" : "Refresh"}
      </Button>
    </>
  );
}

/** Why the dashboard data is not current, as text under the header; nothing when it is. */
export function RefreshNotice() {
  const { runs, unreachable } = useStatus();
  const { failed } = refreshState(runs);
  const text = unreachable
    ? NO_REPLY
    : failed
      ? `Refresh failed: ${failed}`
      : null;
  if (!text) return null;
  return (
    <p className="w-full px-3 pb-1.5 text-[12.5px] text-gd wrap-anywhere sm:px-6">
      {text}
    </p>
  );
}
