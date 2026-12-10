import type { Stats } from "@/shared/types";
import { dayName, weekLine, weekSegments } from "./stats";

export function WeekOutcomes({
  weeks,
  legend,
}: {
  weeks: Stats["weeks"];
  legend: Stats["outcomes"];
}) {
  return (
    <div className="flex flex-col gap-3">
      <ul className="flex flex-wrap gap-x-3 gap-y-1 text-[12px] text-muted">
        {legend.map((item) => (
          <li key={item.key} className="flex items-center gap-1.5">
            <span
              aria-hidden
              className="inline-block size-2.5 rounded-sm"
              style={{ background: item.color }}
            />
            {item.label}
          </li>
        ))}
      </ul>
      <ul className="flex flex-col gap-3">
        {weeks.map((week) => {
          const segments = weekSegments(week, legend);
          return (
            <li key={week.week} className="flex flex-col gap-1">
              <span className="text-[12.5px] font-medium">
                Week of {dayName(week.week)}
              </span>
              <span
                aria-hidden
                className="flex h-3 w-full overflow-hidden rounded bg-soft"
              >
                {segments.map((segment) => (
                  <span
                    key={segment.key}
                    className="h-full"
                    style={{
                      width: `${segment.percent}%`,
                      background: segment.color,
                    }}
                  />
                ))}
              </span>
              <span className="text-[12.5px] tabular-nums">
                {weekLine(week)}
              </span>
              <span className="text-[12px] text-muted tabular-nums">
                {segments.map((segment, i) => (
                  <span key={segment.key}>
                    {i > 0 && " · "}
                    <span className="whitespace-nowrap">
                      {segment.label} {segment.count}
                    </span>
                  </span>
                ))}
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
