const DAY_MS = 86_400_000;
const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
];
const DAY = /^(\d{4})-(\d{2})-(\d{2})$/;

const pad = (n: number) => String(n).padStart(2, "0");

/** The calendar date of `date` in the server's timezone, which is the host's: the export writes `announcedOn` in host-local dates too. */
export function localDay(date: Date): string {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

function parseDay(day: string): Date {
  const match = DAY.exec(day);
  if (!match) throw new Error(`not a YYYY-MM-DD date: ${day}`);
  return new Date(
    Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3])),
  );
}

export function addDays(day: string, days: number): string {
  const date = new Date(parseDay(day).getTime() + days * DAY_MS);
  return `${date.getUTCFullYear()}-${pad(date.getUTCMonth() + 1)}-${pad(date.getUTCDate())}`;
}

/** Whether `announcedOn` falls in the last `days` calendar days, today included. */
export function withinDays(
  announcedOn: string,
  days: number,
  today: string,
): boolean {
  return announcedOn >= addDays(today, 1 - days);
}

/** "Today", "Yesterday", else "Mon Dec 2", with the year when it is not this year's. */
export function dayLabel(day: string, today: string): string {
  if (day === today) return "Today";
  if (day === addDays(today, -1)) return "Yesterday";
  const date = parseDay(day);
  const label = `${WEEKDAYS[date.getUTCDay()]} ${MONTHS[date.getUTCMonth()]} ${date.getUTCDate()}`;
  return day.slice(0, 4) === today.slice(0, 4)
    ? label
    : `${label} ${date.getUTCFullYear()}`;
}
