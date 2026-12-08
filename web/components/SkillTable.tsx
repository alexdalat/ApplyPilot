"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { firstDirection, type SortKey, sortJobs } from "@/lib/skillIndex";
import { jobHref } from "@/shared/names";
import type { SkillJobHeader } from "@/shared/types";

const COLUMNS: [SortKey, string][] = [
  ["company", "Job"],
  ["fit", "Fit"],
  ["match", "Match"],
  ["matched", "Skills"],
  ["dropped", "Dropped"],
  ["missing", "Missing"],
  ["state", "State"],
];

export function SkillTable({ jobs }: { jobs: SkillJobHeader[] }) {
  const router = useRouter();
  const [sort, setSort] = useState<{ key: SortKey; direction: 1 | -1 } | null>(
    null,
  );
  const rows = sort ? sortJobs(jobs, sort.key, sort.direction) : jobs;

  const toggle = (key: SortKey) =>
    setSort((current) =>
      current?.key === key
        ? { key, direction: current.direction === 1 ? -1 : 1 }
        : { key, direction: firstDirection(key) },
    );

  return (
    <table>
      <thead>
        <tr>
          {COLUMNS.map(([key, label]) => (
            <th
              key={key}
              onClick={() => toggle(key)}
              className={
                sort?.key === key
                  ? sort.direction === 1
                    ? "asc"
                    : "desc"
                  : undefined
              }
            >
              {label}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((job) => {
          const href = `${jobHref(job.id)}/skills`;
          return (
            <tr key={job.stem} onClick={() => router.push(href)}>
              <td>
                <a href={href}>
                  {job.company && <b>{job.company}</b>} <span>{job.title}</span>
                </a>
              </td>
              <td className="num">{job.score ?? "–"}</td>
              <td>
                <div className="mbar">
                  <i style={{ width: `${job.matchPercent}%` }} />
                </div>
                <span className="mval">{job.matchPercent}%</span>
              </td>
              <td className="num">
                {job.counts.matched + job.counts.implied}/{job.total}
              </td>
              <td className="num d">{job.counts.dropped}</td>
              <td className="num a">{job.counts.absent}</td>
              <td className="st">{job.state}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
