import Link from "next/link";
import { notFound } from "next/navigation";
import { Fragment, Suspense } from "react";
import { CoverLetter } from "@/components/CoverLetter";
import { Loading } from "@/components/Loading";
import { MarkAppliedButton } from "@/components/MarkAppliedButton";
import { RetailorButton } from "@/components/RetailorButton";
import { Runs } from "@/components/Runs";
import { SkillBoard } from "@/components/SkillBoard";
import { type BlockGroup, groupBlocks } from "@/lib/blocks";
import { withEvidence } from "@/lib/evidence";
import { isWebUrl } from "@/lib/paste";
import { buildPreview, isPreviewStem } from "@/lib/preview";
import { documentHref, getSkillJob } from "@/lib/snapshot";
import {
  type Block,
  type GapStatus,
  type ResumeSource,
  SKILL_KINDS,
  type SkillJob,
  type SkillResult,
  type SkillStatus,
} from "@/lib/types";
import { skillIds } from "@/lib/wires";
import "../skill.css";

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
// `database` state of a job the owner applies to by hand (pasted or with no application URL).
const MANUAL_STATE = "manual_only";
const isGap = (result: SkillResult) =>
  result.status === "dropped" || result.status === "absent";

export default function Page({ params }: PageProps<"/skills/[stem]">) {
  return (
    <Suspense fallback={<Loading />}>
      <JobView params={params} />
    </Suspense>
  );
}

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
        <Runs runs={block.runs} />
      </li>
    );
  if (block.kind === "h")
    return (
      <h4 key={key}>
        <Runs runs={block.runs} />
      </h4>
    );
  return (
    <p key={key}>
      <Runs runs={block.runs} />
    </p>
  );
}

function resumeBlock(skills: SkillResult[]) {
  return function ResumeBlock(block: Block, key: number) {
    const body = <Runs runs={block.runs} />;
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
            title={result.note}
          >
            <div className="gap-top">
              <span className="gap-name">{result.name}</span>
              <Importance level={result.importance} />
            </div>
            {result.sources.length > 0 && (
              <div className="src">{result.sources.join(" · ")}</div>
            )}
          </li>
        ) : null,
      )}
    </ul>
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

async function JobView({
  params,
}: Pick<PageProps<"/skills/[stem]">, "params">) {
  const { stem } = await params;
  let job = await getSkillJob(stem);
  if (!job && isPreviewStem(stem)) {
    await buildPreview(stem);
    job = await getSkillJob(stem);
  }
  if (!job) notFound();
  const resume = withEvidence(job.resume, job.skills);
  const tailored = job.resumeSource === "tailored";

  return (
    <SkillBoard>
      <header className="top">
        <Link className="back" href="/skills">
          ← Jobs
        </Link>
        <div className="ttl">
          <h1>
            {job.company && <b>{job.company}</b>}
            {job.title}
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
              <a href={documentHref(job.resumePdf, job.resumeDownloadName)}>
                Resume PDF
              </a>
            )}
            {job.coverLetter && (
              <CoverLetter
                company={job.company}
                title={job.title}
                text={job.coverLetter}
                pdf={
                  job.coverLetterPdf
                    ? documentHref(
                        job.coverLetterPdf,
                        job.coverLetterDownloadName,
                      )
                    : undefined
                }
              />
            )}
            {job.tailoring?.retailorable && <RetailorButton url={job.url} />}
            {job.state === MANUAL_STATE && <MarkAppliedButton url={job.url} />}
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
                  title={result.note || STATUS_LABEL[result.status]}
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
