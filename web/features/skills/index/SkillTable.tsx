"use client";

import Link from "next/link";
import { type ChangeEvent, useState } from "react";
import { jobHref } from "@/shared/names";
import type { SkillJobHeader } from "@/shared/types";
import { INPUT } from "@/ui/Field";
import { firstDirection, type SortKey, sortJobs } from "./skillIndex";

const COLUMNS: [SortKey, string][] = [
  ["company", "Job"],
  ["fit", "Fit"],
  ["match", "Match"],
  ["matched", "Skills"],
  ["dropped", "Dropped"],
  ["missing", "Missing"],
  ["state", "State"],
];
const ROW_GRID =
  "sm:grid sm:grid-cols-[minmax(0,1fr)_3rem_9.5rem_4.5rem_5rem_5rem_7rem] sm:items-center sm:gap-3";
const ARROW = { 1: " ▲", [-1]: " ▼" } as const;
const SNAPSHOT_ORDER = "";

type Sort = { key: SortKey; direction: 1 | -1 } | null;

function MatchBar({ percent }: { percent: number }) {
  return (
    <span className="flex items-center gap-2">
      <span className="h-[7px] w-20 overflow-hidden rounded bg-soft">
        <span
          className="block h-full rounded bg-[linear-gradient(90deg,rgb(255_214_10),rgb(74_222_128))]"
          style={{ width: `${percent}%` }}
        />
      </span>
      <span className="tabular-nums">{percent}%</span>
    </span>
  );
}

/** Tailored jobs and how their resumes cover the skills each asks for; a stacked list below 640 px. */
export function SkillTable({ jobs }: { jobs: SkillJobHeader[] }) {
  const [sort, setSort] = useState<Sort>(null);
  const rows = sort ? sortJobs(jobs, sort.key, sort.direction) : jobs;

  const toggle = (key: SortKey) =>
    setSort((current) =>
      current?.key === key
        ? { key, direction: current.direction === 1 ? -1 : 1 }
        : { key, direction: firstDirection(key) },
    );
  const choose = (event: ChangeEvent<HTMLSelectElement>) => {
    const key = event.currentTarget.value as SortKey | typeof SNAPSHOT_ORDER;
    setSort(
      key === SNAPSHOT_ORDER ? null : { key, direction: firstDirection(key) },
    );
  };

  return (
    <div className="flex flex-col">
      <label className="flex items-center gap-2 px-3 pt-3 text-[12.5px] text-muted sm:hidden">
        Sort
        <select
          value={sort?.key ?? SNAPSHOT_ORDER}
          onChange={choose}
          className={`${INPUT} w-auto flex-1`}
        >
          <option value={SNAPSHOT_ORDER}>Default</option>
          {COLUMNS.map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <div
        className={`hidden border-b border-line px-3 text-[11px] font-semibold uppercase tracking-wider text-muted ${ROW_GRID}`}
      >
        {COLUMNS.map(([key, label]) => (
          <button
            key={key}
            type="button"
            onClick={() => toggle(key)}
            aria-pressed={sort?.key === key}
            className={`min-h-10 whitespace-nowrap uppercase ${key === "company" || key === "match" || key === "state" ? "text-left" : "text-right"}`}
          >
            {label}
            {sort?.key === key && ARROW[sort.direction]}
          </button>
        ))}
      </div>
      <ul className="flex flex-col divide-y divide-line">
        {rows.map((job) => (
          <li key={job.stem}>
            <Link
              href={jobHref(job.id)}
              className={`flex min-h-10 flex-col gap-1 px-3 py-2 text-[13px] text-ink hover:bg-soft ${ROW_GRID}`}
            >
              <span className="min-w-0 wrap-anywhere">
                {job.company && <b>{job.company}</b>}{" "}
                <span className="text-muted">{job.title}</span>
              </span>
              <span className="hidden text-right tabular-nums sm:block">
                {job.score ?? "–"}
              </span>
              <span className="hidden sm:block">
                <MatchBar percent={job.matchPercent} />
              </span>
              <span className="hidden text-right tabular-nums sm:block">
                {job.counts.matched + job.counts.implied}/{job.total}
              </span>
              <span className="hidden text-right font-semibold text-gd tabular-nums sm:block">
                {job.counts.dropped}
              </span>
              <span className="hidden text-right font-semibold text-ga tabular-nums sm:block">
                {job.counts.absent}
              </span>
              <span className="hidden text-[12px] text-muted sm:block">
                {job.state}
              </span>
              <span className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[12.5px] text-muted sm:hidden">
                <MatchBar percent={job.matchPercent} />
                <span>Fit {job.score ?? "–"}</span>
                <span>
                  {job.counts.matched + job.counts.implied}/{job.total} skills
                </span>
                <span className="text-gd">{job.counts.dropped} dropped</span>
                <span className="text-ga">{job.counts.absent} missing</span>
                <span>{job.state}</span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
