import type { ReactNode } from "react";

export function EmptyState({ children }: { children: ReactNode }) {
  return (
    <p className="rounded-[10px] border border-dashed border-line px-4 py-8 text-center text-[13px] text-muted">
      {children}
    </p>
  );
}
