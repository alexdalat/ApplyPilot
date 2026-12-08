import type { ReactNode } from "react";

export function Section({
  title,
  aside,
  children,
}: {
  title: string;
  aside?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="flex min-w-0 flex-col gap-2 rounded-[10px] border border-line bg-panel px-4 py-3">
      <h2 className="flex items-center gap-2 text-[13px] font-semibold uppercase tracking-wide text-muted">
        <span className="flex-1">{title}</span>
        {aside}
      </h2>
      {children}
    </section>
  );
}
