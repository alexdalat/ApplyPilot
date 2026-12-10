import type { ReactNode } from "react";
import type { Stats, TimerView } from "@/shared/types";
import { RecentRuns } from "./RecentRuns";
import {
  between,
  isFailure,
  resultLabel,
  shortDay,
  statusLines,
  stepOutcome,
  timeOfDay,
} from "./stats";

const DAILY_UNIT = "applypilot-daily";
const DISCOVER_UNIT = "applypilot-discover";

function Line({ children }: { children: ReactNode }) {
  return <p className="text-[12.5px] tabular-nums">{children}</p>;
}

function LastRun({
  last,
  now,
}: {
  last: NonNullable<TimerView["last"]>;
  now: Date;
}) {
  const counts = last.counts.filter((count) => count.count > 0);
  return (
    <div className="flex flex-col gap-1">
      {last.finishedAt !== null && last.result !== null && (
        <Line>
          <span className="text-muted">Last run </span>
          {shortDay(last.startedAt)} {timeOfDay(last.startedAt)} ·{" "}
          {between(last.startedAt, last.finishedAt, now)} ·{" "}
          <span className={isFailure(last.result) ? "text-ga" : undefined}>
            {resultLabel(last.result)}
          </span>
        </Line>
      )}
      <ul className="flex flex-col text-[12.5px] tabular-nums">
        {last.steps.map((step) => (
          <li key={step.startedAt}>
            {step.label} · {between(step.startedAt, step.finishedAt, now)} ·{" "}
            <span
              className={
                step.exitStatus !== null && step.exitStatus !== 0
                  ? "text-ga"
                  : undefined
              }
            >
              {stepOutcome(step)}
            </span>
          </li>
        ))}
      </ul>
      {counts.length > 0 && (
        <ul className="flex flex-wrap gap-1.5">
          {counts.map((count) => (
            <li
              key={count.label}
              className="rounded-full bg-soft px-2.5 py-0.5 text-[12px] tabular-nums"
            >
              {count.label} {count.count.toLocaleString()}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function DailyQueue({
  daily,
}: {
  daily: NonNullable<Stats["queue"]["daily"]>;
}) {
  const { tailor, apply } = daily;
  const applyNotes = [
    apply.parked > 0 && `${apply.parked} parked to retry`,
    apply.manual > 0 && `${apply.manual} manual ATS`,
    apply.overCap > 0 && `${apply.overCap} over company cap`,
  ].filter(Boolean);
  return (
    <div className="flex flex-col gap-0.5">
      <h3 className="text-[12px] font-medium text-muted">If it ran now</h3>
      <Line>
        Tailor {tailor.take} of {tailor.eligible} · Limit {tailor.limit}
        {tailor.overCap > 0 && ` · ${tailor.overCap} over company cap`}
      </Line>
      <Line>
        Apply {apply.take} · Ready now {apply.ready}
        {apply.limit > 0 && ` · Limit ${apply.limit}`}
      </Line>
      {applyNotes.length > 0 && (
        <Line>
          <span className="text-muted">{applyNotes.join(" · ")}</span>
        </Line>
      )}
    </div>
  );
}

function TimerCard({
  timer,
  queue,
  now,
}: {
  timer: TimerView;
  queue: Stats["queue"];
  now: Date;
}) {
  return (
    <li className="flex min-w-0 flex-col gap-2 rounded-lg border border-line px-3 py-2.5">
      <div>
        <h3 className="font-medium">{timer.label}</h3>
        {statusLines(timer).map((line) => (
          <p key={line} className="text-[12.5px] tabular-nums">
            {line}
          </p>
        ))}
      </div>
      {timer.unit === DAILY_UNIT && queue.daily && (
        <DailyQueue daily={queue.daily} />
      )}
      {timer.unit === DISCOVER_UNIT && (
        <Line>
          Waiting: enrich {queue.crawl.enrich.toLocaleString()} · score{" "}
          {queue.crawl.score.toLocaleString()}
        </Line>
      )}
      {timer.last && <LastRun last={timer.last} now={now} />}
      <RecentRuns runs={timer.recent} now={now} />
    </li>
  );
}

export function NextRuns({ stats, now }: { stats: Stats; now: Date }) {
  if (stats.timers === null)
    return <p className="text-[13px] text-muted">No systemd on this host</p>;
  return (
    <ul className="grid grid-cols-1 gap-3 lg:grid-cols-3">
      {stats.timers.map((timer) => (
        <TimerCard
          key={timer.unit}
          timer={timer}
          queue={stats.queue}
          now={now}
        />
      ))}
    </ul>
  );
}
