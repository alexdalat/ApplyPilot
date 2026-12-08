import { dayLabel } from "@/shared/days";
import type { ActivityDay } from "@/shared/types";
import { ACTIVITY_COLUMNS, activityTotals } from "./activity";

const TOTAL = "14 days";

/** A table from 640 px up; below it each day is a block of label and count pairs, so nothing scrolls sideways. */
export function ActivityTable({
  days,
  today,
}: {
  days: ActivityDay[];
  today: string;
}) {
  const totals = activityTotals(days);
  const rows = [
    ...days.map((day) => ({
      key: day.day,
      label: dayLabel(day.day, today),
      counts: day,
    })),
    { key: "total", label: TOTAL, counts: totals },
  ];
  return (
    <>
      <table className="hidden w-full text-[13px] tabular-nums sm:table">
        <thead>
          <tr className="border-b border-line text-left text-[12px] text-muted">
            <th className="py-1.5 pr-3 font-medium">Day</th>
            {ACTIVITY_COLUMNS.map(([key, label]) => (
              <th key={key} className="px-2 py-1.5 text-right font-medium">
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr
              key={row.key}
              className={`border-b border-line last:border-0 ${row.key === "total" ? "font-semibold" : ""}`}
            >
              <td className="py-1.5 pr-3">{row.label}</td>
              {ACTIVITY_COLUMNS.map(([key]) => (
                <td
                  key={key}
                  className={`px-2 py-1.5 text-right ${row.counts[key] === 0 ? "text-muted" : ""}`}
                >
                  {row.counts[key].toLocaleString()}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <ul className="flex flex-col divide-y divide-line sm:hidden">
        {rows.map((row) => (
          <li key={row.key} className="py-2 first:pt-0 last:pb-0">
            <p
              className={`text-[13px] ${row.key === "total" ? "font-semibold" : "font-medium"}`}
            >
              {row.label}
            </p>
            <dl className="grid grid-cols-2 gap-x-4 text-[12.5px] tabular-nums">
              {ACTIVITY_COLUMNS.map(([key, label]) => (
                <div key={key} className="flex justify-between gap-2">
                  <dt className="text-muted">{label}</dt>
                  <dd>{row.counts[key].toLocaleString()}</dd>
                </div>
              ))}
            </dl>
          </li>
        ))}
      </ul>
    </>
  );
}
