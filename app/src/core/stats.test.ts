import { describe, expect, it } from "vitest";
import { Rolling, driftStats, frameStats, percentile } from "./stats";

describe("stats", () => {
  it("keeps the last N values", () => {
    const r = new Rolling(3);
    [1, 2, 3, 4].forEach((v) => r.push(v));
    expect(Array.from(r.values()).sort()).toEqual([2, 3, 4]);
    expect(r.count).toBe(3);
  });

  it("computes percentiles by nearest rank", () => {
    const v = Array.from({ length: 100 }, (_, i) => i + 1);
    expect(percentile(v, 95)).toBe(95);
    expect(percentile(v, 100)).toBe(100);
    expect(percentile([], 50)).toBe(0);
  });

  it("reads frame rates", () => {
    const ms = Array.from({ length: 100 }, (_, i) => (i >= 98 ? 33.4 : 1000 / 60)); // 2 % slow frames
    const s = frameStats(ms);
    expect(s.fps).toBeGreaterThan(57);
    expect(s.low1).toBeCloseTo(1000 / 33.4, 6);
    expect(s.maxMs).toBe(33.4);
  });

  it("reads drift as absolute values", () => {
    const d = driftStats([-2, 1, 0.5, -0.5]);
    expect(d.meanAbsMs).toBe(1);
    expect(d.maxAbsMs).toBe(2);
  });
});
