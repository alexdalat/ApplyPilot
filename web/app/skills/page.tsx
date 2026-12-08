import { connection } from "next/server";
import { Suspense } from "react";
import { SkillTable } from "@/components/SkillTable";
import {
  averageMatch,
  gapBarWidths,
  gapsByKind,
  variantsTitle,
} from "@/lib/skillIndex";
import { getSkillIndex } from "@/server/snapshot";
import { type GapRank, SKILL_KINDS, type SkillKind } from "@/shared/types";
import { Loading } from "@/ui/Loading";
import "@/features/skills/board/board.css";

export default function Page() {
  return (
    <Suspense fallback={<Loading />}>
      <SkillIndexView />
    </Suspense>
  );
}

async function SkillIndexView() {
  await connection();
  const index = await getSkillIndex();
  const grouped = gapsByKind(index.gaps);
  return (
    <div className="sm skillindex">
      <header className="top idx">
        <div className="ttl">
          <h1>Skill match</h1>
          <div className="meta">
            <span>{index.jobs.length} tailored jobs</span>
            <span>Avg match {averageMatch(index.jobs)}%</span>
            {index.pending > 0 && (
              <span>Pending extraction {index.pending}</span>
            )}
          </div>
        </div>
      </header>
      <main className="overview">
        <section className="card">
          <SkillTable jobs={index.jobs} />
        </section>
        <aside className="card">
          <h2>Most common gaps</h2>
          <div className="glegend">
            <span>
              <i className="gd" />
              Dropped by tailoring
            </span>
            <span>
              <i className="ga" />
              Not in background
            </span>
          </div>
          {SKILL_KINDS.map((kind) => (
            <GapSection key={kind} kind={kind} gaps={grouped[kind]} />
          ))}
        </aside>
      </main>
    </div>
  );
}

const KIND_LABEL: Record<SkillKind, string> = {
  technical: "Technical",
  soft: "Soft",
};

function GapSection({ kind, gaps }: { kind: SkillKind; gaps: GapRank[] }) {
  const widths = gapBarWidths(gaps);
  return (
    <>
      <h3 className="gkind">{KIND_LABEL[kind]}</h3>
      <ol className="granks">
        {gaps.map((gap, i) => (
          <li key={gap.name} title={variantsTitle(gap)}>
            <span className="gname">
              {gap.name}
              {gap.variants.length > 1 && (
                <small>{gap.variants.slice(1).join(", ")}</small>
              )}
            </span>
            <span className="gbar">
              {gap.dropped > 0 && (
                <i className="gd" style={{ width: `${widths[i].dropped}%` }} />
              )}
              {gap.absent > 0 && (
                <i className="ga" style={{ width: `${widths[i].absent}%` }} />
              )}
            </span>
            <b
              title={`${gap.dropped} dropped, ${gap.absent} not in background`}
            >
              {gap.dropped}/{gap.absent}
            </b>
            <em title="Jobs requiring it">{gap.required} req</em>
          </li>
        ))}
      </ol>
    </>
  );
}
