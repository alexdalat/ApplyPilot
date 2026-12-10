import Link from "next/link";
import type { ReactNode } from "react";
import { TailorJobDialog } from "@/features/runs/TailorJobDialog";
import { LoginAlerts } from "./LoginAlerts";
import { NavLinks } from "./NavLinks";
import { RefreshButton, RefreshNotice } from "./RefreshButton";

const BRAND = "ApplyPilot";

function Brand() {
  return (
    <Link
      href="/"
      className="inline-flex min-h-10 items-center text-[15px] font-bold tracking-tight text-ink"
    >
      {BRAND}
    </Link>
  );
}

/** Header, nav and page; on a phone the nav is its own scrolling row under the brand row. */
export function AppShell({
  expiredLogins,
  children,
}: {
  expiredLogins: string[];
  children: ReactNode;
}) {
  return (
    <>
      <header className="flex flex-wrap items-center gap-x-3 border-b border-line bg-panel pt-1 sm:pb-1">
        <div className="order-1 pl-3 sm:pl-6">
          <Brand />
        </div>
        <nav className="order-3 flex w-full gap-1 overflow-x-auto px-2 sm:order-2 sm:w-auto sm:px-0">
          <NavLinks />
        </nav>
        <div className="order-2 ml-auto flex min-w-0 flex-wrap items-center justify-end gap-2 pr-3 sm:order-3 sm:pr-6">
          <LoginAlerts labels={expiredLogins} />
          <TailorJobDialog />
          <RefreshButton />
        </div>
        <div className="order-4 w-full">
          <RefreshNotice />
        </div>
      </header>
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
        {children}
      </div>
    </>
  );
}

/** The header while the status of runs is read. */
export function ShellFallback() {
  return (
    <header className="flex items-center border-b border-line bg-panel px-3 pt-1 sm:px-6 sm:pb-1">
      <Brand />
    </header>
  );
}
