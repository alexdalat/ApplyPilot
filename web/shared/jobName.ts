import type { JobCard } from "./types";

const sameName = (a: string, b: string) =>
  a.trim().replace(/\s+/g, " ").toLocaleLowerCase() ===
  b.trim().replace(/\s+/g, " ").toLocaleLowerCase();

/** The discovery source worth a tag: null when there is none or it repeats the employer. */
export function sourceTag({
  company,
  site,
}: Pick<JobCard, "company" | "site">): string | null {
  if (!site.trim() || sameName(site, company)) return null;
  return site;
}

/** Employer then title on one line, or the title alone when the employer is unknown. */
export function jobLabel({
  company,
  title,
}: Pick<JobCard, "company" | "title">): string {
  return company ? `${company} · ${title}` : title;
}

/** Location, salary and source on one line; the employer is left out because it heads the card. */
export function cardFacts(
  job: Pick<JobCard, "company" | "site" | "location" | "salary">,
): string {
  return [job.location, job.salary, sourceTag(job)].filter(Boolean).join(" · ");
}
