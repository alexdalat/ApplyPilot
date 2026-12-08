const HIGH_FIT = 7;
const MID_FIT = 5;

function scoreColor(score: number): string {
  if (score >= HIGH_FIT) return "#10b981";
  if (score >= MID_FIT) return "#f59e0b";
  return "#ef4444";
}

export function ScoreBadge({ score }: { score: number | null }) {
  if (score === null) return null;
  return (
    <span
      className="rounded-full px-2 text-[12px] font-bold text-white tabular-nums"
      style={{ background: scoreColor(score) }}
    >
      {score}
    </span>
  );
}
