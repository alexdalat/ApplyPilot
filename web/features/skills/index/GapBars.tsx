import type { GapRank, SkillKind } from "@/shared/types";
import { gapBarWidths } from "./skillIndex";

const KIND_LABEL: Record<SkillKind, string> = {
  technical: "Technical",
  soft: "Soft",
};

/** The most common gaps of one kind; a merged name lists its variants in a disclosure. */
export function GapBars({ kind, gaps }: { kind: SkillKind; gaps: GapRank[] }) {
  const widths = gapBarWidths(gaps);
  return (
    <div className="flex flex-col gap-1">
      <h3 className="mt-2 text-[11px] font-semibold uppercase tracking-wider text-muted">
        {KIND_LABEL[kind]}
      </h3>
      <ol className="flex flex-col gap-1.5">
        {gaps.map((gap, i) => (
          <li key={gap.name} className="flex flex-col gap-0.5 text-[12.5px]">
            <div className="flex items-baseline justify-between gap-3">
              <span className="min-w-0 font-medium wrap-anywhere">
                {gap.name}
              </span>
              <span className="shrink-0 text-[11.5px] text-muted tabular-nums">
                <span className="text-gd">{gap.dropped} dropped</span> ·{" "}
                <span className="text-ga">{gap.absent} missing</span> ·{" "}
                {gap.required} req
              </span>
            </div>
            <span className="flex h-[9px] overflow-hidden rounded-[3px] bg-soft">
              {gap.dropped > 0 && (
                <i
                  className="block h-full bg-gd"
                  style={{ width: `${widths[i].dropped}%` }}
                />
              )}
              {gap.absent > 0 && (
                <i
                  className="block h-full bg-ga"
                  style={{ width: `${widths[i].absent}%` }}
                />
              )}
            </span>
            {gap.variants.length > 1 && (
              <details className="text-[11.5px] text-muted">
                <summary className="flex min-h-10 cursor-pointer items-center">
                  {gap.variants.length} names
                </summary>
                <p className="pb-1 wrap-anywhere">{gap.variants.join(", ")}</p>
              </details>
            )}
          </li>
        ))}
      </ol>
    </div>
  );
}
