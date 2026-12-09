// The decode check: does the streamed decode put the right samples at the right place? It runs the real decode
// worker for one track, with this page in the mixer's place, and compares what arrives with a reference decode of
// the same track's .ogg file (ffmpeg's libopus, float32 stereo, written by scripts/decodecheck.mjs).
//
// What must hold, for every block the track sounds in: each sample equals the reference within half a step of the
// block's 16-bit scale (the packing's rounding) plus float rounding. That is only possible at offset 0: one frame
// off and noise-like music misses by its own amplitude. Rests (blocks the silence bitmap marks, with both neighbours)
// are sent as silence; the check reports how loud the reference is there (what the app leaves out). Only loaded
// when asked for (window.__orchestra.decodeCheck), not part of the page's start.
import type { Piece } from "../data/types";
import type { ChunkMessage, StreamInit } from "./decoder";
import { BLOCK, fromBase64, geometry, isSilent, unitBlock } from "./stream";

export interface DecodeCheckResult {
  track: string;
  from: number; // first unit block
  blocks: number; // blocks compared
  sounding: number; // of them, sent with samples
  silentByBitmap: number; // sent as silence and silent in the source
  silentByLevel: number; // sounding by the bitmap but below -100 dBFS when decoded
  violations: number; // samples further from the reference than the packing allows
  worstSteps: number; // largest difference beyond float rounding (2e-6), in steps of the block's 16-bit scale: the bound is 0.5
  worstAbs: number;
  snrDb: number; // over the sounding blocks
  lagSnrDb: Record<string, number>; // the same blocks compared one and two frames off: the offset is 0
  discardedPeakDb: number; // loudest reference sample inside blocks sent as silence
  ms: number;
  decoder: Record<string, number>;
}

/** Compare `blocks` blocks of one track, decoded through the real worker from unit block `from` (a fresh epoch
 * there: with pre-roll unless it is the stream's start; a loop continues across its seam), with the reference file
 * (float32 LE, interleaved stereo, the whole unit). Works through a piece of any length: the blocks are compared as
 * they arrive, and the worker is only asked for more once they are. */
