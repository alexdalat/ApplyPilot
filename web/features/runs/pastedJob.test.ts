import { describe, expect, it } from "vitest";
import { makeCard } from "@/test/fixtures";
import { pastedJob, tailorPrefill } from "./pastedJob";

function form(fields: Record<string, string>): FormData {
  const data = new FormData();
  for (const [name, value] of Object.entries(fields)) data.set(name, value);
  return data;
}

describe("pastedJob", () => {
  it("trims every text field and reads a checked box as true", () => {
    expect(
      pastedJob(
        form({
          title: "  ML Engineer ",
          company: "Grist\n",
          link: " https://example.com/job/1 ",
          description: "\n Build models. \n",
          coverLetter: "on",
        }),
      ),
    ).toEqual({
      title: "ML Engineer",
      company: "Grist",
      link: "https://example.com/job/1",
      description: "Build models.",
      coverLetter: true,
    });
  });

  it("turns the CRLF line breaks a textarea submits into LF", () => {
    const job = pastedJob(
      form({
        title: "T",
        company: "C",
        link: "",
        description: "Build models.\r\n\r\n- Python\r\n- SQL",
      }),
    );
    expect(job.description).toBe("Build models.\n\n- Python\n- SQL");
  });

  it("reads an unchecked box as false", () => {
    const job = pastedJob(
      form({ title: "T", company: "C", link: "", description: "D" }),
    );
    expect(job.coverLetter).toBe(false);
  });

  it("fails when a text field is missing from the form", () => {
    expect(() =>
      pastedJob(form({ title: "T", company: "C", description: "D" })),
    ).toThrow(/link/);
  });
});

describe("tailorPrefill", () => {
  const DETAIL = { description: "Build pipelines." };

  it("fills the form from the card and the stored description", () => {
    const card = makeCard({
      title: "Data Engineer",
      company: "Plover",
      url: "https://boards.greenhouse.io/plover/jobs/1",
      applicationUrl: "https://boards.greenhouse.io/plover/jobs/1#app",
    });
    expect(tailorPrefill(card, DETAIL)).toEqual({
      title: "Data Engineer",
      company: "Plover",
      link: "https://boards.greenhouse.io/plover/jobs/1",
      description: "Build pipelines.",
      coverLetter: true,
    });
  });

  it("links the application url when the job's own url is not a web page", () => {
    const card = makeCard({
      url: "hn://42",
      applicationUrl: "https://jobs.example.com/apply/42",
    });
    expect(tailorPrefill(card, DETAIL).link).toBe(
      "https://jobs.example.com/apply/42",
    );
  });

  it("leaves the description empty when the job has none stored", () => {
    expect(tailorPrefill(makeCard(), { description: null }).description).toBe(
      "",
    );
  });
});
