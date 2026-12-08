import type { StageMeta } from "@/shared/types";
import { Chip } from "@/ui/Chip";
import { orderStages } from "./stageOrder";

export function StageChips({
  counts,
  stages,
  selected,
  href,
  resume,
}: {
  counts: Record<string, number>;
  stages: Record<string, StageMeta>;
  selected: string | null;
  href: (stage: string | null) => string;
  resume: { on: boolean; count: number; href: string };
}) {
  return (
    <div className="flex flex-wrap gap-1.5">
      <Chip href={href(null)} on={selected === null}>
        All
      </Chip>
      {orderStages(counts).map((stage) => (
        <Chip
          key={stage}
          href={href(stage)}
          on={selected === stage}
          count={counts[stage]}
        >
          {stages[stage].label}
        </Chip>
      ))}
      <span className="mx-1 w-px self-stretch bg-line" aria-hidden="true" />
      <Chip href={resume.href} on={resume.on} count={resume.count}>
        Resume ready
      </Chip>
    </div>
  );
}
