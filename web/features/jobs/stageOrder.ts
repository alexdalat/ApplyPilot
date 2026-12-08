/** Active-tab stages in the order the owner works through them; any other stage follows, most jobs first. */
export const ACTIVE_STAGE_ORDER = [
  "needs_human",
  "apply_manually",
  "blocked_auth",
  "blocked_technical",
  "enriched",
  "scored_high",
  "manual_only",
  "tailored",
  "cover_ready",
];

export function orderStages(counts: Record<string, number>): string[] {
  const rank = (key: string) => {
    const i = ACTIVE_STAGE_ORDER.indexOf(key);
    return i === -1 ? ACTIVE_STAGE_ORDER.length : i;
  };
  return Object.keys(counts).sort(
    (a, b) => rank(a) - rank(b) || counts[b] - counts[a],
  );
}
