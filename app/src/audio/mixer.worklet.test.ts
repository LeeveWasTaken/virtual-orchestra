// The audio-thread mixer, run in Node with a mocked AudioWorkletGlobalScope: the ring per track (fill, eviction,
// the seek counter), exact mixing, a sample-exact loop seam, gain ramps, declicked play/pause/seek, the stop at the
// end of a piece, and the anchors the visual clock is built on, including the stall and resume anchors.
import { beforeAll, describe, expect, it } from "vitest";
import { positionAt } from "../core/timeline";
import { BLOCK, unitBlock } from "./stream";
import { type Anchor, Bench, type FakeStream, QUANTUM as N, expectedBlock, expectedSample, loadWorklet, makeStream } from "./testkit";

beforeAll(loadWorklet);

interface Rig {
  b: Bench;
  streams: FakeStream[];
  /** Send blocks [seq, seq + count) of `track` as the worker would, for an epoch that started at `startBlock`. */
  feed(track: number, seq: number, count: number, epoch?: number, startBlock?: number): void;
  feedAll(seq: number, count: number, epoch?: number, startBlock?: number): void;
  /** What the mixer must output for unit frame f. */
  want(f: number, ch: 0 | 1, gains?: number[]): number;
  /** Check every frame rendered so far against the anchors: silence where the position stands still, the samples
   * of the mapped position where it advances (attenuated only inside the declick fades). Returns frames checked
   * exactly. */
  verify(from?: number): number;
}

function rig(frames: number, loop: boolean, opts: { tracks?: number; ring?: number; ahead?: number; silent?: (b: number) => boolean } = {}): Rig {
  const nTracks = opts.tracks ?? 2;
  const streams = Array.from({ length: nTracks }, (_, t) => makeStream(t, frames, { silent: t === 0 ? opts.silent : undefined }));
  const b = new Bench(nTracks, frames, loop, opts);
  const cache = new Map<string, { scale: number; data: Int16Array }>();
  const feed = (track: number, seq: number, count: number, epoch = 1, startBlock = 0) => {
    const scales = new Float32Array(count);
    const data: Int16Array[] = [];
    for (let i = 0; i < count; i++) {
      const e = expectedBlock(streams[track], b.g, unitBlock(b.g, startBlock, seq + i));
      scales[i] = e.scale;
      if (e.scale > 0) data.push(e.data);
    }
    b.chunk({ type: "chunk", epoch, track, seq, scales, data });
  };
  const want = (f: number, ch: 0 | 1, gains?: number[]) =>
    streams.reduce((s, st, t) => s + expectedSample(st, b.g, f, ch, cache) * (gains ? gains[t] : 1), 0);
  const verify = (from = 0) => {
    const anchors = [{ frame: 0, pos: 0, playing: false, buffering: false, jump: 0, ended: false }, ...b.anchors];
    let exact = 0;
    for (let i = from; i < b.outL.length; i++) {
      let a: Anchor = anchors[0];
      for (const x of anchors) if (x.frame <= i) a = x;
      const next = anchors.find((x) => x.frame > i);
      const p = positionAt(anchors, i, frames, loop);
      if (!a.playing || (!loop && p >= frames)) {
        if (b.outL[i] !== 0 || b.outR[i] !== 0) throw new Error(`frame ${i}: sound while the position stands at ${p}`);
        continue;
      }
      const wl = want(p, 0);
      const wr = want(p, 1);
      // 192 frames of fade-in after a start; a fade-out in the 3 quanta before the motion stops
      const fading = i - a.frame < 192 || (next !== undefined && !next.playing && !next.ended && next.frame - i <= 3 * N) ||
        (next !== undefined && next.playing && next.jump !== a.jump && next.frame - i <= 3 * N);
      if (fading) {
        if (Math.abs(b.outL[i]) > Math.abs(wl) + 1e-6 || Math.abs(b.outR[i]) > Math.abs(wr) + 1e-6) throw new Error(`frame ${i}: louder than its samples inside a fade`);
      } else {
        if (Math.abs(b.outL[i] - wl) > 1e-6 || Math.abs(b.outR[i] - wr) > 1e-6) throw new Error(`frame ${i}: plays ${b.outL[i]}, position ${p} holds ${wl}`);
        exact++;
      }
    }
    return exact;
  };
  return { b, streams, feed, feedAll: (seq, count, epoch, startBlock) => streams.forEach((_, t) => feed(t, seq, count, epoch, startBlock)), want, verify };
}

