"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { useStatus } from "@/features/shell/StatusProvider";
import { statsChanged } from "@/shared/status";

/** Re-renders the Stats page once the status poll sees a newer stats.json than the one it shows. */
export function StatsWatcher({
  shownStatsAt,
}: {
  shownStatsAt: number | null;
}) {
  const router = useRouter();
  const { statsAt } = useStatus();
  useEffect(() => {
    if (statsChanged(statsAt, shownStatsAt)) router.refresh();
  }, [statsAt, shownStatsAt, router]);
  return null;
}
