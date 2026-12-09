// The packet index maths and the block geometry of the streamed audio.
import { describe, expect, it } from "vitest";
import {
  BLOCK, PACKET, PacketIndex, RING_BLOCKS, blockLength, epochTotal, fromBase64, geometry, headChannels, headPreSkip, isSilent, lastPacketFor,
  mergePackets, mergeable, parseIndex, restMap, seekPlan, silentRun, splitPacket, unitBlock, zeroPreSkip,
} from "./stream";

describe("the OpusHead", () => {
  // the head the exporter writes for every track: version 1, 2 channels, pre-skip 312, 48 kHz
  const head = fromBase64("T3B1c0hlYWQBAjgBgLsAAAAAAA==");

  it("carries the pre-skip and the channel count", () => {
    expect(head.length).toBe(19);
    expect(headPreSkip(head)).toBe(312);
    expect(headChannels(head)).toBe(2);
  });

  it("goes to the decoder with its pre-skip zeroed, the original untouched", () => {
    const z = zeroPreSkip(head);
    expect(headPreSkip(z)).toBe(0);
    expect(headPreSkip(head)).toBe(312);
    expect([...z.subarray(0, 10)]).toEqual([...head.subarray(0, 10)]);
    expect([...z.subarray(12)]).toEqual([...head.subarray(12)]);
    expect(() => zeroPreSkip(new Uint8Array(19))).toThrow();
  });
});

describe("seek plans", () => {
  it("the linear case: from packet 0, dropping the pre-skip", () => {
    expect(seekPlan(312, 0, 50)).toEqual({ first: 0, target: 0, drop: 312 });
  });

  it("pre-rolls 50 packets and drops them, the pre-skip and the offset into the target packet", () => {
    // unit frame 480 000 (10 s) is stream frame 480 312: packet 500, 312 frames in
    const p = seekPlan(312, 480_000, 50);
    expect(p).toEqual({ first: 450, target: 500, drop: 50 * PACKET + 312 });
    // the first kept frame is the target: packets fed from `first`, `drop` frames gone
    expect(p.first * PACKET + p.drop - 312).toBe(480_000);
  });

  it("lands exactly on any frame", () => {
    for (const frame of [0, 1, 311, 312, 647, 648, 959, 960, 4799, 4800, 5_279_999]) {
      for (const pre of [0, 4, 50]) {
        const p = seekPlan(312, frame, pre);
        expect(p.first * PACKET + p.drop).toBe(frame + 312);
        expect(p.first).toBe(Math.max(0, p.target - pre));
        expect(p.target * PACKET <= frame + 312 && frame + 312 < (p.target + 1) * PACKET).toBe(true);
      }
    }
  });

  it("cannot pre-roll before the stream's start", () => {
    expect(seekPlan(312, 4800, 50)).toEqual({ first: 0, target: 5, drop: 5112 });
  });

  it("knows the last packet a block needs", () => {
    // block 0 = unit frames 0..4799 = stream frames 312..5111: packets 0..5
    expect(lastPacketFor(312, 4800)).toBe(5);
    expect(lastPacketFor(312, 9600)).toBe(10);
    expect(lastPacketFor(0, 4800)).toBe(4);
    // a unit of 110 s: 5 280 000 frames end in packet 5500, the last of 5501
    expect(lastPacketFor(312, 5_280_000)).toBe(5500);
  });
});

