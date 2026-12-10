import type { TimerView } from "@/shared/types";
import { between, isFailure, resultLabel, shortDay, timeOfDay } from "./stats";

export function RecentRuns({
  runs,
  now,
}: {
  runs: TimerView["recent"];
  now: Date;
}) {
  if (runs.length === 0) return null;
  return (
    <div className="flex flex-col gap-1">
      <h3 className="text-[12px] font-medium text-muted">Recent runs</h3>
      <ul className="flex flex-col text-[12.5px] tabular-nums">
        {runs.map((run) => (
          <li
            key={run.startedAt}
            className="grid grid-cols-[minmax(0,1fr)_auto_auto] gap-x-3"
          >
            <span>
              {shortDay(run.startedAt)} {timeOfDay(run.startedAt)}
            </span>
            <span className="text-muted">
              {between(run.startedAt, run.finishedAt, now)}
            </span>
            <span className={isFailure(run.result) ? "text-ga" : undefined}>
              {resultLabel(run.result)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