const F3 = BLOCK * 2 + 2400; // a short loop: 12000 frames, the last block half as long

describe("orchestra mixer worklet", () => {
  it("is silent until played", () => {
    const r = rig(F3, true);
    r.feedAll(0, 3);
    r.b.render(4);
    expect(r.b.outL.every((v) => v === 0)).toBe(true);
  });

  it("mixes every track and loops across the seam sample-exactly", () => {
    const r = rig(F3, true);
    r.feedAll(0, 3);
    r.b.send({ type: "play" });
    r.b.render(Math.ceil((2.3 * F3) / N)); // more than two passes through the loop
    expect(r.b.anchors[0]).toMatchObject({ frame: 0, pos: 0, playing: true, buffering: false });
    let worst = 0;
    for (let i = 256; i < r.b.outL.length; i++) {
      // after the 4 ms fade-in, output frame i plays loop frame i mod F
      worst = Math.max(worst, Math.abs(r.b.outL[i] - r.want(i % F3, 0)), Math.abs(r.b.outR[i] - r.want(i % F3, 1)));
    }
    expect(worst).toBeLessThan(1e-6);
    expect(positionAt(r.b.anchors, F3 + 17, F3)).toBe(17);
    expect(r.b.stats.misses).toBe(0);
  });

  it("fades in over a few milliseconds (no click at play)", () => {
    const r = rig(F3, true);
    r.feedAll(0, 3);
    r.b.send({ type: "play" });
    r.b.render(2);
    expect(Math.abs(r.b.outL[0])).toBeLessThan(1e-4);
    expect(Math.abs(r.b.outL[199] - r.want(199, 0))).toBeLessThan(1e-6);
  });

  it("ramps track gains (mute, solo, intensity) without steps", () => {
    const r = rig(F3, true);
    r.feedAll(0, 3);
    r.b.send({ type: "play" });
    r.b.render(4);
    r.b.send({ type: "gains", gains: [0, 1] });
    r.b.render(60);
    const start = 4 * N;
    // within ~40 quanta the first track is gone and only the second remains
    for (let i = start + 50 * N; i < start + 60 * N; i++) expect(Math.abs(r.b.outL[i] - r.want(i, 0, [0, 1]))).toBeLessThan(1e-5);
    // the transition makes no jump beyond the signal's own (it is noise of up to 0.7 peak to peak)
    for (let i = start; i < start + 20 * N; i++) expect(Math.abs(r.b.outL[i])).toBeLessThanOrEqual(Math.abs(r.want(i, 0, [1, 0])) + Math.abs(r.want(i, 0, [0, 1])) + 1e-6);
  });

  it("pauses after a fade-out and holds the position", () => {
    const r = rig(F3, true);
    r.feedAll(0, 3);
    r.b.send({ type: "play" });
    r.b.render(10);
    r.b.send({ type: "pause" });
    r.b.render(10);
    const stop = r.b.anchors[r.b.anchors.length - 1];
    expect(stop.playing).toBe(false);
    expect(stop.buffering).toBe(false);
    expect(stop.pos).toBe(stop.frame); // it played from 0, so the loop frame equals the context frame
    expect(r.b.outL.slice(stop.frame).every((v) => v === 0)).toBe(true);
    expect(positionAt(r.b.anchors, stop.frame + 10_000, F3)).toBe(stop.pos);
    // resume continues exactly where it stopped
    r.b.send({ type: "play" });
    r.b.render(6);
    expect(r.b.anchors[r.b.anchors.length - 1]).toMatchObject({ pos: stop.pos, playing: true });
    r.verify();
  });

  it("reports ticks that match the anchor mapping", () => {
    const r = rig(F3, true);
    r.feedAll(0, 3);
    r.b.send({ type: "play" });
    r.b.render(Math.ceil(60000 / N));
    const ticks = r.b.posted.filter((p) => p.type === "tick") as unknown as { frame: number; pos: number }[];
    expect(ticks.length).toBeGreaterThan(1);
    for (const t of ticks) expect(positionAt(r.b.anchors, t.frame, F3)).toBe(t.pos);
  });
});

