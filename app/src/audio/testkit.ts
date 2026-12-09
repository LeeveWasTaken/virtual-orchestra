// A test bench for the streaming audio path, for Node (vitest): fake packet streams whose every sample is a known
// function of its position, a fake codec that behaves like the real one where it matters (one output per packet,
// asynchronous, a restart drops what is queued, and its output is only right after enough pre-roll), fake Range
// requests, and the mixer worklet run against a mocked AudioWorkletGlobalScope. Not part of the app's bundle.
import { type ChunkMessage, type Codec, type CodecOutput, type Deps, type SinkMessage, type StreamInit, type StreamTrackInit, StreamDecoder } from "./decoder";
import { packBlock } from "./pack";
import { BLOCK, PACKET, PACKET_US, type Geometry, blockLength, geometry, isSilent, restMap, splitPacket } from "./stream";

/** The sample of track `track` at stream frame q (pre-skip included): noise, so any offset shows. */
export function signal(track: number, q: number, ch: number): number {
  let x = Math.imul(q + 1, 0x9e3779b1) ^ Math.imul(track + 1, 0x85ebca6b) ^ Math.imul(ch + 1, 0x27d4eb2f);
  x = Math.imul(x ^ (x >>> 15), 0x2c1b3c6d);
  x ^= x >>> 13;
  return ((x >>> 0) / 4294967296 - 0.5) * (0.3 + 0.1 * (track % 4));
}

export interface FakeStream {
  track: number;
  init: StreamTrackInit;
  frames: number;
  preSkip: number;
  packets: Uint8Array;
  index: ArrayBuffer;
  silence: Uint8Array; // the bitmap as the exporter writes it
  rests: Uint8Array; // the blocks that are sent as silence: silent, and not next to a sounding block
}

function toBase64(b: Uint8Array): string {
  let s = "";
  for (const v of b) s += String.fromCharCode(v);
  return btoa(s);
}

/** Size of fake packet i: a TOC byte and a frame of 4 to 600 bytes (some need the two-byte length when merged). */
export function packetSize(track: number, i: number): number {
  return 5 + ((i * 7 + track * 3) % 29) + (i % 11 === 3 ? 300 + ((i * 13) % 290) : 0);
}

/** TOC byte of fake packet i: one frame (code 0), stereo, a 20 ms CELT fullband config; now and then the encoder
 * changes the bandwidth for a few packets (another config), which ends a merge. */
export function packetToc(track: number, i: number): number {
  const config = (i + track) % 37 < 3 ? 27 : 31;
  return (config << 3) | 4;
}

/** A stream of `frames` unit frames. Packet i is shaped like an Opus packet: a TOC byte, then a frame that starts
 * with the packet's number. */
export function makeStream(track: number, frames: number, opts: { preSkip?: number; silent?: (b: number) => boolean; block?: number } = {}): FakeStream {
  const preSkip = opts.preSkip ?? 312;
  const block = opts.block ?? BLOCK;
  const finalGranule = frames + preSkip;
  const count = Math.ceil(finalGranule / PACKET);
  const sizes = new Uint16Array(count);
  let total = 0;
  for (let i = 0; i < count; i++) total += sizes[i] = packetSize(track, i);
  const packets = new Uint8Array(total);
  const view = new DataView(packets.buffer);
  let off = 0;
  for (let i = 0; i < count; i++) {
    packets[off] = packetToc(track, i);
    view.setUint32(off + 1, i, true);
    for (let k = 5; k < sizes[i]; k++) packets[off + k] = (i + k) & 255;
    off += sizes[i];
  }
  const index = new ArrayBuffer(count * 2);
  const iv = new DataView(index);
  for (let i = 0; i < count; i++) iv.setUint16(i * 2, sizes[i], true);
  const nb = Math.ceil(frames / block);
  const silence = new Uint8Array(Math.ceil(nb / 8));
  for (let b = 0; b < nb; b++) if (opts.silent?.(b)) silence[b >> 3] |= 1 << (b & 7);
  const head = new Uint8Array(19);
  head.set([..."OpusHead"].map((c) => c.charCodeAt(0)));
  head[8] = 1;
  head[9] = 2;
  head[10] = preSkip & 255;
  head[11] = preSkip >> 8;
  new DataView(head.buffer).setUint32(12, 48000, true);
  const id = `t${track}`;
  return {
    track, frames, preSkip, packets, index, silence, rests: restMap(silence, nb),
    init: { id, packetsUrl: `${id}.packets`, indexUrl: `${id}.idx`, packetCount: count, preSkip, finalGranule, opusHead: toBase64(head), silence: toBase64(silence) },
  };
}

