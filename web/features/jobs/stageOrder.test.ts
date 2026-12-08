import { describe, expect, it } from "vitest";
import { orderStages } from "./stageOrder";

describe("orderStages", () => {
  it("puts known stages in working order and the rest after, most jobs first", () => {
    expect(
      orderStages({
        scored_high: 3,
        apply_retry: 2,
        needs_human: 1,
        enriched: 9,
        discovered: 5,
      }),
    ).toEqual([
      "needs_human",
      "enriched",
      "scored_high",
      "discovered",
      "apply_retry",
    ]);
  });
});
