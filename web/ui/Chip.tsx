import Link from "next/link";
import type { ReactNode } from "react";
import { TOUCH } from "./styles";

export function Chip({
  href,
  on,
  count,
  children,
}: {
  href: string;
  on: boolean;
  count?: number;
  children: ReactNode;
}) {
  return (
    <Link
      href={href}
      aria-current={on ? "page" : undefined}
      className={`${TOUCH} gap-1.5 whitespace-nowrap rounded-full border px-3 text-[12.5px] ${on ? "border-accent bg-soft text-ink" : "border-transparent bg-soft text-muted hover:text-ink"}`}
    >
      {children}
      {count !== undefined && (
        <span className="tabular-nums">{count.toLocaleString()}</span>
      )}
    </Link>
  );
}