/** What unit block b of a stream must arrive as: its scale and samples (scale 0 = silent). */
export function expectedBlock(s: FakeStream, g: Geometry, b: number): { scale: number; data: Int16Array } {
  const len = blockLength(g, b);
  const data = new Int16Array(g.block * 2);
  if (isSilent(s.rests, b)) return { scale: 0, data };
  const l = new Float32Array(len);
  const r = new Float32Array(len);
  for (let i = 0; i < len; i++) {
    const q = b * g.block + i + s.preSkip;
    l[i] = signal(s.track, q, 0);
    r[i] = signal(s.track, q, 1);
  }
  return { scale: packBlock(l, r, len, data), data };
}

/** What the mixer plays of a stream at unit frame f (0 = left, 1 = right), after packing. */
export function expectedSample(s: FakeStream, g: Geometry, f: number, ch: number, cache: Map<string, { scale: number; data: Int16Array }>): number {
  const b = Math.floor(f / g.block);
  const key = `${s.track}:${b}`;
  let e = cache.get(key);
  if (!e) cache.set(key, (e = expectedBlock(s, g, b)));
  return e.scale === 0 ? 0 : e.data[(f - b * g.block) * 2 + ch] * e.scale;
}

function rng(seed: number): () => number {
  let s = seed >>> 0;
  return () => {
    s = (Math.imul(s, 1664525) + 1013904223) >>> 0;
    return s / 4294967296;
  };
}

/** The decoder with fake codecs and fake files. Outputs wait in `pending` until drain() delivers them, in an
 * order that is shuffled between codecs (as with real decoders on several threads) and kept within one. */
export class World {
  readonly files = new Map<string, Uint8Array>();
  readonly fetched: { url: string; start: number; end: number }[] = [];
  readonly buffers = new Set<ArrayBuffer>(); // every buffer a range was ever read into
  readonly chunks: ChunkMessage[] = [];
  readonly notes: { type: string; [k: string]: unknown }[] = [];
  readonly errors: string[] = [];
  pending: { codec: FakeCodec; deliver: () => void }[] = [];
  outputs = 0;
  closed = 0;
  decodes = 0; // decode calls
  lateOutputs = false; // a restart lets the outputs that were queued through, as a late callback would
  ignoreRange = false; // a server without Range support: every request gets the whole file
  onChunk: ((m: ChunkMessage, transfer: ArrayBuffer[]) => void) | null = null;
  readonly decoder: StreamDecoder;
  private rand: () => number;

