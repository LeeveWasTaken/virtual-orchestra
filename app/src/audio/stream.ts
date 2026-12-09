// The maths of streamed audio (piece format 2), shared by the decode worker, the mixer worklet and the tests.
// No DOM, no audio, no WebCodecs: everything here is pure and unit-tested (stream.test.ts).
//
// A track's audio is one Opus stream: `packets` (the packets back to back) and `index` (one little-endian u16 size
// per packet). Every packet holds PACKET = 960 frames, so packet i starts at stream frame 960 i. The stream starts
// with `preSkip` frames that are not part of the unit, and ends at `finalGranule`:
//
//     unit frame f  =  stream frame f + preSkip          (0 <= f < frames = finalGranule - preSkip)
//
// The app plays in blocks of BLOCK = 4800 frames (0.1 s, 5 packets). The mixer keeps a ring of blocks per track;
// the worker fills it ahead of the playhead. Blocks are counted two ways:
//   - a unit block b covers unit frames [b * BLOCK, min(frames, (b + 1) * BLOCK));
//   - a sequence number counts blocks in playing order since the last hard seek (the epoch's start block), so it
//     keeps growing across a loop's seam: unit block = (startBlock + seq) mod blockCount.

export const BLOCK = 4800; // frames per block: 0.1 s at 48 kHz (the silence bitmap's blockFrames)
export const PACKET = 960; // frames per Opus packet (20 ms)
export const PACKET_US = 20_000; // one packet in microseconds (WebCodecs timestamps)
export const READ = 128; // packets per byte range the worker fetches (2.56 s, about 30 KB at 96 kbps)
export const READ_AHEAD = 100; // it fetches the next range when fewer packets than this are left to feed (2 s)

export const RING_BLOCKS = 152; // blocks the mixer's ring holds per track (15.2 s)
export const AHEAD_BLOCKS = 120; // blocks the worker keeps decoded ahead of the playhead (12 s)
// what stays behind the playhead is the rest of the ring: RING_BLOCKS - AHEAD_BLOCKS = 32 blocks (3.2 s), so a seek
// up to 3 s back needs no decoding.
// After a start (the first, or a seek that has to be decoded) the worker decodes START_BLOCKS at once and then
// RAMP blocks for every block played, until it is AHEAD_BLOCKS ahead (after 3.3 s of playing). A seek that the next
// one overtakes, or one made while paused, then costs 2 s of decoding instead of 12.
export const START_BLOCKS = 20;
// Block buffers the worker keeps for reuse, per track (4 s). After a seek that has to be decoded the mixer returns
// everything it held; what is beyond this goes back to the browser instead of waiting in a list.
export const FREE_BLOCKS = 40;
export const RAMP = 4;
export const RESUME_BLOCKS = 4; // blocks every track must have before a stalled mixer starts again (0.4 s)
export const REFILL_STEP = 5; // the worker tops the ring up in steps of this many blocks (one message per track)
export const MAX_INFLIGHT = 5; // blocks per track that may be scheduled and not yet sent (keeps the tracks in step)
// Decode calls a track may have unanswered. The browser's decoder keeps every output buffer it ever needed at one
// time (38 KB for 100 ms), so a track that got its whole second of pre-roll at once would hold 0.4 MB for good.
export const FEED_MAX = 3;
export const SKIP_MIN = 15; // a silent run at least this long (1.5 s) is not decoded: 1 s of pre-roll resumes it

