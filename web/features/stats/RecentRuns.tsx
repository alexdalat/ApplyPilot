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
      <ul className="grid grid-cols-[auto_auto_auto] justify-start gap-x-2.5 text-[12.5px] tabular-nums">
        {runs.map((run) => (
          <li key={run.startedAt} className="contents">
            <span>
              <span className="whitespace-nowrap">
                {shortDay(run.startedAt)}
              </span>{" "}
              <span className="whitespace-nowrap">
                {timeOfDay(run.startedAt)}
              </span>
            </span>
            <span className="whitespace-nowrap text-right text-muted">
              {between(run.startedAt, run.finishedAt, now)}
            </span>
            <span
              className={`whitespace-nowrap ${isFailure(run.result) ? "text-ga" : ""}`}
            >
              {resultLabel(run.result)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
