import { describe, expect, it } from "vitest";
import { BLOCK, packBlock, packTrack, packedBytes, sampleAt } from "./pack";

describe("packTrack", () => {
  const frames = BLOCK * 5 + 123; // a partial last block
  const left = new Float32Array(frames);
  const right = new Float32Array(frames);
  for (let i = 0; i < frames; i++) {
    const b = Math.floor(i / BLOCK);
    const amp = [0.5, 0, 0.001, 0, 0.9, 0.2][b];
    left[i] = amp * Math.sin(i * 0.01);
    right[i] = -amp * Math.cos(i * 0.013);
  }
  const p = packTrack(left, right);

  it("leaves silent blocks out", () => {
    expect(Array.from(p.blocks)).toEqual([0, -1, 1, -1, 2, 3]);
    expect(p.scales.length).toBe(4);
    expect(packedBytes(p)).toBeLessThan(frames * 8 * 0.4); // vs float32 stereo
  });

  it("round-trips every sample within half a step of its block's scale", () => {
    let worst = 0;
    for (let i = 0; i < frames; i++) {
      const b = Math.floor(i / BLOCK);
      const k = p.blocks[b];
      const tol = k < 0 ? 0 : p.scales[k] * 0.501; // half a step (+ float32 rounding of the scale)
      const el = Math.abs(sampleAt(p, i, 0) - left[i]);
      const er = Math.abs(sampleAt(p, i, 1) - right[i]);
      expect(el).toBeLessThanOrEqual(tol);
      expect(er).toBeLessThanOrEqual(tol);
      if (k >= 0) worst = Math.max(worst, el / (p.scales[k] * 32767));
    }
    // relative to each block's peak: 16-bit resolution (~ -96 dB), even in the -60 dBFS block
    expect(20 * Math.log10(worst)).toBeLessThan(-95);
  });

  it("keeps the loop length", () => {
    expect(p.frames).toBe(frames);
    expect(p.blocks.length).toBe(6);
  });

  it("packs one block at a time for the streaming ring, exactly as the whole track", () => {
    const out = new Int16Array(BLOCK * 2);
    for (let b = 0; b < 6; b++) {
      const a = b * BLOCK;
      const n = Math.min(frames, a + BLOCK) - a;
      const scale = packBlock(left.subarray(a, a + n), right.subarray(a, a + n), n, out);
      const k = p.blocks[b];
      if (k < 0) expect(scale).toBe(0); // silent: nothing stored
      else {
        expect(scale).toBe(p.scales[k]);
        for (let i = 0; i < n * 2; i++) expect(out[i]).toBe(p.data[k * BLOCK * 2 + i]);
      }
    }
  });
});
