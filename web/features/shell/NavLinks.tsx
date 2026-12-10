"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { TOUCH } from "@/ui/styles";
import { RunsBadge } from "./RunsBadge";

const LINKS = [
  ["/", "Jobs"],
  ["/applied", "Applied"],
  ["/pipeline", "Pipeline"],
  ["/stats", "Stats"],
  ["/skills", "Skills"],
  ["/runs", "Runs"],
] as const;

function isCurrent(href: string, pathname: string): boolean {
  if (href === "/") return pathname === "/" || pathname.startsWith("/jobs/");
  return pathname === href || pathname.startsWith(`${href}/`);
}

export function NavLinks() {
  const pathname = usePathname();
  return LINKS.map(([href, label]) => (
    <Link
      key={href}
      href={href}
      aria-current={isCurrent(href, pathname) ? "page" : undefined}
      className={`${TOUCH} shrink-0 gap-1.5 whitespace-nowrap rounded-md px-2.5 text-[13.5px] font-medium ${isCurrent(href, pathname) ? "bg-soft text-ink" : "text-muted hover:text-ink"}`}
    >
      {label}
      {href === "/runs" && <RunsBadge />}
    </Link>
  ));
}
