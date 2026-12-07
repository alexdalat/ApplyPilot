import type { Metadata } from "next";
import { connection } from "next/server";
import { Suspense } from "react";
import { NavLinks, PlainNavLinks } from "@/components/NavLink";
import { PasteJob } from "@/components/PasteJob";
import {
  PendingRefreshButton,
  RefreshButton,
} from "@/components/RefreshButton";
import { refreshStatus } from "@/lib/refreshRun";
import "./globals.css";

export const metadata: Metadata = {
  title: "ApplyPilot",
};

async function Refresh() {
  // Read per request: the button compares its first status poll with the snapshot and run this render saw.
  await connection();
  return <RefreshButton rendered={await refreshStatus()} />;
}

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body className="flex flex-col">
        <header className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-line bg-panel px-3 py-1 sm:px-6">
          <span className="mr-3 text-[14px] font-bold tracking-tight">
            ApplyPilot
          </span>
          <nav className="flex gap-1">
            <Suspense fallback={<PlainNavLinks />}>
              <NavLinks />
            </Suspense>
          </nav>
          <div className="ml-auto flex min-w-0 items-center gap-2">
            <PasteJob />
            <Suspense fallback={<PendingRefreshButton />}>
              <Refresh />
            </Suspense>
          </div>
        </header>
        <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
          {children}
        </div>
      </body>
    </html>
  );
}
