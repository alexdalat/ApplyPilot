import { describe, expect, it } from "vitest";
import { clamp, connectorPath, nearestByY, skillIds } from "./wires";

describe("nearestByY", () => {
  const points = [
    { x: 10, y: 100 },
    { x: 20, y: 300 },
    { x: 30, y: 180 },
  ];

  it("picks the anchor closest in height", () => {
    expect(nearestByY(points, 200)).toEqual({ x: 30, y: 180 });
  });

  it("keeps the first anchor on a tie", () => {
    expect(nearestByY(points, 240)).toEqual({ x: 20, y: 300 });
    expect(nearestByY([points[0], { x: 99, y: 100 }], 100)).toEqual(points[0]);
  });

  it("refuses an empty list", () => {
    expect(() => nearestByY([], 0)).toThrow();
  });
});

describe("clamp", () => {
  it("holds values inside the range", () => {
    expect([clamp(-5, 0, 10), clamp(5, 0, 10), clamp(50, 0, 10)]).toEqual([
      0, 5, 10,
    ]);
  });
});

describe("connectorPath", () => {
  it("draws a cubic curve with horizontal tangents at both ends", () => {
    const numbers = connectorPath(0, 10, 100, 50)
      .match(/-?[\d.]+/g)
      ?.map(Number);
    const expected = [0, 10, 55, 10, 45, 50, 100, 50];
    expect(numbers).toHaveLength(expected.length);
    expected.forEach((value, i) => {
      expect(numbers?.[i]).toBeCloseTo(value);
    });
  });
});

describe("skillIds", () => {
  it("lists skill ids in index order", () => {
    expect(skillIds([12, 3, 7])).toBe("s3 s7 s12");
  });
});
