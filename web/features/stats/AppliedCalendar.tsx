import type { Stats } from "@/shared/types";
import { calendarGrid, shade } from "./stats";

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const SHADES = [
  "bg-soft",
  "bg-accent/20",
  "bg-accent/40",
  "bg-accent/60",
  "bg-accent/80",
];

export function AppliedCalendar({
  days,
  today,
}: {
  days: Stats["days"];
  today: string;
}) {
  const cells = calendarGrid(days, today);
  const peak = Math.max(...days.map((day) => day.auto + day.hand));
  const auto = days.reduce((n, day) => n + day.auto, 0);
  const hand = days.reduce((n, day) => n + day.hand, 0);
  return (
    <div className="flex flex-col gap-2">
      <div className="grid grid-cols-7 gap-1 text-center">
        {WEEKDAYS.map((weekday) => (
          <span key={weekday} className="text-[11.5px] text-muted">
            {weekday}
          </span>
        ))}
        {cells.map(({ day, counts }) => {
          if (counts === null) return <span key={day} />;
          const total = counts.auto + counts.hand;
          return (
            <span
              key={day}
              className={`flex min-h-10 flex-col items-center justify-center rounded-md leading-tight ${SHADES[shade(total, peak)]} ${day === today ? "ring-1 ring-accent" : ""}`}
            >
              <span className="text-[10.5px] text-muted">
                {Number(day.slice(8))}
              </span>
              <b className="text-[12.5px] tabular-nums">
                {total > 0 ? total : ""}
              </b>
            </span>
          );
        })}
      </div>
      <p className="text-[12.5px] text-muted tabular-nums">
        {days.length} days · Auto {auto} · By hand {hand}
      </p>
    </div>
  );
}
