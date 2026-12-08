import Link from "next/link";
import { notFound } from "next/navigation";
import { Fragment } from "react";
import { jobById } from "@/server/jobIndex";
import { buildPreview, previewStem } from "@/server/preview";
import { getSkillPage } from "@/server/snapshot";
import { documentHref, isJobId, isWebUrl, jobHref } from "@/shared/names";
import {
  type Block,
  type GapStatus,
  type ResumeSource,
  SKILL_KINDS,
  type SkillJob,
  type SkillResult,
  type SkillStatus,
} from "@/shared/types";
import { type BlockGroup, groupBlocks } from "./blocks";
import { withEvidence } from "./evidence";
import { Highlight } from "./Highlight";
import { SkillBoard } from "./SkillBoard";
import { skillIds } from "./wires";
import "./board.css";

const GAP_CLASS: Record<GapStatus, string> = { dropped: "gd", absent: "ga" };
const STATUS_LABEL: Record<SkillStatus, string> = {
  matched: "matched",
  implied: "by meaning",
  dropped: "dropped",
  absent: "absent",
};
const KIND_LABEL = { technical: "Technical", soft: "Soft" } as const;
const RESUME_HEADING: Record<ResumeSource, string> = {
  tailored: "Tailored resume",
  master: "Master resume",
};
const TAILORED_AT = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
});
const isGap = (result: SkillResult) =>
  result.status === "dropped" || result.status === "absent";

function Groups({
  groups,
  render,
}: {
  groups: BlockGroup[];
  render: (block: Block, key: number) => React.ReactNode;
}) {
  return groups.map((group, i) =>
    group.list ? (
      // biome-ignore lint/suspicious/noArrayIndexKey: block order is fixed for a snapshot
      <ul key={i}>{group.items.map((block, j) => render(block, j))}</ul>
    ) : (
      render(group.block, i)
    ),
  );
}

function JdBlock(block: Block, key: number) {
  if (block.kind === "li")
    return (
      <li key={key}>
        <Highlight runs={block.runs} />
      </li>
    );
  if (block.kind === "h")
    return (
      <h4 key={key}>
        <Highlight runs={block.runs} />
      </h4>
    );
  return (
    <p key={key}>
      <Highlight runs={block.runs} />
    </p>
  );
}

function resumeBlock(skills: SkillResult[]) {
  return function ResumeBlock(block: Block, key: number) {
    const body = <Highlight runs={block.runs} />;
    switch (block.kind) {
      case "name":
        return (
          <h3 key={key} className="cv-name">
            {body}
          </h3>
        );
      case "h":
        return <h4 key={key}>{body}</h4>;
      case "row":
        return (
          <div key={key} className="row">
            <span>{body}</span>
            <span className="r">{block.right}</span>
          </div>
        );
      case "li":
        return block.implied.length > 0 ? (
          <li key={key} className="implied" data-s={skillIds(block.implied)}>
            <span className="dots">
              {block.implied.map((i) => (
                <i key={i} className={skills[i].cls} />
              ))}
            </span>
            {body}
          </li>
        ) : (
          <li key={key}>{body}</li>
        );
      default:
        return <p key={key}>{body}</p>;
    }
  };
}

function Importance({ level }: { level: string }) {
  return <span className={`imp ${level}`}>{level}</span>;
}

function GapList({ job, status }: { job: SkillJob; status: GapStatus }) {
  return (
    <ul>
      {job.skills.map((result, i) =>
        result.status === status ? (
          <li
            key={result.name}
            className={`gap ${GAP_CLASS[status]}`}
            data-s={`s${i}`}
          >
            <div className="gap-top">
              <span className="gap-name">{result.name}</span>
              <Importance level={result.importance} />
            </div>
            {result.sources.length > 0 && (
              <div className="src">{result.sources.join(" · ")}</div>
            )}
            {result.note && (
              <details className="note">
                <summary>Note</summary>
                <p>{result.note}</p>
              </details>
            )}
          </li>
        ) : null,
      )}
    </ul>
  );
}

/** The judge's note on each skill the resume covers, readable by tap; gap notes sit on their gap. */
function Notes({ skills }: { skills: SkillResult[] }) {
  const noted = skills.flatMap((result, i) =>
    result.note && !isGap(result) ? [{ result, i }] : [],
  );
  if (noted.length === 0) return null;
  return (
    <details className="notes">
      <summary>Notes {noted.length}</summary>
      <ul>
        {noted.map(({ result, i }) => (
          <li key={result.name} data-s={`s${i}`}>
            <b>{result.name}</b> {STATUS_LABEL[result.status]}: {result.note}
          </li>
        ))}
      </ul>
    </details>
  );
}

