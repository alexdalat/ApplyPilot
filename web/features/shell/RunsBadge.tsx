"use client";

import { isActive } from "@/shared/runView";
import { useStatus } from "./StatusProvider";

export function RunsBadge() {
  const active = useStatus().runs.filter(isActive).length;
  if (active === 0) return null;
  return (
    <span className="rounded-full bg-accent px-1.5 text-[11px] font-bold text-white tabular-nums">
      {active}
    </span>
  );
}
