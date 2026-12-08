import type { FunnelStep } from "@/shared/types";

// A step with a few jobs still shows a sliver of bar.
const MIN_BAR_PERCENT = 1;

export function Funnel({ steps }: { steps: FunnelStep[] }) {
  const peak = Math.max(1, ...steps.map((step) => step.count));
  return (
    <div className="flex flex-col gap-1.5">
      {steps.map((step) => (
        <div
          key={step.label}
          className="grid grid-cols-[90px_1fr_auto] items-center gap-3 text-[12.5px] sm:grid-cols-[110px_1fr_70px]"
        >
          <span className="text-muted">{step.label}</span>
          <span className="h-2.5 overflow-hidden rounded bg-soft">
            <span
              className="block h-full rounded"
              style={{
                width: `${Math.max((100 * step.count) / peak, MIN_BAR_PERCENT)}%`,
                background: step.color,
              }}
            />
          </span>
          <b className="text-right tabular-nums">
            {step.count.toLocaleString()}
          </b>
        </div>
      ))}
    </div>
  );
}
