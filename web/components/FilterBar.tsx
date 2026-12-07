"use client";

import Form from "next/form";
import type { ChangeEvent } from "react";
import type { PipelineFilters } from "@/lib/filters";
import { DAY_WINDOWS, MIN_SCORE_OPTIONS } from "@/lib/filters";

const DAY_LABELS: Record<(typeof DAY_WINDOWS)[number], string> = {
  1: "Today",
  2: "2 days",
  7: "Week",
  14: "2 weeks",
  30: "Month",
};
const LABEL =
  "flex min-w-0 flex-col gap-1 text-[12.5px] text-muted sm:flex-row sm:items-center sm:gap-2";
const SELECT =
  "min-h-10 w-full rounded-md border border-line bg-panel px-2 text-ink sm:w-auto";

function submitOnChange(event: ChangeEvent<HTMLSelectElement>) {
  event.currentTarget.form?.requestSubmit();
}

export function FilterBar({ filters }: { filters: PipelineFilters }) {
  const options = MIN_SCORE_OPTIONS.includes(
    filters.minScore as (typeof MIN_SCORE_OPTIONS)[number],
  )
    ? MIN_SCORE_OPTIONS
    : [...MIN_SCORE_OPTIONS, filters.minScore].sort((a, b) => a - b);
  return (
    <Form
      action="/"
      className="grid w-full grid-cols-3 gap-2 sm:flex sm:w-auto sm:flex-wrap sm:items-center sm:gap-3"
    >
      <input type="hidden" name="tab" value={filters.tab} />
      {filters.stage && (
        <input type="hidden" name="stage" value={filters.stage} />
      )}
      {/* Empty values are the defaults and leave the URL clean. */}
      <label className={LABEL}>
        Posted
        <select
          name="days"
          defaultValue={filters.days ?? ""}
          onChange={submitOnChange}
          className={SELECT}
        >
          <option value="">Any</option>
          {DAY_WINDOWS.map((days) => (
            <option key={days} value={days}>
              {DAY_LABELS[days]}
            </option>
          ))}
        </select>
      </label>
      <label className={LABEL}>
        Sort
        <select
          name="sort"
          defaultValue={filters.sort === "newest" ? "" : filters.sort}
          onChange={submitOnChange}
          className={SELECT}
        >
          <option value="">Newest</option>
          <option value="fit">Best fit</option>
        </select>
      </label>
      <label className={LABEL}>
        Min score
        <select
          name="min"
          defaultValue={filters.minScore}
          onChange={submitOnChange}
          className={SELECT}
        >
          {options.map((score) => (
            <option key={score} value={score}>
              {score === 0 ? "Any" : `${score}+`}
            </option>
          ))}
        </select>
      </label>
      <input
        type="search"
        name="q"
        defaultValue={filters.query}
        placeholder="Search"
        className="col-span-3 min-h-10 w-full rounded-md border border-line bg-panel px-3 text-[13px] text-ink placeholder:text-muted sm:w-80"
      />
    </Form>
  );
}