describe("the packet index", () => {
  const sizes = new Uint16Array(1000).map((_, i) => 100 + ((i * 37) % 400));
  const offsets = [0];
  for (const s of sizes) offsets.push(offsets[offsets.length - 1] + s);
  const idx = new PacketIndex(sizes);

  it("reads little-endian u16 sizes", () => {
    const buf = new Uint8Array([0x34, 0x12, 0xfa, 0x01, 0xff, 0xff]).buffer;
    expect([...parseIndex(buf)]).toEqual([0x1234, 0x01fa, 0xffff]);
    expect(() => parseIndex(new ArrayBuffer(3))).toThrow();
  });

  it("gives every packet's offset as a prefix sum", () => {
    expect(idx.packets).toBe(1000);
    expect(idx.bytes).toBe(offsets[1000]);
    for (let i = 0; i <= 1000; i++) expect(idx.offsetOf(i)).toBe(offsets[i]);
    expect(idx.offsetOf(5000)).toBe(idx.bytes); // past the end: the file's size
  });

  it("places the packets of a byte range: any run of packets, as the worker fetches them", () => {
    for (const [first, count] of [[0, 128], [450, 128], [255, 3], [872, 128], [999, 1]]) {
      const local = idx.offsets(first, count);
      expect(local.length).toBe(count + 1);
      // the range is bytes [offsetOf(first), offsetOf(first + count)); packet k of it lies at local[k]..local[k + 1]
      for (let k = 0; k <= count; k++) expect(idx.offsetOf(first) + local[k]).toBe(offsets[first + k]);
      expect(local[count]).toBe(idx.offsetOf(first + count) - idx.offsetOf(first));
    }
  });

  it("holds a 32-minute track in 192 KB of sizes and 3 KB of offsets", () => {
    const long = new PacketIndex(new Uint16Array(96_000).fill(240));
    expect(long.sizes.byteLength).toBe(192_000);
    expect(long.offsetOf(96_000)).toBe(96_000 * 240);
    expect(long.offsetOf(70_001)).toBe(70_001 * 240);
  });
});

describe("merging packets (the repacketizer's code 3, VBR)", () => {
  const toc = (31 << 3) | 4; // CELT fullband 20 ms, stereo, one frame
  const frame = (len: number, seed: number) => Uint8Array.from({ length: len + 1 }, (_, i) => (i === 0 ? toc : (seed * 31 + i * 7) & 255));

  it("puts five single-frame packets into one, frame lengths first, and splits back into the same frames", () => {
    const packets = [frame(240, 1), frame(3, 2), frame(251, 3), frame(252, 4), frame(506, 5)];
    const out = new Uint8Array(4096);
    const n = mergePackets(packets, out);
    const merged = out.subarray(0, n);
    expect(merged[0]).toBe(toc | 3); // the same config and channels, frame count code 3
    expect(merged[1]).toBe(0x80 | 5); // VBR, no padding, 5 frames
    // lengths of all frames but the last: 240, 3, 251 in one byte; 252 as 252 + 4 * 0
    expect([...merged.subarray(2, 7)]).toEqual([240, 3, 251, 252, 0]);
    expect(n).toBe(2 + 5 + 240 + 3 + 251 + 252 + 506);
    const frames = splitPacket(merged);
    expect(frames.length).toBe(5);
    frames.forEach((fr, i) => expect([...fr]).toEqual([...packets[i].subarray(1)]));
  });

  it("writes long frames with the two-byte length", () => {
    for (const len of [252, 253, 255, 256, 600, 1275]) {
      const packets = [frame(len, 9), frame(10, 8)];
      const out = new Uint8Array(4096);
      const merged = out.subarray(0, mergePackets(packets, out));
      const first = merged[2];
      expect(first).toBeGreaterThanOrEqual(252);
      expect(first + 4 * merged[3]).toBe(len); // RFC 6716 section 3.2.1
      const frames = splitPacket(merged);
      expect(frames[0].length).toBe(len);
      expect(frames[1].length).toBe(10);
    }
  });

  it("keeps an empty frame (a packet that is only its TOC byte)", () => {
    const packets = [frame(0, 1), frame(40, 2), frame(0, 3)];
    const out = new Uint8Array(256);
    const frames = splitPacket(out.subarray(0, mergePackets(packets, out)));
    expect(frames.map((f) => f.length)).toEqual([0, 40, 0]);
  });

  it("merges only single-frame packets with the same TOC byte", () => {
    expect(mergeable(toc)).toBe(true);
    expect(mergeable(toc | 1)).toBe(false); // two frames already
    expect(mergeable(toc | 3)).toBe(false);
    const other = frame(20, 3);
    other[0] = (27 << 3) | 4; // another bandwidth
    const out = new Uint8Array(256);
    expect(() => mergePackets([frame(20, 1), other], out)).toThrow();
    expect(() => mergePackets([frame(20, 1)], out)).toThrow();
    // a single packet passes through splitPacket as its one frame
    expect(splitPacket(frame(20, 1)).length).toBe(1);
  });
});

