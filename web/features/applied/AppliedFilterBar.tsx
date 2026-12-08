"use client";

import Form from "next/form";
import {
  DAY_LABELS,
  SORT_OPTIONS,
  submitOnChange,
} from "@/features/jobs/FilterBar";
import { DAY_WINDOWS } from "@/features/jobs/filters";
import { Select } from "@/ui/Select";
import { APPLIED_PATH, type AppliedFilters } from "./appliedFilters";

const WINDOW_OPTIONS = [
  { value: "", label: "Any" },
  ...DAY_WINDOWS.map((days) => ({
    value: String(days),
    label: DAY_LABELS[days],
  })),
];

export function AppliedFilterBar({ filters }: { filters: AppliedFilters }) {
  return (
    <Form
      action={APPLIED_PATH}
      className="grid w-full grid-cols-2 gap-2 sm:flex sm:w-auto sm:flex-wrap sm:items-center sm:gap-3"
    >
      {filters.stage && (
        <input type="hidden" name="stage" value={filters.stage} />
      )}
      <Select
        label="Applied"
        name="days"
        defaultValue={filters.days === null ? "" : String(filters.days)}
        options={WINDOW_OPTIONS}
        onChange={submitOnChange}
      />
      <Select
        label="Sort"
        name="sort"
        defaultValue={filters.sort === "newest" ? "" : filters.sort}
        options={SORT_OPTIONS}
        onChange={submitOnChange}
      />
      <input
        type="search"
        name="q"
        defaultValue={filters.query}
        placeholder="Search"
        aria-label="Search"
        className="col-span-2 min-h-10 w-full rounded-md border border-line bg-panel px-3 text-[14px] text-ink placeholder:text-muted sm:w-80"
      />
    </Form>
  );
}
