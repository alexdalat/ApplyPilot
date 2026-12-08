import {
  type GapRank,
  SKILL_KINDS,
  type SkillJobHeader,
  type SkillKind,
} from "@/shared/types";

export const SORT_KEYS = [
  "company",
  "fit",
  "match",
  "matched",
  "dropped",
  "missing",
  "state",
] as const;
export type SortKey = (typeof SORT_KEYS)[number];
export const NUMERIC_KEYS: ReadonlySet<SortKey> = new Set([
  "fit",
  "match",
  "matched",
  "dropped",
  "missing",
]);
const UNSCORED = -1;

export function sortValue(job: SkillJobHeader, key: SortKey): string | number {
  switch (key) {
    case "company":
      return job.company.toLocaleLowerCase();
    case "fit":
      return job.score ?? UNSCORED;
    case "match":
      return job.matchPercent;
    case "matched":
      return job.counts.matched + job.counts.implied;
    case "dropped":
      return job.counts.dropped;
    case "missing":
      return job.counts.absent;
    case "state":
      return job.state;
  }
}

/** Numeric columns sort high-first on the first click, text columns A-Z. */
export function firstDirection(key: SortKey): 1 | -1 {
  return NUMERIC_KEYS.has(key) ? -1 : 1;
}

export function sortJobs(
  jobs: SkillJobHeader[],
  key: SortKey,
  direction: 1 | -1,
): SkillJobHeader[] {
  return [...jobs].sort((a, b) => {
    const x = sortValue(a, key);
    const y = sortValue(b, key);
    return (x > y ? 1 : x < y ? -1 : 0) * direction;
  });
}

export function averageMatch(jobs: SkillJobHeader[]): number {
  if (jobs.length === 0) return 0;
  return Math.round(
    jobs.reduce((sum, job) => sum + job.matchPercent, 0) / jobs.length,
  );
}

/** Bar widths in percent of the most frequent gap, per gap status. */
export function gapBarWidths(
  gaps: GapRank[],
): { dropped: number; absent: number }[] {
  if (gaps.length === 0) return [];
  const peak = Math.max(...gaps.map((gap) => gap.dropped + gap.absent));
  return gaps.map((gap) => ({
    dropped: (100 * gap.dropped) / peak,
    absent: (100 * gap.absent) / peak,
  }));
}

/** Gaps per kind, each keeping the exporter's best-target-first order. */
export function gapsByKind(gaps: GapRank[]): Record<SkillKind, GapRank[]> {
  const grouped: Record<SkillKind, GapRank[]> = { technical: [], soft: [] };
  for (const gap of gaps) {
    if (!SKILL_KINDS.includes(gap.kind))
      throw new Error(`gap "${gap.name}" has unknown kind "${gap.kind}"`);
    grouped[gap.kind].push(gap);
  }
  return grouped;
}

/** Hover text listing the merged names, empty when nothing was merged. */
export function variantsTitle(gap: GapRank): string {
  return gap.variants.length > 1 ? gap.variants.join(", ") : "";
}
