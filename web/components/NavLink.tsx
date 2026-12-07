"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  ["/", "Pipeline"],
  ["/skills", "Skill match"],
] as const;

function isActive(href: string, pathname: string | null): boolean {
  if (pathname === null) return false;
  return href === "/" ? pathname === "/" : pathname.startsWith(href);
}

function Links({ pathname }: { pathname: string | null }) {
  return LINKS.map(([href, label]) => (
    <Link
      key={href}
      href={href}
      className={`inline-flex min-h-10 items-center rounded-md px-2.5 text-[13px] font-medium ${isActive(href, pathname) ? "bg-soft text-ink" : "text-muted hover:text-ink"}`}
    >
      {label}
    </Link>
  ));
}

export function NavLinks() {
  return <Links pathname={usePathname()} />;
}

/** Shown while the current path is unknown (prerendered shell of a dynamic route). */
export function PlainNavLinks() {
  return <Links pathname={null} />;
}
