import type { Stats } from "@/shared/types";
import { Bars } from "./Bars";
import { attemptLabel, causeLabel, dayName, successRate } from "./stats";

const TAILORED = "tailored";

export function Attempts({ attempts }: { attempts: Stats["attempts"] }) {
  const rate = successRate(attempts.apply);
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-1.5">
        <h3 className="text-[12.5px] font-medium">
          Apply since {dayName(attempts.since)}
          {rate && <span className="text-muted"> · {rate} applied</span>}
        </h3>
        <Bars
          rows={attempts.apply.map((row) => ({
            key: `${row.state}:${row.cause}`,
            label: attemptLabel(row),
            count: row.count,
          }))}
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <h3 className="text-[12.5px] font-medium">Tailoring</h3>
        <Bars
          rows={attempts.tailor.map((row) => ({
            key: row.cause,
            label: row.cause === TAILORED ? "Tailored" : causeLabel(row.cause),
            count: row.count,
          }))}
        />
      </div>
    </div>
  );
}
