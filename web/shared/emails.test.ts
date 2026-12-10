import { describe, expect, it } from "vitest";
import { emailKindLabel, latestEmail } from "./emails";

describe("emailKindLabel", () => {
  it.each([
    ["confirmation", "Confirmation"],
    ["interview", "Interview"],
    ["follow_up", "Follow-up"],
    ["offer", "Offer"],
    ["rejection", "Rejected"],
  ])("names %s as %s", (kind, label) => {
    expect(emailKindLabel(kind)).toBe(label);
  });

  it("shows a class from older tracking runs as stored", () => {
    expect(emailKindLabel("other")).toBe("other");
  });
});

describe("latestEmail", () => {
  it("is the last email of a timeline stored oldest first", () => {
    const emails = [
      {
        at: "2026-11-25T04:30:43+00:00",
        kind: "confirmation",
        subject: "Received",
      },
      {
        at: "2026-12-08T14:34:16+00:00",
        kind: "interview",
        subject: "Schedule your interview",
      },
    ];
    expect(latestEmail(emails)).toEqual(emails[1]);
  });

  it("is null for a job with no emails", () => {
    expect(latestEmail([])).toBeNull();
  });
});
