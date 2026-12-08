"use client";

import Form from "next/form";
import type { ChangeEvent } from "react";
import { Select } from "@/ui/Select";
import { DAY_WINDOWS, type JobFilters, MIN_SCORE_OPTIONS } from "./filters";

export const DAY_LABELS: Record<(typeof DAY_WINDOWS)[number], string> = {
  1: "Today",
  2: "2 days",
  7: "Week",
  14: "2 weeks",
  30: "Month",
};
// Empty values are the defaults and leave the URL clean.
const POSTED_OPTIONS = [
  { value: "", label: "Any" },
  ...DAY_WINDOWS.map((days) => ({
    value: String(days),
    label: DAY_LABELS[days],
  })),
];
export const SORT_OPTIONS = [
  { value: "", label: "Newest" },
  { value: "fit", label: "Best fit" },
];

export function submitOnChange(event: ChangeEvent<HTMLSelectElement>) {
  event.currentTarget.form?.requestSubmit();
}

export function FilterBar({ filters }: { filters: JobFilters }) {
  const scores = MIN_SCORE_OPTIONS.includes(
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
      {filters.resumeReady && <input type="hidden" name="resume" value="1" />}
      <Select
        label="Posted"
        name="days"
        defaultValue={filters.days === null ? "" : String(filters.days)}
        options={POSTED_OPTIONS}
        onChange={submitOnChange}
      />
      <Select
        label="Sort"
        name="sort"
        defaultValue={filters.sort === "newest" ? "" : filters.sort}
        options={SORT_OPTIONS}
        onChange={submitOnChange}
      />
      <Select
        label="Min score"
        name="min"
        defaultValue={String(filters.minScore)}
        options={scores.map((score) => ({
          value: String(score),
          label: score === 0 ? "Any" : `${score}+`,
        }))}
        onChange={submitOnChange}
      />
      <input
        type="search"
        name="q"
        defaultValue={filters.query}
        placeholder="Search"
        aria-label="Search"
        className="col-span-3 min-h-10 w-full rounded-md border border-line bg-panel px-3 text-[14px] text-ink placeholder:text-muted sm:w-80"
      />
    </Form>
  );
}
