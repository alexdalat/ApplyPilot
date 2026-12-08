import type { StageMeta } from "@/shared/types";

export function StageBadge({ stage }: { stage: StageMeta }) {
  return (
    <span
      className="rounded px-1.5 text-[11.5px] font-semibold"
      style={{ background: stage.bg, color: stage.fg }}
    >
      {stage.label}
    </span>
  );
}
