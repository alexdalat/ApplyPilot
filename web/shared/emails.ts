import type { TrackedEmail } from "./types";

const KIND_LABELS: Record<string, string> = {
  confirmation: "Confirmation",
  interview: "Interview",
  follow_up: "Follow-up",
  offer: "Offer",
  rejection: "Rejected",
};

/** How an email tracking classified reads on the page; a class older runs stored is shown as stored. */
export function emailKindLabel(kind: string): string {
  return KIND_LABELS[kind] ?? kind;
}

/** The newest email of a timeline the snapshot lists oldest first. */
export function latestEmail<T extends TrackedEmail>(emails: T[]): T | null {
  return emails.at(-1) ?? null;
}
