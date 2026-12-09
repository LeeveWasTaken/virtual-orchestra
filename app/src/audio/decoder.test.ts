// The streaming decoder with a fake codec and fake files: every block arrives once, in order, holding exactly the
// samples of its position (offset 0), from the stream's start, after a seek, across a loop's seam and around rests.
import { describe, expect, it } from "vitest";
import type { ChunkMessage } from "./decoder";
import { BLOCK, type Geometry, PACKET, PacketIndex, READ, geometry, isSilent, parseIndex, unitBlock } from "./stream";
import { type FakeStream, World, expectedBlock, makeStream } from "./testkit";

/** One chunk: every block equal to what its position must hold. Returns the number of blocks. */
function checkChunk(c: ChunkMessage, streams: FakeStream[], g: Geometry, startBlock: number): number {
  let k = 0;
  for (let i = 0; i < c.scales.length; i++) {
    const b = unitBlock(g, startBlock, c.seq + i);
    expect(b).toBeGreaterThanOrEqual(0);
    const want = expectedBlock(streams[c.track], g, b);
    let same = c.scales[i] === want.scale;
    if (want.scale > 0 && same) {
      const have = c.data[k++];
      const len = Math.min(g.frames, (b + 1) * BLOCK) - b * BLOCK;
      for (let j = 0; j < len * 2; j++) if (have[j] !== want.data[j]) same = false;
    }
    if (!same) throw new Error(`track ${c.track}: unit block ${b} (sequence ${c.seq + i}) does not hold its samples`);
  }
  expect(k).toBe(c.data.length);
  return c.scales.length;
}

/** Check every chunk of an epoch: blocks in a row from sequence 0, each equal to what its position must hold. */
function check(world: World, streams: FakeStream[], epoch: number, startBlock: number, loop: boolean, opts: { ring?: number } = {}) {
  const g = geometry(streams[0].frames, loop, BLOCK, opts.ring);
  const got = streams.map(() => 0);
  let blocks = 0;
  for (const c of world.chunks as ChunkMessage[]) {
    if (c.epoch !== epoch) continue;
    expect(c.seq).toBe(got[c.track]);
    blocks += checkChunk(c, streams, g, startBlock);
    got[c.track] += c.scales.length;
  }
  return { got, blocks };
}

/** Let the playhead run `blocks` blocks into the epoch: the worker ramps up to its full 12 s ahead. */
async function playOn(w: World, epoch: number, blocks: number) {
  for (let seq = 1; seq <= blocks; seq++) w.send({ type: "pos", epoch, seq });
  await w.drain();
}

