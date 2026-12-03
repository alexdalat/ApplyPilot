"use client";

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
    <main className="flex flex-col items-start gap-3 px-8 py-6 text-[13px]">
      <h2 className="font-semibold text-ink">Something went wrong</h2>
      {digest && <code className="text-muted">{digest}</code>}
      <button
        type="button"
        onClick={() => retry()}
        className="rounded-full border border-line bg-soft px-3 py-0.5 text-[12.5px] text-ink hover:border-accent"
      >
        Retry
      </button>
    </main>
  );
}
