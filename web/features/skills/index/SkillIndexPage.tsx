import { connection } from "next/server";
import { getSkillIndex } from "@/server/snapshot";
import { SKILL_KINDS } from "@/shared/types";
import { EmptyState } from "@/ui/EmptyState";
import { GapBars } from "./GapBars";
import { SkillTable } from "./SkillTable";
import { averageMatch, gapsByKind } from "./skillIndex";

export async function SkillIndexPage() {
  await connection();
  const index = await getSkillIndex();
  const grouped = gapsByKind(index.gaps);
  return (
    <main className="flex flex-col gap-4 px-3 py-4 sm:px-8 sm:py-5">
      <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
        <h1 className="text-[18px] font-semibold">Skill match</h1>
        <span className="text-[12.5px] text-muted">
          {index.jobs.length} tailored jobs
        </span>
        <span className="text-[12.5px] text-muted">
          Avg match {averageMatch(index.jobs)}%
        </span>
        {index.pending > 0 && (
          <span className="text-[12.5px] text-muted">
            Pending extraction {index.pending}
          </span>
        )}
      </div>
      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
        <section className="min-w-0 overflow-hidden rounded-[10px] border border-line bg-panel">
          {index.jobs.length === 0 ? (
            <EmptyState>No tailored jobs</EmptyState>
          ) : (
            <SkillTable jobs={index.jobs} />
          )}
        </section>
        <aside className="flex flex-col gap-1 rounded-[10px] border border-line bg-panel px-4 py-3 lg:sticky lg:top-4">
          <h2 className="text-[13px] font-semibold">Most common gaps</h2>
          <div className="flex flex-wrap gap-x-4 text-[11.5px] text-muted">
            <span className="inline-flex items-center gap-1.5">
              <i className="size-2.5 rounded-[2px] bg-gd" />
              Dropped by tailoring
            </span>
            <span className="inline-flex items-center gap-1.5">
              <i className="size-2.5 rounded-[2px] bg-ga" />
              Not in background
            </span>
          </div>
          {SKILL_KINDS.map((kind) => (
            <GapBars key={kind} kind={kind} gaps={grouped[kind]} />
          ))}
        </aside>
      </div>
    </main>
  );
}
