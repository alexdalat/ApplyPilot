"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { requestRefresh } from "@/app/actions";
import {
  missedPolls,
  NO_REPLY,
  needsRerender,
  pollingGivesUp,
  REFRESH_STATUS_PATH,
  type RefreshStatus,
} from "@/lib/refresh";

const POLL_MS = 2000;
const BUTTON =
  "rounded-full border border-line bg-soft px-3 py-0.5 text-[12.5px] text-ink transition-opacity hover:border-accent disabled:cursor-wait disabled:opacity-60";

async function fetchStatus(): Promise<RefreshStatus> {
  const reply = await fetch(REFRESH_STATUS_PATH, { cache: "no-store" });
  if (!reply.ok) throw new Error(`refresh status ${reply.status}`);
  return reply.json();
}

/** Stands in while the server reads which snapshot the page was rendered from. */
export function PendingRefreshButton() {
  return (
    <button type="button" disabled className={BUTTON}>
      Refresh
    </button>
  );
}

export function RefreshButton({ renderedAt }: { renderedAt: number }) {
  const router = useRouter();
  const [running, setRunning] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const shownAt = useRef(renderedAt);
  // Bumped to start a new polling loop; an older loop's replies are dropped.
  const loop = useRef(0);

  useEffect(() => {
    shownAt.current = renderedAt;
  }, [renderedAt]);

  const follow = useCallback(
    (sawRunningAtStart: boolean) => {
      const id = ++loop.current;
      let sawRunning = sawRunningAtStart;
      let missed = 0;
      const poll = async () => {
        const status = await fetchStatus().catch(() => null);
        if (id !== loop.current) return;
        missed = missedPolls(missed, status !== null);
        if (status === null) {
          if (!pollingGivesUp(missed)) {
            setTimeout(poll, POLL_MS);
            return;
          }
          setRunning(false);
          setFailed(NO_REPLY);
          return;
        }
        if (needsRerender(status, shownAt.current, sawRunning)) {
          shownAt.current = status.snapshotAt;
          router.refresh();
        }
        sawRunning = status.running;
        setRunning(status.running);
        setFailed(status.failed);
        if (status.running) setTimeout(poll, POLL_MS);
      };
      poll();
    },
    [router],
  );

  useEffect(() => {
    // The first poll finds a refresh the server started on its own at launch.
    follow(false);
    return () => {
      loop.current++;
    };
  }, [follow]);

  return (
    <div className="flex items-center gap-3">
      {failed && (
        <span title={failed} className="text-[12.5px] text-gd">
          Refresh failed
        </span>
      )}
      <button
        type="button"
        disabled={running}
        onClick={async () => {
          loop.current++;
          setRunning(true);
          setFailed(null);
          const sent = await requestRefresh().then(
            () => true,
            () => false,
          );
          if (sent) follow(true);
          else {
            setRunning(false);
            setFailed(NO_REPLY);
          }
        }}
        className={BUTTON}
      >
        {running ? "Refreshing…" : "Refresh"}
      </button>
    </div>
  );
}
