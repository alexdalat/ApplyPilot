import { isWebUrl } from "@/shared/names";
import type { JobCard, JobDetail, PasteInput } from "@/shared/types";

const TEXT_FIELDS = ["title", "company", "link", "description"] as const;
// A submitted textarea's line breaks are CRLF (HTML form-data encoding); the pipeline stores LF text.
const CRLF = /\r\n?/g;

export function pastedJob(form: FormData): PasteInput {
  const text = (name: (typeof TEXT_FIELDS)[number]) => {
    const value = form.get(name);
    if (typeof value !== "string")
      throw new Error(`form field ${name} is missing`);
    return value.replace(CRLF, "\n").trim();
  };
  return {
    title: text("title"),
    company: text("company"),
    link: text("link"),
    description: text("description"),
    coverLetter: form.has("coverLetter"),
  };
}

/** Tailor job fields for a job the pipeline already has; its posting link lets the run find the same row. */
export function tailorPrefill(
  card: Pick<JobCard, "title" | "company" | "url" | "applicationUrl">,
  detail: Pick<JobDetail, "description">,
): PasteInput {
  return {
    title: card.title,
    company: card.company,
    link: isWebUrl(card.url) ? card.url : card.applicationUrl,
    description: detail.description ?? "",
    coverLetter: true,
  };
}