describe("the ring", () => {
  const LONG = BLOCK * 400 + 777;

  it("fills: nothing plays until every track has its first blocks", () => {
    const r = rig(LONG, false);
    r.b.send({ type: "play" });
    r.b.render(3);
    // wants to play, has nothing: a buffering anchor, silence, the position stands
    expect(r.b.anchors[0]).toMatchObject({ frame: 0, pos: 0, playing: false, buffering: true });
    r.feed(0, 0, 5);
    r.b.render(3);
    expect(r.b.anchors.length).toBe(1); // one track is not enough
    r.feed(1, 0, 3);
    r.b.render(3);
    expect(r.b.anchors.length).toBe(1); // three blocks are not enough (it resumes with four: 0.4 s)
    r.feed(1, 3, 2);
    r.b.render(40);
    const a = r.b.anchors[1];
    expect(a).toMatchObject({ frame: 9 * N, pos: 0, playing: true, buffering: false });
    expect(r.verify()).toBeGreaterThan(30 * N);
    expect(r.b.stats.misses).toBe(0);
  });

  it("stalls when it runs dry and resumes when filled: the anchors map every frame", () => {
    const r = rig(LONG, false);
    r.feedAll(0, 10);
    r.b.send({ type: "play" });
    r.b.render(Math.ceil((10 * BLOCK) / N) + 120); // through the 10 blocks and a second beyond
    const stall = r.b.anchors[1];
    expect(stall).toMatchObject({ playing: false, buffering: true });
    // it stopped inside the last block it had, after a fade-out, on a quantum boundary
    expect(stall.frame % N).toBe(0);
    expect(stall.pos).toBe(stall.frame);
    expect(stall.pos).toBeGreaterThan(10 * BLOCK - 5 * N);
    expect(stall.pos).toBeLessThanOrEqual(10 * BLOCK);
    expect(r.b.stats.underruns).toBe(1);
    expect(r.b.stats.hardCuts).toBe(0);
    // the worker catches up
    r.feedAll(10, 30);
    r.b.render(200);
    const resume = r.b.anchors[2];
    expect(resume).toMatchObject({ pos: stall.pos, playing: true, buffering: false, jump: stall.jump });
    expect(resume.frame - stall.frame).toBe(120 * N - (stall.frame - Math.ceil((10 * BLOCK) / N) * N) );
    // every frame: silence and a standing position during the stall, the right samples before and after
    expect(r.verify()).toBeGreaterThan(10 * BLOCK + 190 * N - 800);
    // the position mapping across the stall
    expect(positionAt(r.b.anchors, stall.frame + 5000, LONG, false)).toBe(stall.pos);
    expect(positionAt(r.b.anchors, resume.frame + 4321, LONG, false)).toBe(stall.pos + 4321);
    expect(r.b.stats.misses).toBe(0);
  });

  it("evicts: holds at most its size per track and returns the buffers it overwrites", () => {
    const r = rig(LONG, false, { ring: 16, ahead: 12 });
    // a worker stand-in: on every position report, fill up to 12 blocks ahead
    const sent = [0, 0];
    const returned = new Set<ArrayBuffer>();
    r.b.onWorker = (m) => {
      if (m.type !== "pos") return;
      for (const buf of (m.bufs as ArrayBuffer[] | undefined) ?? []) returned.add(buf);
      for (let t = 0; t < 2; t++) {
        const to = Math.min(401, (m.seq as number) + 12);
        if (to > sent[t]) r.feed(t, sent[t], to - sent[t]);
        sent[t] = Math.max(sent[t], to);
      }
    };
    r.feedAll(0, 12);
    sent.fill(12);
    r.b.send({ type: "play" });
    r.b.render(Math.ceil((60 * BLOCK) / N));
    expect(r.verify()).toBeGreaterThan(60 * BLOCK - 300);
    const s = r.b.stats;
    expect(s.stored).toBeLessThanOrEqual(2 * 16);
    expect(s.stored).toBeGreaterThan(2 * 12);
    expect(s.underruns).toBe(0);
    expect(s.misses).toBe(0);
    // every block that left the ring came back to the worker: sent = in the ring + returned (+ a few waiting)
    const sentBlocks = sent[0] + sent[1];
    expect(returned.size).toBeGreaterThan(sentBlocks - s.stored - 48);
    expect(returned.size).toBeLessThanOrEqual(sentBlocks - s.stored);
  });

  it("the seek counter: a hard seek starts a new epoch; blocks of the old one are dropped and returned", () => {
    const r = rig(LONG, false);
    r.feedAll(0, 20);
    r.b.send({ type: "play" });
    r.b.render(40);
    r.b.send({ type: "seek", pos: 250 * BLOCK + 1000 });
    r.b.render(8);
    // the mixer asked the worker for a new epoch at the target's block
    const start = r.b.toWorker.filter((m) => m.type === "start");
    expect(start).toEqual([{ type: "start", epoch: 2, block: 250 }]);
    const jump = r.b.anchors[1];
    expect(jump).toMatchObject({ pos: 250 * BLOCK + 1000, playing: false, buffering: true, jump: 1 });
    expect(jump.frame % N).toBe(0);
    // what the ring held is of no use to the new epoch: all 40 blocks have gone back to the worker
    expect(r.b.toWorker.flatMap((m) => (m.bufs as ArrayBuffer[] | undefined) ?? []).length).toBe(40);
    expect(r.b.stats.stored).toBe(0);
    // blocks still on their way from before the seek: not stored, their buffers go back
    const before = r.b.toWorker.length;
    r.feed(0, 20, 30, 1, 0);
    r.b.render(40);
    const back = r.b.toWorker.slice(before).flatMap((m) => (m.bufs as ArrayBuffer[] | undefined) ?? []);
    expect(back.length).toBe(30);
    expect(r.b.stats.stale).toBe(1);
    expect(r.b.anchors.length).toBe(2); // still waiting
    // the new epoch's blocks
    r.feedAll(0, 20, 2, 250);
    r.b.render(60);
    const resume = r.b.anchors[2];
    expect(resume).toMatchObject({ pos: jump.pos, playing: true, jump: 1 });
    expect(r.verify()).toBeGreaterThan(90 * N);
    expect(positionAt(r.b.anchors, jump.frame - 1, LONG, false)).toBe(jump.frame - 1);
    expect(positionAt(r.b.anchors, resume.frame + 5, LONG, false)).toBe(jump.pos + 5);
    expect(r.b.stats).toMatchObject({ hardSeeks: 1, softSeeks: 0, misses: 0, hardCuts: 0 });
  });

  it("a seek inside the ring only moves the playhead: no new epoch, no stall", () => {
    const r = rig(LONG, false);
    r.feedAll(0, 60);
    r.b.send({ type: "play" });
    r.b.render(Math.ceil((30 * BLOCK) / N));
    r.b.send({ type: "seek", pos: 5 * BLOCK + 123 }); // 2.5 s back
    r.b.render(40);
    r.b.send({ type: "seek", pos: 50 * BLOCK }); // forward, inside what is buffered
    r.b.render(40);
    expect(r.b.toWorker.filter((m) => m.type === "start")).toEqual([]);
    const [, back, fwd] = r.b.anchors;
    expect(back).toMatchObject({ pos: 5 * BLOCK + 123, playing: true, buffering: false, jump: 1 });
    expect(fwd).toMatchObject({ pos: 50 * BLOCK, playing: true, jump: 2 });
    expect(r.verify()).toBeGreaterThan(30 * BLOCK + 80 * N - 1500);
    expect(r.b.stats).toMatchObject({ softSeeks: 2, hardSeeks: 0, underruns: 0, misses: 0 });
  });

  it("a seek behind what the ring still holds is a hard one", () => {
    const r = rig(LONG, false, { ring: 16, ahead: 12 });
    const sent = [0, 0];
    let epoch = 1;
    let base = 0;
    r.b.onWorker = (m) => {
      if (m.type === "start") {
        epoch = m.epoch as number;
        base = m.block as number;
        sent.fill(0);
        r.feedAll(0, 12, epoch, base);
        sent.fill(12);
      } else if (m.type === "pos" && m.epoch === epoch) {
        const to = (m.seq as number) + 12;
        for (let t = 0; t < 2; t++) if (to > sent[t]) {
          r.feed(t, sent[t], to - sent[t], epoch, base);
          sent[t] = to;
        }
      }
    };
    r.feedAll(0, 12);
    sent.fill(12);
    r.b.send({ type: "play" });
    r.b.render(Math.ceil((40 * BLOCK) / N));
    r.b.send({ type: "seek", pos: 38 * BLOCK }); // 2 blocks back: in the ring (it keeps 4 behind)
    r.b.render(20);
    expect(r.b.stats).toMatchObject({ softSeeks: 1, hardSeeks: 0 });
    r.b.send({ type: "seek", pos: 20 * BLOCK }); // long gone
    r.b.render(60);
    expect(r.b.stats).toMatchObject({ softSeeks: 1, hardSeeks: 1, misses: 0 });
    expect(r.verify()).toBeGreaterThan(40 * BLOCK);
  });

  it("streams a long loop across its seam, a short last block and a rest included", () => {
    const frames = BLOCK * 30 + 1500;
    const r = rig(frames, true, { ring: 16, ahead: 12, silent: (b) => b >= 3 && b <= 6 });
    const sent = [0, 0];
    r.b.onWorker = (m) => {
      if (m.type !== "pos") return;
      const to = (m.seq as number) + 12;
      for (let t = 0; t < 2; t++) if (to > sent[t]) {
        r.feed(t, sent[t], to - sent[t], 1, 25);
        sent[t] = to;
      }
    };
    // start 5 blocks before the end: sequence 0 = unit block 25
    r.b.send({ type: "seek", pos: 25 * BLOCK + 40 });
    r.b.render(1);
    expect(r.b.toWorker.find((m) => m.type === "start")).toEqual({ type: "start", epoch: 2, block: 25 });
    const feed2 = (seq: number, count: number) => [0, 1].forEach((t) => r.feed(t, seq, count, 2, 25));
    r.b.onWorker = (m) => {
      if (m.type !== "pos" || m.epoch !== 2) return;
      const to = (m.seq as number) + 12;
      if (to > sent[0]) {
        feed2(sent[0], to - sent[0]);
        sent.fill(to);
      }
    };
    feed2(0, 12);
    sent.fill(12);
    r.b.send({ type: "play" });
    r.b.render(Math.ceil((2.5 * frames) / N)); // two and a half passes
    expect(r.verify()).toBeGreaterThan(2.5 * frames - 600);
    expect(r.b.stats).toMatchObject({ underruns: 0, misses: 0, hardCuts: 0 });
    // a seek back across the seam, into the ring: from unit block 1 to the last block of the pass before
    const at = positionAt(r.b.anchors, r.b.frame, frames, true);
    r.b.send({ type: "seek", pos: at - 2 * BLOCK < 0 ? at - 2 * BLOCK + frames : at - 2 * BLOCK });
    r.b.render(30);
    expect(r.b.stats.softSeeks).toBe(1);
    r.verify();
  });

  it("stops at the end of a piece that does not loop, on the exact frame, and plays again from the start", () => {
    const frames = BLOCK * 3 + 1000;
    const r = rig(frames, false);
    r.feedAll(0, 4);
    r.b.send({ type: "play" });
    r.b.render(Math.ceil(frames / N) + 20);
    const end = r.b.anchors[r.b.anchors.length - 1];
    expect(end).toMatchObject({ frame: frames, pos: frames, playing: false, buffering: false, ended: true });
    expect(r.verify()).toBe(frames - 192);
    expect(positionAt(r.b.anchors, frames + 99_999, frames, false)).toBe(frames);
    expect(r.b.stats.underruns).toBe(0);
    // play again: from the start (the ring still holds it)
    const from = r.b.frame;
    r.b.send({ type: "play" });
    r.b.render(30);
    expect(r.b.anchors[r.b.anchors.length - 1]).toMatchObject({ frame: from, pos: 0, playing: true, ended: false });
    r.verify(from);
  });

  it("seeks while paused without sound, and lands paused when paused during a seek", () => {
    const r = rig(LONG, false);
    r.feedAll(0, 40);
    r.b.render(2);
    r.b.send({ type: "seek", pos: 12 * BLOCK + 7 });
    r.b.render(2);
    expect(r.b.anchors[0]).toMatchObject({ pos: 12 * BLOCK + 7, playing: false, buffering: false, jump: 1 });
    r.b.send({ type: "play" });
    r.b.render(20);
    r.b.send({ type: "seek", pos: 30 * BLOCK });
    r.b.send({ type: "pause" });
    r.b.render(20);
    const last = r.b.anchors[r.b.anchors.length - 1];
    expect(last).toMatchObject({ pos: 30 * BLOCK, playing: false, buffering: false, jump: 2 });
    r.verify();
    expect(r.b.outL.slice(last.frame).every((v) => v === 0)).toBe(true);
  });
});

