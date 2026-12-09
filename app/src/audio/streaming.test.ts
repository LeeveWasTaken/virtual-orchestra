// The decoder and the mixer together, as in the app: packets -> fake codec -> blocks -> ring -> output. Every frame
// the mixer plays must hold the samples of the position its anchors report, through loop seams, rests, seeks of
// both kinds and stalls, with a ring far smaller than the piece.
import { beforeAll, describe, expect, it } from "vitest";
import { positionAt } from "../core/timeline";
import type { SinkMessage } from "./decoder";
import { BLOCK } from "./stream";
import { type Anchor, Bench, QUANTUM as N, World, expectedSample, loadWorklet, makeStream } from "./testkit";

beforeAll(loadWorklet);

function setup(frames: number, loop: boolean, opts: { tracks?: number; silent?: (b: number) => boolean; seed?: number } = {}) {
  const nTracks = opts.tracks ?? 3;
  const streams = Array.from({ length: nTracks }, (_, t) => makeStream(t, frames, { silent: t === 1 ? opts.silent : undefined, preSkip: t === 2 ? 0 : 312 }));
  const bench = new Bench(nTracks, frames, loop, { ring: 16, ahead: 12 });
  const world = new World(streams, { frames, loop, ring: 16, ahead: 12 }, opts.seed ?? 3);
  world.onChunk = (m) => bench.chunk(m);
  bench.onWorker = (m) => world.send(m as unknown as SinkMessage);
  const cache = new Map<string, { scale: number; data: Int16Array }>();
  /** Render, letting the decoder work between quanta (`slow` > 1: only every slow-th quantum, a starved worker). */
  const run = async (quanta: number, slow = 1) => {
    for (let q = 0; q < quanta; q++) {
      bench.render(1);
      if (q % slow === 0) await world.drain(slow > 1 ? 3 : Infinity);
    }
  };
  const verify = () => {
    const anchors = [{ frame: 0, pos: 0, playing: false, buffering: false, jump: 0, ended: false }, ...bench.anchors];
    let exact = 0;
    for (let i = 0; i < bench.outL.length; i++) {
      let a: Anchor = anchors[0];
      for (const x of anchors) if (x.frame <= i) a = x;
      const next = anchors.find((x) => x.frame > i);
      const p = positionAt(anchors, i, frames, loop);
      if (!a.playing || (!loop && p >= frames)) {
        if (bench.outL[i] !== 0 || bench.outR[i] !== 0) throw new Error(`frame ${i}: sound while the position stands at ${p}`);
        continue;
      }
      const wl = streams.reduce((s, st) => s + expectedSample(st, bench.g, p, 0, cache), 0);
      const wr = streams.reduce((s, st) => s + expectedSample(st, bench.g, p, 1, cache), 0);
      const fading = i - a.frame < 192 || (next !== undefined && !next.ended && (!next.playing || next.jump !== a.jump) && next.frame - i <= 3 * N);
      if (fading) {
        if (Math.abs(bench.outL[i]) > Math.abs(wl) + 1e-6 || Math.abs(bench.outR[i]) > Math.abs(wr) + 1e-6) throw new Error(`frame ${i}: louder than its samples inside a fade`);
      } else {
        if (Math.abs(bench.outL[i] - wl) > 1e-6 || Math.abs(bench.outR[i] - wr) > 1e-6) throw new Error(`frame ${i}: plays ${bench.outL[i]}, position ${p} holds ${wl}`);
        exact++;
      }
    }
    return exact;
  };
  return { streams, bench, world, run, verify };
}