export function fromBase64(s: string): Uint8Array {
  const bin = atob(s);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

/** The OpusHead for the decoder: a copy with the pre-skip field (u16 LE at bytes 10-11, RFC 7845 section 5.1)
 * zeroed. Both Chrome's and WebView2's decoders trim the head's pre-skip after every configure, also after a
 * seek's reset; with it zeroed the decoder maps packets to PCM and nothing else, and the app drops frames itself
 * (spike S1). */
export function zeroPreSkip(head: Uint8Array): Uint8Array {
  if (head.length < 19 || String.fromCharCode(...head.subarray(0, 8)) !== "OpusHead") throw new Error("not an OpusHead packet");
  const out = head.slice();
  out[10] = 0;
  out[11] = 0;
  return out;
}

export function headPreSkip(head: Uint8Array): number {
  return head[10] | (head[11] << 8);
}

export function headChannels(head: Uint8Array): number {
  return head[9];
}

export interface SeekPlan {
  first: number; // first packet to feed after the decoder's reset
  target: number; // packet holding the target frame
  drop: number; // decoded frames to drop: pre-roll + pre-skip + the offset into the target packet
}

/** Feed packets from `first` and drop `drop` decoded frames to land exactly on unit frame `frame`. Frame 0 is the
 * linear case: first = 0, drop = preSkip. `preroll` packets before the target let the decoder's state converge
 * (50 = 1 s gives the linear decode to float rounding; RFC 7845's 80 ms does not: spike S1). */
export function seekPlan(preSkip: number, frame: number, preroll: number): SeekPlan {
  const stream = frame + preSkip;
  const target = Math.floor(stream / PACKET);
  const first = Math.max(0, target - preroll);
  return { first, target, drop: stream - first * PACKET };
}

/** The last packet needed to decode unit frames up to (not including) `endFrame`. */
export function lastPacketFor(preSkip: number, endFrame: number): number {
  return Math.floor((endFrame - 1 + preSkip) / PACKET);
}

/** The index file: one little-endian u16 size per packet. */
export function parseIndex(buf: ArrayBuffer): Uint16Array {
  if (buf.byteLength % 2) throw new Error(`packet index of ${buf.byteLength} bytes: not a list of u16 sizes`);
  const n = buf.byteLength / 2;
  const out = new Uint16Array(n);
  const view = new DataView(buf);
  for (let i = 0; i < n; i++) out[i] = view.getUint16(i * 2, true);
  return out;
}

/** Byte offsets for the packet file, kept sparse: the exact offset of every 256th packet, the rest by a short
 * sum of sizes. A 32-minute track has 96 000 packets: 192 KB of sizes and 3 KB of offsets. */
export class PacketIndex {
  readonly packets: number;
  readonly bytes: number;
  private readonly sparse: Float64Array; // offset of packet 256 k

  constructor(readonly sizes: Uint16Array) {
    this.packets = sizes.length;
    this.sparse = new Float64Array((this.packets >> 8) + 2);
    let off = 0;
    for (let i = 0; i < this.packets; i++) {
      if ((i & 255) === 0) this.sparse[i >> 8] = off;
      off += sizes[i];
    }
    this.bytes = off;
  }

  /** Byte offset of packet i in the packet file (i = packets gives the file's size). */
  offsetOf(packet: number): number {
    if (packet >= this.packets) return this.bytes;
    let off = this.sparse[packet >> 8];
    for (let i = packet & ~255; i < packet; i++) off += this.sizes[i];
    return off;
  }

  /** Offsets of packets [first, first + count) relative to the first one's byte, and one more for the end. */
  offsets(first: number, count: number): Uint32Array {
    const out = new Uint32Array(count + 1);
    for (let i = 0; i < count; i++) out[i + 1] = out[i] + this.sizes[first + i];
    return out;
  }
}

// ------------------------------------------------------------------------------------------ packets
export const MERGE = 5; // packets fed to the decoder as one (100 ms; an Opus packet may hold up to 120 ms)

/** Can this packet be merged with others of the same TOC byte? Only a packet that holds exactly one frame (frame
 * count code 0, RFC 6716 section 3.2.2). */
export function mergeable(toc: number): boolean {
  return (toc & 3) === 0;
}

/** Merge single-frame Opus packets that share one TOC byte (same mode, bandwidth, frame size and channels) into
 * one packet with several frames: code 3, VBR (RFC 6716 section 3.2.5), which is what libopus' repacketizer
 * writes. The decoder decodes the frames one after the other exactly as it would the separate packets, so the
 * samples are the same; the app only hands the browser a fifth of the objects (each packet costs an
 * EncodedAudioChunk and an AudioData that stay in memory until the worker's next garbage collection).
 * `packets[i]` are the packets (TOC byte first); writes into `out` and returns the length. */
export function mergePackets(packets: readonly Uint8Array[], out: Uint8Array): number {
  const n = packets.length;
  if (n < 2 || n > 48) throw new Error(`cannot merge ${n} packets`);
  const toc = packets[0][0];
  let o = 0;
  out[o++] = toc | 3;
  out[o++] = 0x80 | n; // VBR, no padding, n frames
  for (let i = 0; i < n - 1; i++) {
    // every frame but the last is preceded by its length: 0..251 in one byte, more as 252..255 + 4 * second
    const len = packets[i].length - 1;
    if (len < 252) out[o++] = len;
    else {
      const first = 252 + (len & 3);
      out[o++] = first;
      out[o++] = (len - first) >> 2;
    }
  }
  for (let i = 0; i < n; i++) {
    const p = packets[i];
    if (p[0] !== toc || !mergeable(toc)) throw new Error("only single-frame packets with the same TOC byte can be merged");
    out.set(p.subarray(1), o);
    o += p.length - 1;
  }
  return o;
}

/** The frames of an Opus packet with frame count code 0 or 3 (VBR or CBR, no padding): the inverse of
 * mergePackets, for tests and checks. */
export function splitPacket(packet: Uint8Array): Uint8Array[] {
  const toc = packet[0];
  const code = toc & 3;
  if (code === 0) return [packet.subarray(1)];
  if (code !== 3) throw new Error(`frame count code ${code} is not handled`);
  const b = packet[1];
  const n = b & 63;
  if (b & 0x40) throw new Error("padding is not handled");
  let o = 2;
  const lens: number[] = [];
  if (b & 0x80) {
    for (let i = 0; i < n - 1; i++) {
      let len = packet[o++];
      if (len >= 252) len += 4 * packet[o++];
      lens.push(len);
    }
  } else {
    const each = (packet.length - 2) / n;
    for (let i = 0; i < n - 1; i++) lens.push(each);
  }
  const frames: Uint8Array[] = [];
  for (let i = 0; i < n - 1; i++) {
    frames.push(packet.subarray(o, o + lens[i]));
    o += lens[i];
  }
  frames.push(packet.subarray(o));
  return frames;
}

// ------------------------------------------------------------------------------------------ blocks
/** How a unit is cut into blocks, and how the ring holds it. */
export interface Geometry {
  frames: number; // the unit's length in frames
  loop: boolean;
  block: number;
  nb: number; // blocks in the unit (the last one may be short)
  ring: number; // blocks the ring holds per track
  ahead: number; // blocks decoded ahead of the playhead
  /** A loop short enough to live in the ring whole: it is decoded once and never evicted. */
  resident: boolean;
}

export function geometry(frames: number, loop: boolean, block = BLOCK, ring = RING_BLOCKS, ahead = AHEAD_BLOCKS): Geometry {
  const nb = Math.ceil(frames / block);
  return { frames, loop, block, nb, ring, ahead, resident: loop && nb <= ring };
}

/** Frames in unit block b (the last block ends with the unit). */
export function blockLength(g: Geometry, b: number): number {
  return Math.min(g.frames, (b + 1) * g.block) - b * g.block;
}

/** The unit block that sequence number `seq` of an epoch starting at `startBlock` plays; -1 past the end of a unit
 * that does not loop. */
export function unitBlock(g: Geometry, startBlock: number, seq: number): number {
  const b = startBlock + seq;
  if (g.loop) return b % g.nb;
  return b < g.nb ? b : -1;
}

/** How many blocks of an epoch the worker should have produced when the playhead is in block `seq` of it. */
export function wanted(g: Geometry, total: number, seq: number): number {
  if (g.resident) return total;
  return Math.min(total, seq + g.ahead, START_BLOCKS + seq * RAMP);
}

/** How many blocks an epoch can ever produce: the rest of the unit, the whole loop if it is resident, or no limit
 * for a streamed loop. */
export function epochTotal(g: Geometry, startBlock: number): number {
  if (!g.loop) return g.nb - startBlock;
  return g.resident ? g.nb : Infinity;
}

/** The silence bitmap: one bit per block, little-endian bit order; 1 = the track is silent there (the source's
 * peak is below -100 dBFS), so the block is neither decoded nor stored. */
export function isSilent(bitmap: Uint8Array, b: number): boolean {
  return ((bitmap[b >> 3] >> (b & 7)) & 1) === 1;
}

/** The blocks a track really rests in: silent by the bitmap, and so are both neighbours. The bitmap is taken from
 * the source, but a codec smears a little: Opus puts pre-echo before a sharp attack and lets a tail ring on, into a
 * block the source left silent (measured up to -58 dBFS, just before a coin hit). Such a block is decoded and
 * played like any other; only blocks at least 0.1 s away from sound are skipped. Same layout as the bitmap. */
export function restMap(bitmap: Uint8Array, nb: number): Uint8Array {
  const out = new Uint8Array(Math.ceil(nb / 8));
  for (let b = 0; b < nb; b++) {
    if (isSilent(bitmap, b) && (b === 0 || isSilent(bitmap, b - 1)) && (b === nb - 1 || isSilent(bitmap, b + 1))) out[b >> 3] |= 1 << (b & 7);
  }
  return out;
}

/** Silent blocks in a row from b, in stream order (it stops at the unit's end), counted up to `max`. */
export function silentRun(bitmap: Uint8Array, b: number, nb: number, max: number): number {
  let n = 0;
  while (n < max && b + n < nb && isSilent(bitmap, b + n)) n++;
  return n;
}
