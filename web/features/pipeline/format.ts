const TIME = new Intl.DateTimeFormat("en-US", {
  weekday: "short",
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
});

/** A timestamp in the server's timezone, which is the host's; "–" when there is none. */
export function formatTime(iso: string | null): string {
  return iso === null ? "–" : TIME.format(new Date(iso));
}
