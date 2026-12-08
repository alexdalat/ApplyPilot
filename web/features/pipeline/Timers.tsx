import type { Timer } from "@/shared/types";
import { timerStatus } from "./activity";
import { formatTime } from "./format";

export function Timers({ timers }: { timers: Timer[] | null }) {
  if (timers === null)
    return <p className="text-[13px] text-muted">No systemd on this host</p>;
  return (
    <ul className="flex flex-col divide-y divide-line">
      {timers.map((timer) => (
        <li
          key={timer.unit}
          className="grid grid-cols-1 gap-x-4 gap-y-0.5 py-2 text-[13px] first:pt-0 last:pb-0 sm:grid-cols-[minmax(0,1fr)_auto_auto_auto] sm:items-baseline"
        >
          <span className="font-medium">{timer.label}</span>
          <span>{timerStatus(timer)}</span>
          <span className="text-muted">Last {formatTime(timer.lastAt)}</span>
          <span className="text-muted">Next {formatTime(timer.nextAt)}</span>
        </li>
      ))}
    </ul>
  );
}
