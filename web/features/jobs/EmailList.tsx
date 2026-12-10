import { emailKindLabel } from "@/shared/emails";
import type { TrackedEmail } from "@/shared/types";

const DAY = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
});

export const emailDay = (email: TrackedEmail) => DAY.format(new Date(email.at));

/** Each email on its own line: day, class, subject, and the sender when known. */
export function EmailList({
  emails,
}: {
  emails: (TrackedEmail & { sender?: string })[];
}) {
  return (
    <ol className="flex flex-col gap-1.5 text-[13px]">
      {emails.map((email) => (
        <li
          key={`${email.at}|${email.subject}`}
          className="grid grid-cols-[3.5rem_6.5rem_1fr] gap-x-2 max-sm:grid-cols-[3.5rem_1fr]"
        >
          <span className="text-muted tabular-nums">{emailDay(email)}</span>
          <span className="font-medium text-ink">
            {emailKindLabel(email.kind)}
          </span>
          <span className="min-w-0 wrap-anywhere text-ink max-sm:col-span-2">
            {email.subject}
            {email.sender && (
              <span className="block text-muted">{email.sender}</span>
            )}
          </span>
        </li>
      ))}
    </ol>
  );
}
