// A row with a few still shows a sliver of bar.
const MIN_BAR_PERCENT = 1;

export interface Bar {
  key: string;
  label: string;
  count: number;
  /** Printed after the count, e.g. a share. */
  note?: string | null;
}

/** Label, bar and count per row; the bar is decoration, the printed count is the value. */
export function Bars({ rows, peak }: { rows: Bar[]; peak?: number }) {
  const top = Math.max(1, peak ?? 0, ...rows.map((row) => row.count));
  return (
    // One grid for every row, so the bars start and end at the same x whatever the count's width.
    <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1.5 text-[12.5px] sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)_auto]">
      {rows.map((row) => (
        <div key={row.key} className="contents">
          <span className="text-muted wrap-anywhere">{row.label}</span>
          <span aria-hidden className="h-2.5 overflow-hidden rounded bg-soft">
            {row.count > 0 && (
              <span
                className="block h-full rounded bg-accent"
                style={{
                  width: `${Math.max((100 * row.count) / top, MIN_BAR_PERCENT)}%`,
                }}
              />
            )}
          </span>
          <span className="text-right tabular-nums">
            <b>{row.count.toLocaleString()}</b>
            {row.note && <span className="text-muted"> {row.note}</span>}
          </span>
        </div>
      ))}
    </div>
  );
}
