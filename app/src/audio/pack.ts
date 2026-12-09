// Compact storage for one decoded track: 16-bit samples with one scale per block (block floating point), and
// silent blocks left out. 26 tracks x 110 s of stereo float32 would be 1.1 GB; this keeps about a third of it
// with ~90 dB of resolution in every block, loud or quiet. Pure functions: unit-tested in pack.test.ts.

export const BLOCK = 4800; // frames per block: 0.1 s at 48 kHz
export const SILENT_PEAK = 10 ** (-100 / 20); // a block whose peak is below -100 dBFS is stored as silence

export interface PackedTrack {
  frames: number; // loop length in frames
  blocks: Int32Array; // block -> index of its stored block, or -1 (silent)
  scales: Float32Array; // stored block -> sample scale (peak / 32767)
  data: Int16Array; // stored blocks, interleaved stereo (L R L R ...), BLOCK frames each
}

export function packTrack(left: Float32Array, right: Float32Array, block = BLOCK, silentPeak = SILENT_PEAK): PackedTrack {
  const frames = left.length;
  const nb = Math.ceil(frames / block);
  const blocks = new Int32Array(nb).fill(-1);
  const peaks = new Float32Array(nb);
  let stored = 0;
  for (let b = 0; b < nb; b++) {
    const a = b * block;
    const e = Math.min(frames, a + block);
    let p = 0;
    for (let i = a; i < e; i++) {
      const l = Math.abs(left[i]);
      const r = Math.abs(right[i]);
      if (l > p) p = l;
      if (r > p) p = r;
    }
    peaks[b] = p;
    if (p >= silentPeak) blocks[b] = stored++;
  }
  const scales = new Float32Array(stored);
  const data = new Int16Array(stored * block * 2);
  for (let b = 0; b < nb; b++) {
    const k = blocks[b];
    if (k < 0) continue;
    const s = peaks[b] / 32767;
    scales[k] = s;
    const inv = 1 / s;
    const a = b * block;
    const e = Math.min(frames, a + block);
    let o = k * block * 2;
    for (let i = a; i < e; i++) {
      data[o++] = Math.round(left[i] * inv);
      data[o++] = Math.round(right[i] * inv);
    }
  }
  return { frames, blocks, scales, data };
}

/** Pack one block for the streaming ring: `frames` frames of left/right into `out` (interleaved 16-bit, at least
 * 2 * frames long). Returns the block's scale (peak / 32767), or 0 when its peak is below `silentPeak`: then
 * nothing is written and the block is stored as silence. The same arithmetic as packTrack, one block at a time. */
export function packBlock(left: Float32Array, right: Float32Array, frames: number, out: Int16Array, silentPeak = SILENT_PEAK): number {
  let p = 0;
  for (let i = 0; i < frames; i++) {
    const l = Math.abs(left[i]);
    const r = Math.abs(right[i]);
    if (l > p) p = l;
    if (r > p) p = r;
  }
  if (!(p >= silentPeak)) return 0;
  const s = p / 32767;
  const inv = 1 / s;
  let o = 0;
  for (let i = 0; i < frames; i++) {
    out[o++] = Math.round(left[i] * inv);
    out[o++] = Math.round(right[i] * inv);
  }
  return Math.fround(s);
}

/** One sample back out (for tests and for the sync probe): channel 0 = left, 1 = right. */
export function sampleAt(t: PackedTrack, frame: number, ch: 0 | 1, block = BLOCK): number {
  const b = (frame / block) | 0;
  const k = t.blocks[b];
  if (k < 0) return 0;
  return t.data[(k * block + (frame - b * block)) * 2 + ch] * t.scales[k];
}

export function packedBytes(t: PackedTrack): number {
  return t.blocks.byteLength + t.scales.byteLength + t.data.byteLength;
}
