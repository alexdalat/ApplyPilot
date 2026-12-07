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
// A request lost on a flaky phone link can hang for minutes; count it as a missed poll instead.
const POLL_TIMEOUT_MS = 10_000;
const BUTTON =
  "inline-flex min-h-10 items-center whitespace-nowrap rounded-full border border-line bg-soft px-3 py-0.5 text-[12.5px] text-ink transition-opacity hover:border-accent disabled:cursor-wait disabled:opacity-60";

async function fetchStatus(): Promise<RefreshStatus> {
  const reply = await fetch(REFRESH_STATUS_PATH, {
    cache: "no-store",
    signal: AbortSignal.timeout(POLL_TIMEOUT_MS),
  });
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

export function RefreshButton({ rendered }: { rendered: RefreshStatus }) {
  const router = useRouter();
  const [running, setRunning] = useState(rendered.running);
  const [failed, setFailed] = useState(rendered.failed);
  const shownAt = useRef(rendered.snapshotAt);
  // A run in flight at render that ends before the first poll still left skill files the page lacks.
  const renderedRunning = useRef(rendered.running);
  // Bumped to stop the current polling loop; an older loop's replies are dropped.
  const loop = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);

  useEffect(() => {
    shownAt.current = rendered.snapshotAt;
  }, [rendered.snapshotAt]);

  const stop = useCallback(() => {
    loop.current++;
    clearTimeout(timer.current);
  }, []);

  const follow = useCallback(
    (sawRunningAtStart: boolean) => {
      stop();
      const id = loop.current;
      let sawRunning = sawRunningAtStart;
      let missed = 0;
      const poll = async () => {
        const status = await fetchStatus().catch(() => null);
        if (id !== loop.current) return;
        missed = missedPolls(missed, status !== null);
        if (status === null) {
          if (!pollingGivesUp(missed)) {
            timer.current = setTimeout(poll, POLL_MS);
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
        if (status.running) timer.current = setTimeout(poll, POLL_MS);
      };
      poll();
    },
    [router, stop],
  );

  useEffect(() => {
    // The first poll finds a refresh the server started on its own at launch.
    follow(renderedRunning.current);
    return stop;
  }, [follow, stop]);

  return (
    <div className="flex min-w-0 items-center gap-3">
      {failed && (
        <span className="min-w-0 text-[12.5px] text-gd wrap-anywhere">
          Refresh failed: {failed}
        </span>
      )}
      <button
        type="button"
        disabled={running}
        onClick={async () => {
          stop();
          const clicked = loop.current;
          setRunning(true);
          setFailed(null);
          const sent = await requestRefresh().then(
            () => true,
            () => false,
          );
          // Unmounted meanwhile: no loop should outlive the button.
          if (clicked !== loop.current) return;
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