describe("decoder and mixer together", () => {
  it("plays a streamed loop for two and a half passes without a stall, sample-exact at the seam", async () => {
    const frames = BLOCK * 40 + 999;
    const s = setup(frames, true, { silent: (b) => (b >= 5 && b <= 27) || b === 33 });
    await s.world.decoder.load();
    await s.world.drain();
    s.bench.send({ type: "play" });
    await s.run(Math.ceil((2.5 * frames) / N));
    expect(s.verify()).toBeGreaterThan(2.5 * frames - 400);
    expect(s.bench.stats).toMatchObject({ underruns: 0, misses: 0, hardCuts: 0, gaps: 0, stale: 0 });
    expect(s.bench.stats.stored).toBeLessThanOrEqual(3 * 16);
    expect(s.world.errors).toEqual([]);
    // the 23-block rest of track 1 was not decoded in any pass
    expect(s.world.decoder.stats.blocksSkipped).toBeGreaterThanOrEqual(2 * 23);
    // the pool stays the size of the ring plus what is on its way: the mixer's returns feed the decoder
    expect(s.world.decoder.stats.poolBuffers).toBeLessThanOrEqual(3 * (16 + 12));
  });

  it("survives a storm of seeks, hard and soft, played and paused", async () => {
    const frames = BLOCK * 300 + 123;
    const s = setup(frames, true, { seed: 11 });
    await s.world.decoder.load();
    await s.world.drain();
    s.bench.send({ type: "play" });
    let x = 12345;
    const rand = () => (x = (Math.imul(x, 1103515245) + 12345) >>> 0) / 4294967296;
    for (let k = 0; k < 60; k++) {
      await s.run(5 + Math.floor(rand() * 120));
      const at = positionAt(s.bench.anchors, s.bench.frame, frames, true);
      const kind = rand();
      if (kind < 0.35) s.bench.send({ type: "seek", pos: Math.floor(rand() * frames) }); // anywhere
      else if (kind < 0.6) s.bench.send({ type: "seek", pos: (at - Math.floor(rand() * 3 * BLOCK) + frames) % frames }); // a little back
      else if (kind < 0.75) s.bench.send({ type: "seek", pos: (at + Math.floor(rand() * 8 * BLOCK)) % frames }); // a little on
      else if (kind < 0.85) {
        s.bench.send({ type: "pause" });
        await s.run(10);
        s.bench.send({ type: "seek", pos: Math.floor(rand() * frames) });
        await s.run(5);
        s.bench.send({ type: "play" });
      } else {
        // two seeks at once: only the last one counts
        s.bench.send({ type: "seek", pos: Math.floor(rand() * frames) });
        s.bench.send({ type: "seek", pos: Math.floor(rand() * frames) });
      }
    }
    await s.run(200);
    expect(s.verify()).toBeGreaterThan(2000 * N);
    const st = s.bench.stats;
    expect(st.misses).toBe(0);
    expect(st.gaps).toBe(0);
    expect(st.hardCuts).toBe(0);
    expect(st.underruns).toBe(0); // the decoder keeps up: every stall here is a seek's
    expect(st.hardSeeks).toBeGreaterThan(15);
    expect(st.softSeeks).toBeGreaterThan(10);
    expect(s.world.errors).toEqual([]);
    expect(s.world.decoder.stats.timestampMismatches).toBe(0);
  });

  it("stalls and resumes cleanly when the decoder is too slow, and still maps every frame", async () => {
    const frames = BLOCK * 60;
    const s = setup(frames, false, { seed: 5 });
    await s.world.decoder.load();
    await s.world.drain();
    s.bench.send({ type: "play" });
    await s.run(4000, 40); // the decoder gets three outputs every 40th quantum: a fifth of real time
    await s.run(1500);
    expect(s.verify()).toBeGreaterThan(1000 * N);
    const st = s.bench.stats;
    expect(st.underruns).toBeGreaterThan(1);
    expect(st.hardCuts).toBe(0); // every stall was faded out
    expect(st.misses).toBe(0);
    const stalls = s.bench.anchors.filter((a) => a.buffering);
    expect(stalls.length).toBe(st.underruns);
  });

  it("plays a piece that does not loop to its last frame and stops", async () => {
    const frames = BLOCK * 25 + 4000;
    const s = setup(frames, false);
    await s.world.decoder.load();
    await s.world.drain();
    s.bench.send({ type: "seek", pos: 20 * BLOCK + 17 });
    s.bench.send({ type: "play" });
    await s.run(Math.ceil((5 * BLOCK + 4000) / N) + 50);
    const end = s.bench.anchors[s.bench.anchors.length - 1];
    expect(end).toMatchObject({ pos: frames, playing: false, ended: true });
    s.verify();
    expect(s.bench.stats).toMatchObject({ underruns: 0, misses: 0 });
  });
});
