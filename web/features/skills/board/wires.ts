export interface Point {
  x: number;
  y: number;
}

export function clamp(value: number, low: number, high: number): number {
  return Math.min(Math.max(value, low), high);
}

export function nearestByY(points: Point[], y: number): Point {
  if (points.length === 0) throw new Error("no anchor points");
  return points.reduce((best, point) =>
    Math.abs(point.y - y) < Math.abs(best.y - y) ? point : best,
  );
}

// Control points sit this fraction of the gap away from each end, giving a horizontal S-curve.
const BEND = 0.55;

export function connectorPath(
  x1: number,
  y1: number,
  x2: number,
  y2: number,
): string {
  const bend = (x2 - x1) * BEND;
  return `M${x1} ${y1}C${x1 + bend} ${y1} ${x2 - bend} ${y2} ${x2} ${y2}`;
}

export function skillIds(indexes: number[]): string {
  return [...indexes]
    .sort((a, b) => a - b)
    .map((i) => `s${i}`)
    .join(" ");
}