describe("streaming decoder", () => {
  it("decodes a unit from its start: every block once, in order, at offset 0, trimmed at the end", async () => {
    const frames = BLOCK * 7 + 1600;
    const streams = [makeStream(0, frames), makeStream(1, frames, { preSkip: 0 }), makeStream(2, frames, { preSkip: 3840 })];
    const w = new World(streams, { frames, loop: false });
    await w.decoder.load();
    await w.drain();
    const { got } = check(w, streams, 1, 0, false);
    expect(got).toEqual([8, 8, 8]);
    expect(w.errors).toEqual([]);
    expect(w.decoder.stats.runs).toBe(3);
    expect(w.decoder.stats.errors).toBe(0);
    expect(w.decoder.stats.timestampMismatches).toBe(0);
    expect(w.closed).toBe(w.outputs); // every output is closed
    // one packet index per track was fetched, and progress reported
    expect(w.notes.filter((n) => n.type === "progress").length).toBe(3);
    expect(w.notes.some((n) => n.type === "buffered" && n.epoch === 1)).toBe(true);
  });

  it("hands the codec up to five packets as one, and splits where the stream's TOC byte changes", async () => {
    const frames = BLOCK * 100;
    const streams = [makeStream(0, frames), makeStream(1, frames)];
    const w = new World(streams, { frames, loop: false });
    await w.decoder.load();
    await w.drain();
    await playOn(w, 1, 100);
    expect(check(w, streams, 1, 0, false).got).toEqual([100, 100]);
    const s = w.decoder.stats;
    expect(s.packets).toBe(2 * 501);
    expect(s.decodes).toBe(w.decodes);
    // 5 packets to a call where the stream allows it; the fake stream changes its TOC byte for 3 packets in 37
    expect(s.packets / s.decodes).toBeGreaterThan(3.5);
    expect(s.packets / s.decodes).toBeLessThan(5);
    expect(w.outputs).toBe(s.decodes); // one output per call, each closed
    expect(w.closed).toBe(w.outputs);
    expect(w.errors).toEqual([]); // the fake codec parses every merged packet: frames in order, none corrupt
  });

  it("starts in the middle with 50 packets of pre-roll (the fake codec is wrong without it)", async () => {
    const frames = BLOCK * 60;
    const streams = [makeStream(0, frames), makeStream(1, frames)];
    const w = new World(streams, { frames, loop: false, epoch: 1, startBlock: 30 });
    await w.decoder.load();
    await w.drain();
    expect(check(w, streams, 1, 30, false).got).toEqual([20, 20]); // 2 s at once
    await playOn(w, 1, 10);
    expect(check(w, streams, 1, 30, false).got).toEqual([30, 30]); // and to the end as it plays
    // block 3 lies less than 50 packets into the stream: the run starts at packet 0
    w.chunks.length = 0;
    w.send({ type: "start", epoch: 2, block: 3 });
    await w.drain();
    await playOn(w, 2, 57);
    expect(check(w, streams, 2, 3, false).got).toEqual([57, 57]);
    expect(w.errors).toEqual([]);
    // the pre-roll was fed: 50 packets before block 30's first packet
    expect(w.decoder.stats.packets).toBe(2 * (50 + 30 * 5 + 1) + 2 * (60 * 5 + 1));
  });

  it("too little pre-roll would be noticed", async () => {
    const frames = BLOCK * 60;
    const streams = [makeStream(0, frames)];
    const w = new World(streams, { frames, loop: false, startBlock: 30, preroll: 4 });
    (w as { preroll: number }).preroll = 50; // the codec needs 50, the decoder feeds 4
    await w.decoder.load();
    await w.drain();
    await playOn(w, 1, 10);
    expect(() => check(w, streams, 1, 30, false)).toThrow(/does not hold its samples/);
    expect(w.errors).toEqual([]);
  });

  it("a loop's next pass is a fresh run from packet 0, the last block short", async () => {
    const frames = BLOCK * 200 + 1234;
    const streams = [makeStream(0, frames), makeStream(1, frames)];
    const w = new World(streams, { frames, loop: true, startBlock: 190 });
    await w.decoder.load();
    await w.drain();
    await playOn(w, 1, 0);
    expect(check(w, streams, 1, 190, true).got).toEqual([20, 20]);
    w.send({ type: "pos", epoch: 1, seq: 25 }); // 2.5 s played: the worker is at its full 12 s ahead of the start
    await w.drain();
    // unit blocks 190..200 (the last 1234 frames long), then 0..108
    const { got } = check(w, streams, 1, 190, true);
    expect(got).toEqual([120, 120]);
    expect(w.decoder.stats.runs).toBe(4); // per track: one into the end, one from the start
    expect(w.errors).toEqual([]);
  });

  it("decodes a short loop once, whole", async () => {
    const frames = BLOCK * 2 + 2400;
    const streams = [makeStream(0, frames)];
    const w = new World(streams, { frames, loop: true });
    await w.decoder.load();
    await w.drain();
    expect(check(w, streams, 1, 0, true).got).toEqual([3]);
    w.send({ type: "pos", epoch: 1, seq: 2 });
    await w.drain();
    expect(check(w, streams, 1, 0, true).got).toEqual([3]);
  });

  it("does not decode or fetch long rests, decodes through short ones, and is right after both", async () => {
    const frames = BLOCK * 180;
    const rest = (b: number) => (b >= 10 && b <= 150) || (b >= 160 && b <= 162);
    const streams = [makeStream(0, frames, { silent: rest }), makeStream(1, frames)];
    const w = new World(streams, { frames, loop: false, ahead: 180, ring: 400 });
    await w.decoder.load();
    await w.drain();
    await playOn(w, 1, 40);
    expect(check(w, streams, 1, 0, false, { ring: 400 }).got).toEqual([180, 180]);
    const s = w.decoder.stats;
    // the silent blocks next to sound are decoded and sent (the codec's pre-echo and tails): 10 and 150, 160 and 162
    expect(s.blocksSkipped).toBe(139); // the long rest: blocks 11..149
    expect(s.blocksMuted).toBe(1); // the short one, block 161: decoded for the codec's state, sent as silence
    expect(s.runs).toBe(3); // track 0 restarts after the long rest; track 1 runs through
    // track 0's packets inside the rest were never fetched: only the start, and from the pre-roll of block 150 on
    const idx = new PacketIndex(parseIndex(streams[0].index));
    const first = (f: { start: number }) => {
      let p = 0;
      while (idx.offsetOf(p) < f.start) p++;
      expect(idx.offsetOf(p)).toBe(f.start); // every range starts on a packet
      return p;
    };
    const fetched0 = w.fetched.filter((f) => f.url === "t0.packets").map(first);
    expect(fetched0[0]).toBe(0);
    expect(fetched0[1]).toBe(150 * 5 - 50); // 50 packets of pre-roll before the block after the rest
    expect(fetched0.every((p) => p === 0 || p >= 150 * 5 - 50)).toBe(true);
    // track 1 reads its whole file, 128 packets at a time, each byte once
    const fetched1 = w.fetched.filter((f) => f.url === "t1.packets");
    expect(fetched1.length).toBe(Math.ceil(streams[1].init.packetCount / READ));
    expect(fetched1.reduce((s, f) => s + f.end - f.start, 0)).toBe(streams[1].packets.byteLength);
    expect(w.errors).toEqual([]);
    for (let b = 0; b < 180; b++) expect(isSilent(streams[0].silence, b)).toBe(rest(b));
    for (const b of [10, 150, 160, 162]) expect(isSilent(streams[0].rests, b)).toBe(false);
  });

  it("decodes 2 s at once after a start, then four blocks for each block played, up to 12 s ahead", async () => {
    const frames = BLOCK * 400;
    const streams = [makeStream(0, frames)];
    const w = new World(streams, { frames, loop: true });
    await w.decoder.load();
    await w.drain();
    const got = () => check(w, streams, 1, 0, true).got[0];
    expect(got()).toBe(20);
    const seen: number[] = [];
    for (const seq of [2, 5, 10, 20, 25, 33, 34, 60]) {
      w.send({ type: "pos", epoch: 1, seq });
      await w.drain();
      seen.push(got());
    }
    // 20 + 4 per block played, in steps of at least five, never more than 120 ahead of the playhead
    expect(seen).toEqual([28, 40, 60, 100, 120, 152, 152, 180]);
    // a seek that is overtaken at once has cost 2 s of decoding, not 12
    w.send({ type: "start", epoch: 2, block: 300 });
    await w.drain();
    expect(check(w, streams, 2, 300, true).got[0]).toBe(20);
  });

  it("tops the ring up in steps as the mixer reports its position", async () => {
    const frames = BLOCK * 300;
    const streams = [makeStream(0, frames), makeStream(1, frames)];
    const w = new World(streams, { frames, loop: false, ahead: 20, ring: 32 });
    await w.decoder.load();
    await w.drain();
    expect(check(w, streams, 1, 0, false, { ring: 32 }).got).toEqual([20, 20]);
    for (let seq = 1; seq <= 4; seq++) w.send({ type: "pos", epoch: 1, seq });
    await w.drain();
    expect(check(w, streams, 1, 0, false, { ring: 32 }).got).toEqual([20, 20]); // not yet: less than a step
    w.send({ type: "pos", epoch: 1, seq: 5 });
    await w.drain();
    expect(check(w, streams, 1, 0, false, { ring: 32 }).got).toEqual([25, 25]);
    const sizes = w.chunks.filter((c) => c.track === 0).map((c) => c.scales.length);
    expect(sizes).toEqual([5, 5, 5, 5, 5]);
    // a report from another epoch changes nothing
    w.send({ type: "pos", epoch: 7, seq: 200 });
    await w.drain();
    expect(check(w, streams, 1, 0, false, { ring: 32 }).got).toEqual([25, 25]);
    // the end of the unit is the limit
    w.send({ type: "pos", epoch: 1, seq: 299 });
    await w.drain();
    expect(check(w, streams, 1, 0, false, { ring: 32 }).got).toEqual([300, 300]);
    expect(w.decoder.stats.runs).toBe(2); // one continuous run per track, never flushed or restarted
  });

  it("a hard seek abandons the old epoch; outputs that arrive late are ignored", async () => {
    const frames = BLOCK * 400;
    const streams = [makeStream(0, frames), makeStream(1, frames), makeStream(2, frames)];
    const w = new World(streams, { frames, loop: true }, 7);
    w.lateOutputs = true;
    await w.decoder.load();
    await w.drain(40); // in the middle of the first blocks
    w.send({ type: "start", epoch: 2, block: 250 });
    await w.drain(25);
    w.send({ type: "start", epoch: 3, block: 77 });
    await w.drain();
    expect(check(w, streams, 3, 77, true).got).toEqual([20, 20, 20]);
    w.send({ type: "pos", epoch: 3, seq: 25 });
    await w.drain();
    expect(check(w, streams, 3, 77, true).got).toEqual([120, 120, 120]);
    // what was sent of the earlier epochs is right too, as far as it got
    check(w, streams, 1, 0, true);
    check(w, streams, 2, 250, true);
    expect(w.decoder.stats.staleOutputs).toBeGreaterThan(0);
    expect(w.errors).toEqual([]);
    expect(w.closed).toBe(w.outputs);
  });

  it("recycles the buffers the mixer returns: steady playback allocates nothing", async () => {
    const frames = BLOCK * 600;
    const streams = [makeStream(0, frames), makeStream(1, frames)];
    const w = new World(streams, { frames, loop: false, ahead: 20, ring: 32 });
    const g = geometry(frames, false, BLOCK, 32);
    const ring: ArrayBuffer[][] = [[], []];
    const back: ArrayBuffer[] = [];
    const got = [0, 0];
    w.onChunk = (m) => {
      // the samples are checked on arrival: the buffers are reused once they go back
      expect(m.seq).toBe(got[m.track]);
      got[m.track] += checkChunk(m, streams, g, 0);
      for (const d of m.data) {
        ring[m.track].push(d.buffer as ArrayBuffer);
        if (ring[m.track].length > 32) back.push(ring[m.track].shift()!);
      }
    };
    await w.decoder.load();
    await w.drain();
    for (let seq = 5; seq < 560; seq += 5) {
      w.send({ type: "pos", epoch: 1, seq, bufs: back.splice(0) });
      await w.drain();
    }
    expect(got).toEqual([575, 575]);
    // the pool: the ring's 32 blocks per track plus what is on its way
    expect(w.decoder.stats.poolBuffers).toBeLessThanOrEqual(2 * (32 + 10));
    // and the packets: 2 x 3000 were fetched in 48 ranges, into a handful of buffers used over and over
    expect(w.fetched.length).toBeGreaterThan(40);
    expect(w.buffers.size).toBeLessThanOrEqual(8);
    expect(w.decoder.stats.cacheBytes).toBeLessThan(4 * 40_000);
  });

  it("works with a server that ignores Range and sends whole files", async () => {
    const frames = BLOCK * 130;
    const streams = [makeStream(0, frames)];
    const w = new World(streams, { frames, loop: false });
    w.ignoreRange = true;
    await w.decoder.load();
    await w.drain();
    w.send({ type: "pos", epoch: 1, seq: 25 });
    await w.drain();
    expect(check(w, streams, 1, 0, false).got).toEqual([120]);
    expect(w.decoder.stats.wholeFiles).toBeGreaterThan(0);
  });

  it("refuses a stream that does not match the piece", async () => {
    const frames = BLOCK * 10;
    const s = makeStream(0, frames);
    const w = new World([{ ...s, init: { ...s.init, packetCount: s.init.packetCount + 1 } }], { frames, loop: false });
    await expect(w.decoder.load()).rejects.toThrow(/index has/);
    const w2 = new World([makeStream(0, frames)], { frames: frames + PACKET, loop: false });
    await expect(w2.decoder.load()).rejects.toThrow(/frames/);
  });
});
