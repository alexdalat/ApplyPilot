"use client";

import Form from "next/form";
import type { PipelineFilters } from "@/lib/filters";
import { MIN_SCORE_OPTIONS } from "@/lib/filters";

export function FilterBar({ filters }: { filters: PipelineFilters }) {
  const options = MIN_SCORE_OPTIONS.includes(
    filters.minScore as (typeof MIN_SCORE_OPTIONS)[number],
  )
    ? MIN_SCORE_OPTIONS
    : [...MIN_SCORE_OPTIONS, filters.minScore].sort((a, b) => a - b);
  return (
    <Form action="/" className="flex flex-wrap items-center gap-3">
      <input type="hidden" name="tab" value={filters.tab} />
      {filters.stage && (
        <input type="hidden" name="stage" value={filters.stage} />
      )}
      <label className="flex items-center gap-2 text-[12.5px] text-muted">
        Min score
        <select
          name="min"
          defaultValue={filters.minScore}
          onChange={(event) => event.currentTarget.form?.requestSubmit()}
          className="rounded-md border border-line bg-panel px-2 py-1 text-ink"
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
        placeholder="Search title, company, site, location"
        className="w-80 rounded-md border border-line bg-panel px-3 py-1 text-[13px] text-ink placeholder:text-muted"
      />
    </Form>
  );
}
