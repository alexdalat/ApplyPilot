"use client";

import { Button } from "@/ui/Button";

export default function ErrorPage({
  error,
  retry,
}: {
  error: unknown;
  retry: () => void;
}) {
  const digest =
    error instanceof Error &&
    "digest" in error &&
    typeof error.digest === "string"
      ? error.digest
      : null;
  return (
    <main className="flex flex-col items-start gap-3 px-3 py-6 text-[13px] sm:px-8">
      <h2 className="font-semibold text-ink">Something went wrong</h2>
      {digest && <code className="text-muted">{digest}</code>}
      <Button onClick={() => retry()}>Retry</Button>
    </main>
  );
}