function Kpi({
  value,
  label,
  cls,
}: {
  value: number;
  label: string;
  cls: string;
}) {
  return (
    <div className={`kpi ${cls}`}>
      <b>{value}</b>
      <span>{label}</span>
    </div>
  );
}

/** The skill board of a listed job; an untailored job's master-resume page is built on first open. */
export async function SkillBoardPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  if (!isJobId(id)) notFound();
  const card = await jobById(id);
  if (!card?.skillStem) notFound();
  let job = await getSkillPage(card.skillStem);
  if (!job && previewStem(card) !== null) {
    await buildPreview(card);
    job = await getSkillPage(card.skillStem);
  }
  if (!job) notFound();
  const resume = withEvidence(job.resume, job.skills);
  const tailored = job.resumeSource === "tailored";

  return (
    <SkillBoard>
      <header className="top">
        <Link className="back" href={jobHref(id)}>
          ← Job
        </Link>
        <div className="ttl">
          <h1>
            {job.company && <b>{job.company}</b>} {job.title}
          </h1>
          <div className="meta">
            <span>Fit {job.score ?? "–"}</span>
            <span>{job.state}</span>
            {job.tailoring && (
              <span className={job.tailoring.outdated ? "outdated" : undefined}>
                Tailored {TAILORED_AT.format(new Date(job.tailoring.at))}
                {job.tailoring.outdated && " (outdated)"}
              </span>
            )}
            {isWebUrl(job.url) && (
              <a href={job.url} target="_blank" rel="noopener">
                Posting ↗
              </a>
            )}
            {job.resumePdf && (
              <a
                href={documentHref({
                  file: job.resumePdf,
                  download: job.resumeDownloadName ?? "",
                })}
                download
              >
                Resume PDF
              </a>
            )}
          </div>
        </div>
        <div className="kpis">
          <svg
            className="match-ring"
            viewBox="0 0 36 36"
            role="img"
            aria-label={`${job.matchPercent}% matched`}
          >
            <circle className="track" cx="18" cy="18" r="15.9" />
            <circle
              className="fill"
              cx="18"
              cy="18"
              r="15.9"
              pathLength={100}
              strokeDasharray={`${job.matchPercent} 100`}
            />
            <text x="18" y="20.5">
              {job.matchPercent}%
            </text>
          </svg>
          <Kpi value={job.counts.matched} label="Matched" cls="k-m" />
          <Kpi value={job.counts.implied} label="By meaning" cls="k-i" />
          {tailored && (
            <Kpi value={job.counts.dropped} label="Dropped" cls="k-d" />
          )}
          <Kpi value={job.counts.absent} label="Missing" cls="k-a" />
        </div>
      </header>
      <nav className="legend">
        {SKILL_KINDS.map((kind) => (
          <Fragment key={kind}>
            <span className="kind-h">{KIND_LABEL[kind]}</span>
            {job.skills.map((result, i) =>
              isGap(result) || result.kind !== kind ? null : (
                <button
                  type="button"
                  key={result.name}
                  className={`chip ${result.cls}${result.status === "implied" ? " implied" : ""}`}
                  data-s={`s${i}`}
                >
                  <span className="sw" />
                  {result.name}
                  <Importance level={result.importance} />
                </button>
              ),
            )}
          </Fragment>
        ))}
      </nav>
      <div className="key">
        <span>
          <mark className="hl c3">skill</mark> Matched
        </span>
        <span>
          <span className="chip implied c3">
            <span className="sw" />
          </span>
          By meaning
        </span>
        <span>
          <span className="dots">
            <i className="c3" />
          </span>
          Bullet shows skill by meaning
        </span>
        {tailored && (
          <span>
            <mark className="gd">skill</mark> Dropped by tailoring
          </span>
        )}
        <span>
          <mark className="ga">skill</mark> Not in background
        </span>
      </div>
      <Notes skills={job.skills} />
      <main className="board">
        <section className="pane jd" id="jd">
          <h2>Job description</h2>
          <Groups groups={groupBlocks(job.jd)} render={JdBlock} />
        </section>
        <div className="gutter" />
        <section className="pane cv" id="resume">
          <h2>{RESUME_HEADING[job.resumeSource]}</h2>
          <div className="paper">
            <Groups
              groups={groupBlocks(resume)}
              render={resumeBlock(job.skills)}
            />
          </div>
        </section>
        <aside className="pane gaps">
          <h2>Gaps</h2>
          {tailored && (
            <>
              <h3 className="gd-h">
                Dropped by tailoring <b>{job.counts.dropped}</b>
              </h3>
              <GapList job={job} status="dropped" />
            </>
          )}
          <h3 className="ga-h">
            Not in background <b>{job.counts.absent}</b>
          </h3>
          <GapList job={job} status="absent" />
        </aside>
        <svg className="wires" aria-hidden="true" />
      </main>
    </SkillBoard>
  );
}
