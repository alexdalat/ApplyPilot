import { describe, expect, it } from "vitest";
import { cardFacts, jobLabel, sourceTag } from "./jobName";

describe("sourceTag", () => {
  it("keeps a job board that differs from the employer", () => {
    expect(sourceTag({ company: "Eccalon", site: "linkedin" })).toBe(
      "linkedin",
    );
  });

  it("drops a source that repeats the employer", () => {
    expect(sourceTag({ company: "Eccalon", site: "Eccalon" })).toBeNull();
  });

  it("drops a source that repeats the employer in other casing and spacing", () => {
    expect(
      sourceTag({ company: "Stripe  Inc", site: " stripe inc" }),
    ).toBeNull();
  });

  it("keeps the source when the employer is unknown", () => {
    expect(sourceTag({ company: "", site: "Indeed" })).toBe("Indeed");
  });

  it("is null when there is no source", () => {
    expect(sourceTag({ company: "Eccalon", site: "" })).toBeNull();
  });
});

describe("jobLabel", () => {
  it("puts the employer before the title", () => {
    expect(jobLabel({ company: "Eccalon", title: "Software Engineer" })).toBe(
      "Eccalon · Software Engineer",
    );
  });

  it("is the title alone when the employer is unknown", () => {
    expect(jobLabel({ company: "", title: "Software Engineer" })).toBe(
      "Software Engineer",
    );
  });
});

describe("cardFacts", () => {
  it("leaves the employer out, since it heads the card", () => {
    expect(
      cardFacts({
        company: "Eccalon",
        site: "linkedin",
        location: "Seattle, WA",
        salary: "$120k",
      }),
    ).toBe("Seattle, WA · $120k · linkedin");
  });

  it("drops a source that repeats the employer and empty facts", () => {
    expect(
      cardFacts({
        company: "Eccalon",
        site: "eccalon",
        location: "",
        salary: "",
      }),
    ).toBe("");
  });
});
