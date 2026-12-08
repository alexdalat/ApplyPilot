export function DayHeading({ label, count }: { label: string; count: number }) {
  return (
    <h2 className="col-span-full mt-2 border-b border-line pb-1 text-[13px] font-semibold text-muted first:mt-0">
      {label} · <span className="tabular-nums">{count.toLocaleString()}</span>
    </h2>
  );
}
