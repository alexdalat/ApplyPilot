import type { Metadata, Viewport } from "next";
import { connection } from "next/server";
import { type ReactNode, Suspense } from "react";
import { AppShell, ShellFallback } from "@/features/shell/AppShell";
import { StatusProvider } from "@/features/shell/StatusProvider";
import { readStatus } from "@/server/status";
import "./globals.css";

export const metadata: Metadata = {
  title: "ApplyPilot",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
};

async function Shell({ children }: { children: ReactNode }) {
  // Read per request: the status poll compares its replies with what this render saw.
  await connection();
  return (
    <StatusProvider initial={await readStatus()}>
      <AppShell>{children}</AppShell>
    </StatusProvider>
  );
}

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body className="flex flex-col">
        <Suspense fallback={<ShellFallback />}>
          <Shell>{children}</Shell>
        </Suspense>
      </body>
    </html>
  );
}