describe("blocks", () => {
  it("cuts a unit into 0.1 s blocks, the last one short", () => {
    const g = geometry(BLOCK * 2 + 2400, true);
    expect(g.nb).toBe(3);
    expect(blockLength(g, 0)).toBe(BLOCK);
    expect(blockLength(g, 2)).toBe(2400);
    expect(geometry(5_280_000, true).nb).toBe(1100);
  });

  it("keeps a short loop in the ring whole, streams a long one", () => {
    expect(geometry(BLOCK * RING_BLOCKS, true).resident).toBe(true);
    expect(geometry(BLOCK * (RING_BLOCKS + 1), true).resident).toBe(false);
    expect(geometry(BLOCK * 3, false).resident).toBe(false);
    expect(geometry(5_280_000, true).resident).toBe(false);
  });

  it("maps sequence numbers to unit blocks, across a loop's seam", () => {
    const loop = geometry(BLOCK * 1100, true);
    expect(unitBlock(loop, 1090, 0)).toBe(1090);
    expect(unitBlock(loop, 1090, 9)).toBe(1099);
    expect(unitBlock(loop, 1090, 10)).toBe(0);
    expect(unitBlock(loop, 1090, 1110)).toBe(0);
    expect(epochTotal(loop, 1090)).toBe(Infinity);
    const once = geometry(BLOCK * 1100, false);
    expect(unitBlock(once, 1090, 9)).toBe(1099);
    expect(unitBlock(once, 1090, 10)).toBe(-1);
    expect(epochTotal(once, 1090)).toBe(10);
    expect(epochTotal(geometry(BLOCK * 3, true), 2)).toBe(3);
  });

  it("reads the silence bitmap in little-endian bit order", () => {
    const bits = new Uint8Array([0b0000_0101, 0b1000_0000]);
    expect([0, 1, 2, 3, 7, 8, 15].map((b) => isSilent(bits, b))).toEqual([true, false, true, false, false, false, true]);
    // the start of a church bell's bitmap as an export wrote it: 25 bytes of sound, then 0xFE: block 200 sounds, 201 on
    // are silent
    const bell = fromBase64("AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAP7//////////wM=");
    expect(isSilent(bell, 0)).toBe(false);
    expect(isSilent(bell, 200)).toBe(false);
    expect(isSilent(bell, 201)).toBe(true);
  });

  it("keeps the silent blocks next to sound (the codec's pre-echo and tails live there): rests are what is left", () => {
    const bits = new Uint8Array([0b1111_0110, 0b0000_0011]); // blocks 1, 2, 4..9 silent; 0 and 3 sound
    const rests = restMap(bits, 10);
    // 1 and 2 touch block 0 or 3; 4 touches 3; 5..9 are clear of sound (9 is the unit's last block)
    expect(Array.from({ length: 10 }, (_, b) => isSilent(rests, b))).toEqual([false, false, false, false, false, true, true, true, true, true]);
    // a track that never sounds rests throughout; one that always sounds never does
    expect([...restMap(new Uint8Array([0xff, 0x03]), 10)]).toEqual([0xff, 0x03]);
    expect([...restMap(new Uint8Array(2), 10)]).toEqual([0, 0]);
  });

  it("counts silent blocks in a row, up to a limit and to the unit's end", () => {
    const bits = new Uint8Array([0b1111_0110, 0b0000_0011]); // blocks 1, 2, 4..9 silent
    expect(silentRun(bits, 0, 10, 15)).toBe(0);
    expect(silentRun(bits, 1, 10, 15)).toBe(2);
    expect(silentRun(bits, 4, 10, 15)).toBe(6);
    expect(silentRun(bits, 4, 10, 3)).toBe(3);
    expect(silentRun(bits, 4, 8, 15)).toBe(4);
  });
});
