import type { Stats } from "@/shared/types";
import { Bars } from "./Bars";
import { conversionShares, dayName } from "./stats";

export function Conversion({
  conversion,
}: {
  conversion: Stats["conversion"];
}) {
  const shares = conversionShares(conversion.steps);
  return (
    <div className="flex flex-col gap-1.5">
      <h3 className="text-[12.5px] font-medium">
        Found since {dayName(conversion.since)}
      </h3>
      <Bars
        rows={conversion.steps.map((step, i) => ({
          key: step.label,
          label: step.label,
          count: step.count,
          note: shares[i],
        }))}
      />
    </div>
  );
}
