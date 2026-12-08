import { describe, expect, it } from "vitest";
import { duration } from "./DetailSections";

describe("duration", () => {
  it.each([
    [4_000, "4s"],
    [59_400, "59s"],
    [252_000, "4m 12s"],
    [3_600_000, "60m 0s"],
  ])("reads %i ms as %s", (ms, label) => {
    expect(duration(ms)).toBe(label);
  });
});
