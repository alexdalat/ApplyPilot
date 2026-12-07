import { describe, expect, it } from "vitest";
import { jobAge, relativeAge } from "./age";
import type { JobCard } from "./types";

const NOW = new Date("2026-12-01T12:00:00Z");

describe("relativeAge", () => {
  it.each([
    ["2026-12-01T11:59:30Z", "just now"],
    ["2026-12-01T11:45:00Z", "15m ago"],
    ["2026-12-01T07:00:00Z", "5h ago"],
    ["2026-11-28T12:00:00Z", "3d ago"],
    ["2026-11-28T12:00:01Z", "2d ago"],
    ["2026-09-01T12:00:00Z", "3mo ago"],
    ["2024-11-30T12:00:00Z", "2y ago"],
  ])("labels %s as %s", (iso, label) => {
    expect(relativeAge(iso, NOW)).toBe(label);
  });

  it("reads a bare date as UTC midnight", () => {
    expect(relativeAge("2026-11-24", NOW)).toBe("7d ago");
  });

  it("reads a future timestamp as just now", () => {
    expect(relativeAge("2026-12-02", NOW)).toBe("just now");
  });

  it("throws on an unparseable timestamp", () => {
    expect(() => relativeAge("3 days ago", NOW)).toThrow("3 days ago");
  });
});

function card(postedAt: string | null, discoveredAt: string | null): JobCard {
  return {
    url: "https://example.com/job/1",
    title: "Software Engineer",
    company: "Grist",
    site: "linkedin",
    location: "",
    salary: "",
    score: 8,
    stage: "scored_high",
    tab: "active",
    alwaysShown: false,
    keywords: "",
    reasoning: "",
    preview: "",
    applicationUrl: "",
    skillStem: null,
    coverLetter: null,
    postedAt,
    discoveredAt,
    announcedOn: "2026-11-29",
  };
}

describe("jobAge", () => {
  it("labels the employer posting date as posted", () => {
    expect(jobAge(card("2026-11-29", "2026-11-30T12:00:00+00:00"), NOW)).toBe(
      "posted 2d ago",
    );
  });

  it("falls back to the discovery time labelled as found", () => {
    expect(jobAge(card(null, "2026-11-30T12:00:00+00:00"), NOW)).toBe(
      "found 1d ago",
    );
  });

  it("is null when neither time is known", () => {
    expect(jobAge(card(null, null), NOW)).toBeNull();
  });
});
