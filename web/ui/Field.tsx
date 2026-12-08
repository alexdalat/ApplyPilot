import type { ReactNode } from "react";

export const INPUT =
  "min-h-10 w-full rounded-md border border-line bg-panel px-3 py-1.5 text-[14px] text-ink";

/** A label above its control. */
export function Field({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  return (
    // biome-ignore lint/a11y/noLabelWithoutControl: the control arrives as children
    <label className="flex min-w-0 flex-col gap-1 text-[12.5px] text-muted">
      {label}
      {children}
    </label>
  );
}