  constructor(readonly streams: FakeStream[], init: Partial<StreamInit> & { frames: number; loop: boolean }, seed = 1) {
    this.rand = rng(seed);
    for (const s of streams) {
      this.files.set(s.init.packetsUrl, s.packets);
      this.files.set(s.init.indexUrl, new Uint8Array(s.index));
    }
    const full: StreamInit = {
      sampleRate: 48000, blockFrames: BLOCK, preroll: 50, tracks: streams.map((s) => s.init), epoch: 1, startBlock: 0, ...init,
    };
    this.preroll = full.preroll;
    const deps: Deps = {
      makeCodec: (track, description, _channels, onOutput, onError) => new FakeCodec(this, streams[track], description, onOutput, onError),
      fetchAll: async (url) => {
        const f = this.files.get(url);
        if (!f) throw new Error(`${url}: HTTP 404`);
        return f.slice().buffer;
      },
      fetchRange: async (url, start, end, signal, into) => {
        this.fetched.push({ url, start, end });
        await null;
        if (signal.aborted) throw Object.assign(new Error("aborted"), { name: "AbortError" });
        const f = this.files.get(url)!;
        if (this.ignoreRange) return f.slice();
        if (into.byteLength < end - start) this.errors.push(`${url}: a buffer of ${into.byteLength} bytes for ${end - start}`);
        // like a BYOB read: the bytes land in the caller's buffer
        into.set(f.subarray(start, end));
        this.buffers.add(into.buffer as ArrayBuffer);
        return new Uint8Array(into.buffer as ArrayBuffer, 0, end - start);
      },
      post: (m, transfer) => {
        if (this.onChunk) this.onChunk(m, transfer);
        else this.chunks.push(m);
      },
      notify: (m) => this.notes.push(m),
    };
    this.decoder = new StreamDecoder(full, deps);
  }

  readonly preroll: number;

  /** Deliver outputs and let fetches finish until nothing moves. */
  async drain(limit = Infinity): Promise<void> {
    let n = 0;
    for (;;) {
      for (let k = 0; k < 6; k++) await null;
      if (!this.pending.length || n >= limit) return;
      const pick = this.pending[Math.floor(this.rand() * this.pending.length)].codec;
      const i = this.pending.findIndex((p) => p.codec === pick);
      const [p] = this.pending.splice(i, 1);
      p.deliver();
      n++;
    }
  }

  send(m: SinkMessage): void {
    this.decoder.onSink(m);
  }
}

class FakeCodec implements Codec {
  private first = -1;
  private prev = -1;
  private count = 0;

  constructor(private world: World, private stream: FakeStream, description: Uint8Array, private onOutput: (o: CodecOutput) => void, _onError: (e: unknown) => void) {
    if (description[10] || description[11]) world.errors.push(`${stream.init.id}: the description's pre-skip is not zeroed`);
  }

  decode(packet: Uint8Array, timestamp: number): void {
    const world = this.world;
    const track = this.stream.track;
    const id = this.stream.init.id;
    // parse the packet as a decoder would: one frame, or several (the app merges up to five)
    const frames = splitPacket(packet.slice());
    const ids: number[] = [];
    const good: boolean[] = [];
    for (const fr of frames) {
      const i = new DataView(fr.buffer, fr.byteOffset, fr.byteLength).getUint32(0, true);
      if (fr.byteLength !== packetSize(track, i) - 1) world.errors.push(`${id}: the frame of packet ${i} has ${fr.byteLength} bytes`);
      if ((packet[0] & 0xfc) !== (packetToc(track, i) & 0xfc)) world.errors.push(`${id}: packet ${i} arrived under another TOC byte`);
      for (let k = 4; k < fr.byteLength; k++) if (fr[k] !== ((i + k + 1) & 255)) { world.errors.push(`${id}: packet ${i} is corrupt`); break; }
      if (this.first < 0) this.first = i;
      else if (i !== this.prev + 1) world.errors.push(`${id}: packet ${i} fed after ${this.prev}`);
      this.prev = i;
      // like Opus: right only from the stream's start, or after enough packets of pre-roll
      good.push(this.first === 0 || this.count >= world.preroll);
      this.count++;
      ids.push(i);
    }
    if (frames.length > 6) world.errors.push(`${id}: a packet of ${frames.length} frames is longer than 120 ms`);
    if (Math.round((timestamp % 2 ** 36) / PACKET_US) !== ids[0]) world.errors.push(`${id}: packet ${ids[0]} has timestamp ${timestamp}`);
    world.decodes++;
    const out: CodecOutput = {
      numberOfFrames: PACKET * ids.length, numberOfChannels: 2, timestamp,
      copyTo(dest, options) {
        for (let f = 0; f < ids.length; f++) {
          for (let k = 0; k < PACKET; k++) dest[f * PACKET + k] = good[f] ? signal(track, ids[f] * PACKET + k, options.planeIndex) : 7;
        }
      },
      close() {
        world.closed++;
      },
    };
    world.outputs++;
    world.pending.push({ codec: this, deliver: () => this.onOutput(out) });
  }