// ------------------------------------------------------------------------------------------ one unit after another
describe("a start scheduled on the audio clock", () => {
  const FA = BLOCK * 3 + 1000; // a unit that ends inside a block and inside a quantum
  const FB = BLOCK * 4;

  it("plays the first frame at exactly the frame asked for, inside a quantum, at full level", () => {
    const r = rig(FB, false);
    r.feedAll(0, 4);
    const at = 5 * N + 37;
    r.b.send({ type: "playAt", frame: at, fade: false, req: 9 });
    r.b.render(12);
    expect(r.b.anchors).toHaveLength(1);
    expect(r.b.anchors[0]).toMatchObject({ frame: at, pos: 0, playing: true, buffering: false, ended: false });
    for (let i = 0; i < at; i++) expect(r.b.outL[i]).toBe(0);
    // no fade: from the very first sample the output is the unit's samples
    for (let i = at; i < r.b.outL.length; i++) {
      expect(Math.abs(r.b.outL[i] - r.want(i - at, 0))).toBeLessThan(1e-6);
      expect(Math.abs(r.b.outR[i] - r.want(i - at, 1))).toBeLessThan(1e-6);
    }
    expect(Math.abs(r.want(0, 0)) + Math.abs(r.want(1, 0))).toBeGreaterThan(1e-3); // (the test signal is not silent there)
  });

  it("fades in when asked to (a start after a silence)", () => {
    const r = rig(FB, false);
    r.feedAll(0, 4);
    const at = 3 * N + 100;
    r.b.send({ type: "playAt", frame: at, fade: true });
    r.b.render(8);
    expect(r.b.anchors[0]).toMatchObject({ frame: at, pos: 0, playing: true });
    expect(Math.abs(r.b.outL[at])).toBeLessThan(Math.abs(r.want(0, 0)) * 1e-3 + 1e-6);
    expect(Math.abs(r.b.outL[at + 250] - r.want(250, 0))).toBeLessThan(1e-6);
    r.verify();
  });

  it("joins two units without a gap and without an overlap", () => {
    const a = rig(FA, false);
    const b = rig(FB, false);
    a.feedAll(0, 4);
    b.feedAll(0, 4);
    a.b.send({ type: "play" });
    a.b.render(2);
    b.b.render(2);
    // what the main thread knows: A's anchor, and from it the frame after A's last one
    const start = a.b.anchors[0];
    const end = start.frame + (FA - start.pos);
    b.b.send({ type: "playAt", frame: end, fade: false });
    const quanta = Math.ceil((end + 3000) / N);
    a.b.render(quanta - 2);
    b.b.render(quanta - 2);
    const ended = a.b.anchors[a.b.anchors.length - 1];
    expect(ended).toMatchObject({ frame: end, pos: FA, playing: false, ended: true });
    expect(b.b.anchors[0]).toMatchObject({ frame: end, pos: 0, playing: true });
    expect(end % N).not.toBe(0); // the join is inside a quantum
    // the sum of both mixers, frame by frame: A's samples to its last one, then B's from its first
    for (let i = 256; i < a.b.outL.length; i++) {
      const sum = a.b.outL[i] + b.b.outL[i];
      const want = i < end ? a.want(i, 0) : b.want(i - end, 0);
      expect(Math.abs(sum - want), `frame ${i}`).toBeLessThan(1e-6);
      if (i < end) expect(b.b.outL[i]).toBe(0);
      else expect(a.b.outL[i]).toBe(0);
    }
  });

  it("is taken back by a pause, and a seek meanwhile starts nothing", () => {
    const r = rig(FB, false);
    r.feedAll(0, 4);
    r.b.send({ type: "playAt", frame: 6 * N, fade: false });
    r.b.render(2);
    r.b.send({ type: "seek", pos: 0, req: 3 });
    r.b.render(2);
    expect(r.b.anchors.every((x) => !x.playing)).toBe(true);
    r.b.send({ type: "pause" });
    r.b.render(12);
    expect(r.b.anchors.every((x) => !x.playing)).toBe(true);
    expect(r.b.outL.every((v) => v === 0)).toBe(true);
  });

  it("starts at once if the frame has passed already", () => {
    const r = rig(FB, false);
    r.feedAll(0, 4);
    r.b.render(4);
    r.b.send({ type: "playAt", frame: N, fade: false });
    r.b.render(4);
    expect(r.b.anchors[0]).toMatchObject({ frame: 4 * N, pos: 0, playing: true });
    r.verify();
  });

  it("waits for its blocks if they are not decoded at that frame, and starts with a fade when they are", () => {
    const r = rig(FB, false);
    r.b.send({ type: "playAt", frame: 2 * N + 5, fade: false });
    r.b.render(6);
    expect(r.b.anchors[0]).toMatchObject({ pos: 0, playing: false, buffering: true });
    r.feedAll(0, 4);
    r.b.render(8);
    const go = r.b.anchors[r.b.anchors.length - 1];
    expect(go).toMatchObject({ frame: 6 * N, pos: 0, playing: true, buffering: false });
    expect(Math.abs(r.b.outL[go.frame])).toBeLessThan(1e-4);
    r.verify();
  });

  it("goes away when disposed", () => {
    const r = rig(FB, true);
    r.feedAll(0, 4);
    r.b.send({ type: "play" });
    r.b.render(4);
    r.b.send({ type: "dispose" });
    const out = [[new Float32Array(N), new Float32Array(N)]];
    expect(r.b.proc.process([], out)).toBe(false); // the browser may now free the processor
    expect(out[0][0].every((v) => v === 0)).toBe(true);
    // and it says nothing more, whatever it is told
    const said = r.b.posted.length;
    r.b.send({ type: "play" });
    r.b.render(4);
    expect(r.b.posted.length).toBe(said);
    expect(r.b.outL.slice(4 * N).every((v) => v === 0)).toBe(true);
  });
});
