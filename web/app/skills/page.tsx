import { connection } from "next/server";
import { Suspense } from "react";
import { Loading } from "@/components/Loading";
import { SkillTable } from "@/components/SkillTable";
import { averageMatch, gapBarWidths } from "@/lib/skillIndex";
import { getSkillIndex } from "@/lib/snapshot";
import "./skill.css";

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
  const widths = gapBarWidths(index.gaps);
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
          <ol className="granks">
            {index.gaps.map((gap, i) => (
              <li key={gap.name}>
                <span className="gname" title={gap.name}>
                  {gap.name}
                </span>
                <span className="gbar">
                  {gap.dropped > 0 && (
                    <i
                      className="gd"
                      style={{ width: `${widths[i].dropped}%` }}
                    />
                  )}
                  {gap.absent > 0 && (
                    <i
                      className="ga"
                      style={{ width: `${widths[i].absent}%` }}
                    />
                  )}
                </span>
                <b>{gap.dropped + gap.absent}</b>
              </li>
            ))}
          </ol>
        </aside>
      </main>
    </div>
  );
}
