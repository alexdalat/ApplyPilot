"use client";

import { useRouter } from "next/navigation";
import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import { isActive } from "@/shared/runView";
import {
  missedPolls,
  needsRerender,
  POLL_TIMEOUT_MS,
  pollInterval,
  pollingGivesUp,
  STATUS_PATH,
} from "@/shared/status";
import type { RunSummary, StatusReply } from "@/shared/types";

interface Status {
  /** Newest first, status derived by the server. */
  runs: RunSummary[];
  /** Five polls in a row got no reply. */
  unreachable: boolean;
  /** stats.json mtime in the newest reply. */
  statsAt: number | null;
  /** Await a run start, polling fast meanwhile and at once when it settles. */
  track: <T>(start: Promise<T>) => Promise<T>;
}

const StatusContext = createContext<Status | null>(null);

export function useStatus(): Status {
  const status = useContext(StatusContext);
  if (!status) throw new Error("useStatus outside StatusProvider");
  return status;
}

async function fetchStatus(): Promise<StatusReply> {
  const reply = await fetch(STATUS_PATH, {
    cache: "no-store",
    signal: AbortSignal.timeout(POLL_TIMEOUT_MS),
  });
  if (!reply.ok) throw new Error(`status ${reply.status}`);
  return reply.json();
}

const activeIds = (runs: RunSummary[]) =>
  new Set(runs.filter(isActive).map((run) => run.id));

/** Polls /api/status and re-renders the page when the snapshot moves or a run it saw active finishes. */
export function StatusProvider({
  initial,
  children,
}: {
  initial: StatusReply;
  children: ReactNode;
}) {
  const router = useRouter();
  const [runs, setRuns] = useState(initial.runs);
  const [unreachable, setUnreachable] = useState(false);
  const [statsAt, setStatsAt] = useState(initial.statsAt);
  const shownAt = useRef(initial.snapshotAt);
  const sawActive = useRef(activeIds(initial.runs));
  const pendingStarts = useRef(0);
  const missed = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const latestRuns = useRef(initial.runs);
  const mounted = useRef(true);

  // A server re-render brings the snapshot and runs it was rendered from.
  useEffect(() => {
    shownAt.current = initial.snapshotAt;
    latestRuns.current = initial.runs;
    setRuns(initial.runs);
    setStatsAt(initial.statsAt);
  }, [initial]);

  const poll = useCallback(async () => {
    clearTimeout(timer.current);
    const reply = await fetchStatus().catch(() => null);
    if (!mounted.current) return;
    missed.current = missedPolls(missed.current, reply !== null);
    if (reply === null) {
      if (pollingGivesUp(missed.current)) setUnreachable(true);
    } else {
      setUnreachable(false);
      if (needsRerender(reply, shownAt.current, sawActive.current)) {
        shownAt.current = reply.snapshotAt;
        router.refresh();
      }
      sawActive.current = activeIds(reply.runs);
      latestRuns.current = reply.runs;
      setRuns(reply.runs);
      setStatsAt(reply.statsAt);
    }
    clearTimeout(timer.current);
    timer.current = setTimeout(
      poll,
      pollInterval(latestRuns.current, pendingStarts.current > 0),
    );
  }, [router]);

  useEffect(() => {
    mounted.current = true;
    poll();
    // A phone browser freezes timers in a background tab; catch up when it comes back.
    const onVisible = () => {
      if (document.visibilityState === "visible") poll();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      mounted.current = false;
      clearTimeout(timer.current);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [poll]);

  const track = useCallback(
    async <T,>(start: Promise<T>): Promise<T> => {
      pendingStarts.current += 1;
      try {
        return await start;
      } finally {
        pendingStarts.current -= 1;
        poll();
      }
    },
    [poll],
  );

  return (
    <StatusContext value={{ runs, unreachable, statsAt, track }}>
      {children}
    </StatusContext>
  );
}
