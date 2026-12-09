// Rolling statistics for the performance HUD: frame times (FPS) and audio/visual drift. Pure (unit-tested).

export class Rolling {
  private buf: Float64Array;
  private n = 0;
  private i = 0;
  constructor(readonly size: number) {
    this.buf = new Float64Array(size);
  }
  push(v: number): void {
    this.buf[this.i] = v;
    this.i = (this.i + 1) % this.size;
    if (this.n < this.size) this.n++;
  }
  get count(): number {
    return this.n;
  }
  values(): Float64Array {
    return this.n < this.size ? this.buf.slice(0, this.n) : this.buf.slice();
  }
  clear(): void {
    this.n = 0;
    this.i = 0;
  }
}

export function mean(v: ArrayLike<number>): number {
  let s = 0;
  for (let i = 0; i < v.length; i++) s += v[i];
  return v.length ? s / v.length : 0;
}

/** p-th percentile (0..100), nearest rank on a sorted copy. */
export function percentile(v: ArrayLike<number>, p: number): number {
  if (!v.length) return 0;
  const s = Array.from(v).sort((a, b) => a - b);
  const k = Math.min(s.length - 1, Math.max(0, Math.ceil((p / 100) * s.length) - 1));
  return s[k];
}

export interface FrameStats {
  fps: number; // mean frames per second
  low1: number; // "1 % low": the frame rate of the slowest 1 % of frames
  p95ms: number; // 95th percentile frame time
  maxMs: number;
  frames: number;
}

export function frameStats(frameMs: ArrayLike<number>): FrameStats {
  const m = mean(frameMs);
  const p99 = percentile(frameMs, 99);
  let mx = 0;
  for (let i = 0; i < frameMs.length; i++) mx = Math.max(mx, frameMs[i]);
  return { fps: m > 0 ? 1000 / m : 0, low1: p99 > 0 ? 1000 / p99 : 0, p95ms: percentile(frameMs, 95), maxMs: mx, frames: frameMs.length };
}

export interface DriftStats {
  meanAbsMs: number;
  p95AbsMs: number;
  maxAbsMs: number;
  samples: number;
}

export function driftStats(driftMs: ArrayLike<number>): DriftStats {
  const a = Array.from(driftMs, Math.abs);
  return { meanAbsMs: mean(a), p95AbsMs: percentile(a, 95), maxAbsMs: a.length ? Math.max(...a) : 0, samples: a.length };
}