export async function decodeCheck(piece: Piece, track: number, refUrl: string, from = 0, blocks = -1): Promise<DecodeCheckResult> {
  const g = geometry(piece.frames, piece.loop);
  const info = piece.stream.tracks[track];
  const bitmap = fromBase64(info.silence);
  const n = blocks < 0 ? g.nb - from : blocks;
  const t0 = performance.now();
  const r: DecodeCheckResult = {
    track: info.id, from, blocks: n, sounding: 0, silentByBitmap: 0, silentByLevel: 0, violations: 0, worstSteps: 0, worstAbs: 0, snrDb: 0,
    lagSnrDb: {}, discardedPeakDb: -Infinity, ms: 0, decoder: {},
  };
  // ---- the worker, with this page in the mixer's place
  const worker = new Worker(new URL("./decode.worker.ts", import.meta.url), { type: "module" });
  const channel = new MessageChannel();
  const port = channel.port1;
  const queue: { scale: number; data: Int16Array | null }[] = [];
  let received = 0;
  let asked = 0;
  let failure: Error | null = null;
  let wake: (() => void) | null = null;
  const pull = () => {
    // "the playhead is at the last block received": the worker decodes 12 s beyond it
    if (queue.length < 400 && received > asked) {
      asked = received;
      port.postMessage({ type: "pos", epoch: 1, seq: received });
    }
  };
  port.onmessage = (e) => {
    const m = e.data as ChunkMessage;
    if (m.type !== "chunk" || m.epoch !== 1) return;
    if (m.seq !== received) failure = new Error(`blocks out of order: ${m.seq} after ${received}`);
    let k = 0;
    const bufs: ArrayBuffer[] = [];
    for (let i = 0; i < m.scales.length; i++) {
      const d = m.scales[i] > 0 ? m.data[k++] : null;
      queue.push({ scale: m.scales[i], data: d ? d.slice() : null });
      if (d) bufs.push(d.buffer as ArrayBuffer);
      received++;
    }
    if (bufs.length) port.postMessage({ type: "recycle", bufs }, bufs);
    pull();
    wake?.();
  };
  worker.onmessage = (e) => {
    if (e.data?.type === "error") {
      failure = new Error(String(e.data.message));
      wake?.();
    }
  };
  worker.onerror = (e) => {
    failure = new Error(e.message);
    wake?.();
  };
  const init: StreamInit = {
    sampleRate: piece.sampleRate, frames: piece.frames, loop: piece.loop, blockFrames: BLOCK, preroll: piece.stream.preroll,
    tracks: [info], epoch: 1, startBlock: from,
  };
  worker.postMessage({ type: "init", init, port: channel.port2 }, [channel.port2]);

  let sig = 0;
  let err = 0;
  const lagErr = [0, 0, 0, 0]; // -2, -1, +1, +2 frames
  let discarded = 0;
  try {
    for (let s = 0; s < n; ) {
      // a run of blocks that lie in a row in the reference (a loop's blocks wrap around), at most 200 (7.7 MB)
      const b = unitBlock(g, from, s);
      let run = 1;
      while (run < 200 && s + run < n && unitBlock(g, from, s + run) === b + run) run++;
      while (queue.length < run && !failure) await new Promise<void>((res) => (wake = res));
      if (failure) throw failure;
      const f0 = b * BLOCK;
      const f1 = Math.min(piece.frames, (b + run) * BLOCK);
      const res = await fetch(refUrl, { headers: { Range: `bytes=${f0 * 8}-${f1 * 8 - 1}` } });
      if (res.status !== 206 && res.status !== 200) throw new Error(`${refUrl}: HTTP ${res.status}`);
      let buf = await res.arrayBuffer();
      if (res.status === 200) buf = buf.slice(f0 * 8, f1 * 8);
      const ref = new Float32Array(buf);
      if (ref.length !== (f1 - f0) * 2) throw new Error(`the reference holds ${ref.length / 2} frames for ${f1 - f0}`);
      for (let k = 0; k < run; k++) {
        const bb = b + k;
        const len = Math.min(piece.frames, (bb + 1) * BLOCK) - bb * BLOCK;
        const { scale: sc, data } = queue[k];
        const q = k * BLOCK * 2;
        if (sc === 0 || !data) {
          if (isSilent(bitmap, bb)) r.silentByBitmap++;
          else r.silentByLevel++;
          for (let i = 0; i < len * 2; i++) discarded = Math.max(discarded, Math.abs(ref[q + i]));
          continue;
        }
        r.sounding++;
        const bound = sc * 0.5 + 2e-6;
        for (let i = 0; i < len * 2; i++) {
          const d = Math.abs(data[i] * sc - ref[q + i]);
          if (d > bound) r.violations++;
          if (sc > 1e-7 && (d - 2e-6) / sc > r.worstSteps) r.worstSteps = (d - 2e-6) / sc;
          if (d > r.worstAbs) r.worstAbs = d;
          sig += ref[q + i] * ref[q + i];
          err += d * d;
        }
        // the same block against the reference shifted by whole frames (inside the block)
        for (let li = 0; li < 4; li++) {
          const lag = [-2, -1, 1, 2][li] * 2;
          let e = 0;
          for (let i = 4; i < len * 2 - 4; i++) {
            const d = data[i] * sc - ref[q + i + lag];
            e += d * d;
          }
          lagErr[li] += e;
        }
      }
      queue.splice(0, run);
      s += run;
      pull();
    }
    r.decoder = await new Promise<Record<string, number>>((resolve) => {
      worker.onmessage = (ev) => ev.data?.type === "stats" && resolve(ev.data.stats);
      worker.postMessage({ type: "stats" });
    });
  } finally {
    worker.terminate();
    port.close();
  }
  const db = (a: number, b: number) => 10 * Math.log10(a / (b + 1e-30) + 1e-30);
  r.snrDb = db(sig, err);
  [-2, -1, 1, 2].forEach((lag, li) => (r.lagSnrDb[String(lag)] = db(sig, lagErr[li])));
  r.discardedPeakDb = discarded > 0 ? 20 * Math.log10(discarded) : -Infinity;
  r.ms = performance.now() - t0;
  return r;
}