  restart(): void {
    if (!this.world.lateOutputs) {
      const mine = this.world.pending.filter((p) => p.codec === this).length;
      this.world.pending = this.world.pending.filter((p) => p.codec !== this);
      this.world.outputs -= mine;
    }
    this.first = -1;
    this.prev = -1;
    this.count = 0;
  }

  close(): void {}
}

// ------------------------------------------------------------------------------------------ the mixer worklet
export type Msg = { type: string; [k: string]: unknown };

export interface Proc {
  port: { onmessage: (e: { data: Msg }) => void; postMessage: (m: Msg) => void };
  process(i: Float32Array[][], o: Float32Array[][]): boolean;
}

export const QUANTUM = 128;
const scope = globalThis as unknown as Record<string, unknown>;
let Ctor: (new () => Proc) | null = null;

/** Load the real worklet module into a mocked AudioWorkletGlobalScope (once). */
export async function loadWorklet(): Promise<void> {
  if (Ctor) return;
  scope.AudioWorkletProcessor = class {
    port = { onmessage: (_e: { data: Msg }) => {}, postMessage: (_m: Msg) => {} };
  };
  scope.registerProcessor = (_name: string, c: new () => Proc) => (Ctor = c);
  scope.currentFrame = 0;
  await import("./mixer.worklet");
}

export interface Anchor {
  frame: number;
  pos: number;
  playing: boolean;
  buffering: boolean;
  jump: number;
  ended: boolean;
}

/** One mixer with its ports: `posted` is what it told the main thread, `toWorker` what it told the worker. */
export class Bench {
  readonly proc: Proc;
  readonly posted: Msg[] = [];
  readonly toWorker: Msg[] = [];
  readonly outL: number[] = [];
  readonly outR: number[] = [];
  readonly g: Geometry;
  frame = 0;
  onWorker: ((m: Msg) => void) | null = null;
  private sinkHandler: { onmessage: ((e: { data: unknown }) => void) | null; postMessage: (m: Msg) => void };

  constructor(tracks: number, frames: number, loop: boolean, opts: { ring?: number; ahead?: number; startBlock?: number } = {}) {
    this.proc = new Ctor!();
    this.proc.port.postMessage = (m) => this.posted.push(m);
    this.g = geometry(frames, loop, BLOCK, opts.ring, opts.ahead);
    this.sinkHandler = {
      onmessage: null,
      postMessage: (m) => {
        this.toWorker.push(m);
        this.onWorker?.(m);
      },
    };
    this.send({ type: "init", frames, loop, block: BLOCK, tracks, ring: opts.ring, ahead: opts.ahead, epoch: 1, startBlock: opts.startBlock ?? 0 });
    this.send({ type: "port", port: this.sinkHandler });
  }

  send(m: Msg): void {
    this.proc.port.onmessage({ data: m });
  }

  /** A message from the worker (a chunk). */
  chunk(m: unknown): void {
    this.sinkHandler.onmessage!({ data: m });
  }

  render(quanta: number): void {
    for (let q = 0; q < quanta; q++) {
      scope.currentFrame = this.frame;
      const l = new Float32Array(QUANTUM);
      const r = new Float32Array(QUANTUM);
      this.proc.process([], [[l, r]]);
      for (let i = 0; i < QUANTUM; i++) {
        this.outL.push(l[i]);
        this.outR.push(r[i]);
      }
      this.frame += QUANTUM;
    }
  }

  get anchors(): Anchor[] {
    return this.posted.filter((p) => p.type === "anchor") as unknown as Anchor[];
  }

  /** The mixer's counters, now. */
  get stats(): Record<string, number> {
    this.send({ type: "stats" });
    return this.posted[this.posted.length - 1] as unknown as Record<string, number>;
  }
}
