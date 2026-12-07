"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { requestRefresh } from "@/app/actions";
import {
  NO_REPLY,
  REFRESH_STATUS_PATH,
  type RefreshStatus,
} from "@/lib/refresh";

const POLL_MS = 2000;

async function fetchStatus(): Promise<RefreshStatus> {
  const reply = await fetch(REFRESH_STATUS_PATH, { cache: "no-store" });
  if (!reply.ok) throw new Error(`refresh status ${reply.status}`);
  return reply.json();
}

export function RefreshButton() {
  const router = useRouter();
  // The first poll finds a refresh the server started on its own at launch.
  const [polling, setPolling] = useState(true);
  const [running, setRunning] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const snapshotAt = useRef<number | null>(null);

  useEffect(() => {
    if (!polling) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      const status = await fetchStatus().catch(() => null);
      if (stopped) return;
      if (status === null) {
        setRunning(false);
        setFailed(NO_REPLY);
        setPolling(false);
        return;
      }
      // The export writes the job list early and again at its end; each one is shown as it lands.
      if (
        snapshotAt.current !== null &&
        status.snapshotAt !== snapshotAt.current
      )
        router.refresh();
      snapshotAt.current = status.snapshotAt;
      setRunning(status.running);
      setFailed(status.failed);
      if (status.running) timer = setTimeout(poll, POLL_MS);
      else setPolling(false);
    };
    poll();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [polling, router]);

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
          setRunning(true);
          setFailed(null);
          const sent = await requestRefresh().then(
            () => true,
            () => false,
          );
          if (sent) setPolling(true);
          else {
            setRunning(false);
            setFailed(NO_REPLY);
          }
        }}
        className="rounded-full border border-line bg-soft px-3 py-0.5 text-[12.5px] text-ink transition-opacity hover:border-accent disabled:cursor-wait disabled:opacity-60"
      >
        {running ? "Refreshing…" : "Refresh"}
      </button>
    </div>
  );
}
