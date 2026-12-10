import { addDays } from "@/shared/days";
import type { RunStep, Stats, TimerView } from "@/shared/types";

const SECOND_MS = 1_000;
const MINUTE_S = 60;
const HOUR_S = 3_600;
const WEEK_DAYS = 7;
export const CALENDAR_WEEKS = 5;
/** stats.json is rewritten every minute; three missed rewrites mean the ticker stopped. */
export const STALE_AFTER_MS = 3 * 60 * SECOND_MS;
const RESULT_LABELS: Record<string, string> = {
  success: "Succeeded",
  timeout: "Timed out",
  "exit-code": "Failed",
  signal: "Killed",
  stopped: "Stopped",
};
const SUCCESS = "success";
export const STATE_LABELS: Record<string, string> = {
  applied: "Applied",
  needs_human: "Needs human",
  apply_failed: "Apply failed",
  manual_only: "Manual",
};

// Built per call: the server's timezone is the host's, and tests set it.
function format(iso: string, options: Intl.DateTimeFormatOptions): string {
  return new Intl.DateTimeFormat("en-US", options).format(new Date(iso));
}

/** "Thu 6:08 PM", in the host's timezone. */
export function clock(iso: string): string {
  return format(iso, { weekday: "short", hour: "numeric", minute: "2-digit" });
}

/** "6:08 PM". */
export function timeOfDay(iso: string): string {
  return format(iso, { hour: "numeric", minute: "2-digit" });
}

/** "Thu Dec 10". */
export function shortDay(iso: string): string {
  return format(iso, { weekday: "short", month: "short", day: "numeric" });
}

/** "Dec 7" for a host-local day. */
export function dayName(day: string): string {
  return format(`${day}T00:00:00Z`, {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });
}

/** "59 s", "7 m", "1 h 3 m". */
export function duration(ms: number): string {
  const seconds = Math.max(0, Math.round(ms / SECOND_MS));
  if (seconds < MINUTE_S) return `${seconds} s`;
  if (seconds < HOUR_S) return `${Math.floor(seconds / MINUTE_S)} m`;
  return `${Math.floor(seconds / HOUR_S)} h ${Math.floor((seconds % HOUR_S) / MINUTE_S)} m`;
}

export function between(start: string, end: string | null, now: Date): string {
  const endMs = end === null ? now.getTime() : Date.parse(end);
  return duration(endMs - Date.parse(start));
}

export function resultLabel(result: string): string {
  return RESULT_LABELS[result] ?? result;
}

export function isFailure(result: string | null): boolean {
  return result !== null && result !== SUCCESS;
}

/** "OK", "exit 1", or "running" for a step that has not exited. */
export function stepOutcome(step: RunStep): string {
  if (step.exitStatus === null) return "running";
  return step.exitStatus === 0 ? "OK" : `exit ${step.exitStatus}`;
}

/** The card's status, first match: not installed, running, off, else the next run and its window. */
export function statusLines(timer: TimerView): string[] {
  if (!timer.installed) return ["Not installed"];
  if (timer.running) {
    const { label, step, steps, since } = timer.running;
    return [`Running: ${label} (${step} of ${steps}) since ${clock(since)}`];
  }
  if (!timer.enabled) return ["Off"];
  const lines = [`Next ${timer.nextAt === null ? "–" : clock(timer.nextAt)}`];
  if (timer.window)
    lines.push(
      `Window ${timeOfDay(timer.window.start)}–${timeOfDay(timer.window.end)}`,
    );
  return lines;
}

export function isStale(generatedAt: string, now: Date): boolean {
  return now.getTime() - Date.parse(generatedAt) > STALE_AFTER_MS;
}

export interface CalendarCell {
  day: string;
  auto: number;
  hand: number;
}

function monday(day: string): string {
  const weekday = new Date(`${day}T00:00:00Z`).getUTCDay();
  return addDays(day, -((weekday + WEEK_DAYS - 1) % WEEK_DAYS));
}

/** Five Monday-first weeks ending with today's; `counts` is null for the days after today. */
export function calendarGrid(
  days: Stats["days"],
  today: string,
): { day: string; counts: CalendarCell | null }[] {
  const byDay = new Map(days.map((day) => [day.day, day]));
  const start = addDays(monday(today), -WEEK_DAYS * (CALENDAR_WEEKS - 1));
  return Array.from({ length: WEEK_DAYS * CALENDAR_WEEKS }, (_, i) => {
    const day = addDays(start, i);
    if (day > today) return { day, counts: null };
    const counts = byDay.get(day);
    if (!counts) throw new Error(`stats.json has no count for ${day}`);
    return { day, counts };
  });
}

/** 0 for none, else 1 to 4 by share of the busiest day. */
export function shade(count: number, peak: number): number {
  if (count === 0) return 0;
  return Math.max(1, Math.ceil((4 * count) / Math.max(peak, 1)));
}

export interface Segment {
  key: string;
  label: string;
  color: string;
  count: number;
  percent: number;
}

/** One segment per outcome with an application, in legend order. */
export function weekSegments(
  week: Stats["weeks"][number],
  legend: Stats["outcomes"],
): Segment[] {
  return legend
    .filter(({ key }) => week.outcomes[key] > 0)
    .map(({ key, label, color }) => ({
      key,
      label,
      color,
      count: week.outcomes[key],
      percent: (100 * week.outcomes[key]) / week.applied,
    }));
}

const REPLY_OUTCOMES = [
  "track_offer",
  "track_interview",
  "track_rejection",
  "track_follow_up",
] as const;
const INTERVIEW_OUTCOMES = ["track_offer", "track_interview"] as const;

export function plural(count: number, word: string): string {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

export function percent(part: number, whole: number): string | null {
  return whole === 0 ? null : `${Math.round((100 * part) / whole)}%`;
}

/** "49 applied · 13 replied (27%) · 1 interview". */
export function weekLine(week: Stats["weeks"][number]): string {
  const replied = REPLY_OUTCOMES.reduce((n, key) => n + week.outcomes[key], 0);
  const interviews = INTERVIEW_OUTCOMES.reduce(
    (n, key) => n + week.outcomes[key],
    0,
  );
  const share = percent(replied, week.applied);
  const parts = [
    `${week.applied} applied`,
    `${replied} replied${share ? ` (${share})` : ""}`,
  ];
  if (interviews > 0) parts.push(plural(interviews, "interview"));
  return parts.join(" · ");
}

/** Each step's share of the step before it; "–" when that one is 0, nothing for the first. */
export function conversionShares(
  steps: Stats["conversion"]["steps"],
): (string | null)[] {
  return steps.map((step, i) =>
    i === 0 ? null : (percent(step.count, steps[i - 1].count) ?? "–"),
  );
}

/** A cause as words: "login_required" reads "login required". */
export function causeLabel(cause: string): string {
  return cause.replaceAll("_", " ");
}

export function attemptLabel(row: Stats["attempts"]["apply"][number]): string {
  const state = STATE_LABELS[row.state];
  return row.cause === null ? state : `${state}: ${causeLabel(row.cause)}`;
}

/** Applications among every apply outcome in the window. */
export function successRate(rows: Stats["attempts"]["apply"]): string | null {
  const total = rows.reduce((n, row) => n + row.count, 0);
  const applied = rows
    .filter((row) => row.state === "applied")
    .reduce((n, row) => n + row.count, 0);
  return percent(applied, total);
}
