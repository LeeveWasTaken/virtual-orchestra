// The streaming decoder's logic: which packets to fetch and feed, what to drop, how decoded frames become blocks,
// and when to send them to the mixer. It runs in the decode worker (decode.worker.ts) with WebCodecs and HTTP Range
// requests, and in Node tests (decoder.test.ts) with a fake codec, so the plumbing is tested without a browser.
//
// One codec per track. A "run" is one continuous decode: restart (reset + configure), feed packets from a seek
// plan's first packet, drop the plan's frames, then every output frame belongs to consecutive unit frames. The rules
// from spike S1: the codec gets the OpusHead with its pre-skip zeroed and this code drops the pre-skip; 50 packets
// of pre-roll before a target; the end is trimmed at the final granule; never flush mid-stream (a run's outputs
// are counted instead: one per decode call); a loop's next pass is a fresh run from packet 0, exactly like decoding
// the file from its start. Up to five packets go to the codec as one multi-frame packet (stream.ts: mergePackets).
//
// Packets are fetched by HTTP Range a little ahead of the decoder (READ packets at a time, about 30 KB), into
// buffers that are reused, and dropped once fed: a track holds a few seconds of packets, never its file.
//
// Blocks leave in playing order, a few per message: {type: "chunk", epoch, track, seq, scales, data}. `scales` has
// one entry per block (0 = silence, no data); `data` holds the 16-bit buffers of the others. The buffers come from
// a pool and the mixer sends them back when it overwrites them, so steady playback allocates nothing.
import { packBlock } from "./pack";
import {
  FEED_MAX, FREE_BLOCKS, type Geometry, MAX_INFLIGHT, MERGE, PACKET, PACKET_US, PacketIndex, READ, READ_AHEAD, REFILL_STEP, RESUME_BLOCKS, SKIP_MIN, blockLength,
  epochTotal, fromBase64, geometry, headChannels, isSilent, lastPacketFor, mergePackets, mergeable, parseIndex, restMap, seekPlan,
  silentRun, unitBlock, wanted, zeroPreSkip,
} from "./stream";

export interface StreamTrackInit {
  id: string;
  packetsUrl: string;
  indexUrl: string;
  packetCount: number;
  preSkip: number;
  finalGranule: number;
  opusHead: string; // base64, as encoded
  silence: string; // base64 bitmap, one bit per block
}

export interface StreamInit {
  sampleRate: number;
  frames: number;
  loop: boolean;
  blockFrames: number;
  preroll: number; // packets
  tracks: StreamTrackInit[];
  epoch: number;
  startBlock: number;
  ring?: number;
  ahead?: number;
}

export interface ChunkMessage {
  type: "chunk";
  epoch: number;
  track: number;
  seq: number; // sequence number of the first block
  scales: Float32Array; // one per block; 0 = silent
  data: Int16Array[]; // the non-silent blocks' samples, in order
}

/** What the mixer sends back over the same port. */
export type SinkMessage =
  | { type: "start"; epoch: number; block: number }
  | { type: "pos"; epoch: number; seq: number; bufs?: ArrayBuffer[] }
  | { type: "recycle"; bufs: ArrayBuffer[] };

/** One decoded packet, as WebCodecs' AudioData gives it. */
export interface CodecOutput {
  readonly numberOfFrames: number;
  readonly numberOfChannels: number;
  readonly timestamp: number;
  copyTo(dest: Float32Array, options: { planeIndex: number; format?: "f32-planar" }): void;
  close(): void;
}

export interface Codec {
  /** One packet (possibly several frames); answered by exactly one output. */
  decode(packet: Uint8Array, timestamp: number): void;
  /** Reset and configure again: the start of a new run. */
  restart(): void;
  close(): void;
}

export interface Deps {
  makeCodec(track: number, description: Uint8Array, channels: number, onOutput: (o: CodecOutput) => void, onError: (e: unknown) => void): Codec;
  fetchAll(url: string): Promise<ArrayBuffer>;
  /** Bytes [start, end) of the file, read into `into` (which is at least that long): returns a view of exactly those
   * bytes, on `into`'s memory. A server that ignores the Range header gets the whole file returned instead. */
  fetchRange(url: string, start: number, end: number, signal: AbortSignal, into: Uint8Array): Promise<Uint8Array>;
  /** To the mixer. */
  post(msg: ChunkMessage, transfer: ArrayBuffer[]): void;
  /** To the main thread: progress, buffered, error. */
  notify(msg: { type: string; [k: string]: unknown }): void;
}

const SKIP = 0; // a silent block that was not decoded
const KEPT = 1; // decoded and sent
const MUTED = 2; // decoded to keep the codec's state continuous through a short rest, sent as silence
const TAG = 2 ** 36; // output timestamps carry the run's tag above the packet time, so a stale output is recognised

/** Packets [first, first + count) of a track, as fetched. */
interface Range {
  first: number;
  count: number;
  bytes: Uint8Array;
  offsets: Uint32Array;
}

interface Fetching {
  first: number;
  count: number;
  abort: AbortController;
}

interface Track {
  init: StreamTrackInit;
  index: PacketIndex;
  silence: Uint8Array; // the blocks it rests in (stream.ts: restMap), one bit per block
  head: Uint8Array;
  channels: number;
  codec: Codec | null;
  ranges: Range[];
  fetching: Fetching[];
  // the current run
  tag: number;
  fed: number; // decode calls in this run
  outs: number; // outputs received in this run
  inflight: number[]; // the first packet of each decode call not yet answered
  hungry: boolean; // a block's packets are only partly fed: feed on when outputs arrive
  nextPacket: number;
  drop: number; // decoded frames still to drop
  runBlock: number; // the unit block the next fed packets complete; -1 = the codec is not positioned
  outBlock: number; // the unit block the outputs are filling; -1 = none
  stageL: Float32Array;
  stageR: Float32Array;
  fill: number;
  // production, in sequence numbers of the epoch
  sched: number; // next block to schedule
  emit: number; // next block to send
  kinds: number[]; // SKIP / KEPT / MUTED for blocks [emit, sched)
  chunkSeq: number;
  chunkScales: number[];
  chunkData: Int16Array[];
}

export interface DecoderStats {
  epoch: number;
  runs: number; // codec restarts
  packets: number; // packets fed
  decodes: number; // decode calls (packets are merged, up to five to a call)
  blocksKept: number;
  blocksSkipped: number; // silent blocks never decoded
  blocksMuted: number;
  fetches: number;
  fetchedBytes: number;
  cacheBytes: number;
  staleOutputs: number;
  timestampMismatches: number; // outputs whose timestamp was not the next packet's
  errors: number;
  poolBuffers: number; // 16-bit block buffers in existence: in the ring, on their way, or free
  poolFree: number;
  wholeFiles: number; // packet files a server sent whole because it ignored the Range header
}

export class StreamDecoder {
  readonly g: Geometry;
  private tracks: Track[] = [];
  private epoch = 0;
  private startBlock = 0;
  private total = 0;
  private target = 0; // blocks the mixer wants
  private goal = 0; // blocks being scheduled (the target, in steps)
  private tagCounter = 0;
  private free: ArrayBuffer[] = [];
  private scratchL = new Float32Array(PACKET * 6);
  private scratchR = new Float32Array(PACKET * 6);
  private group: Uint8Array[] = [];
  private bytesFree: Uint8Array[] = []; // buffers of packet ranges that were dropped, for the next fetches
  private merged = new Uint8Array(MERGE * 1280 + 16);
  private pumping = false;
  private again = false;
  private buffered = false;
  private loaded = false;
  readonly stats: DecoderStats = {
    epoch: 0, runs: 0, packets: 0, decodes: 0, blocksKept: 0, blocksSkipped: 0, blocksMuted: 0, fetches: 0, fetchedBytes: 0, cacheBytes: 0,
    staleOutputs: 0, timestampMismatches: 0, errors: 0, poolBuffers: 0, poolFree: 0, wholeFiles: 0,
  };

  constructor(private init: StreamInit, private deps: Deps) {
    this.g = geometry(init.frames, init.loop, init.blockFrames, init.ring, init.ahead);
    this.epoch = init.epoch;
    this.startBlock = init.startBlock;
  }

  /** Fetch every track's packet index, then start decoding at the init's epoch and block. */
  async load(): Promise<void> {
    const n = this.init.tracks.length;
    let done = 0;
    this.tracks = await Promise.all(this.init.tracks.map(async (ti) => {
      const sizes = parseIndex(await this.deps.fetchAll(ti.indexUrl));
      if (sizes.length !== ti.packetCount) throw new Error(`${ti.id}: the index has ${sizes.length} packets, the piece says ${ti.packetCount}`);
      const head = fromBase64(ti.opusHead);
      const frames = ti.finalGranule - ti.preSkip;
      if (frames !== this.g.frames) throw new Error(`${ti.id}: the stream holds ${frames} frames, the unit ${this.g.frames}`);
      if (lastPacketFor(ti.preSkip, frames) >= sizes.length) throw new Error(`${ti.id}: the final granule lies beyond the last packet`);
      this.deps.notify({ type: "progress", loaded: ++done, total: n, label: ti.id });
      return this.makeTrack(ti, sizes, head);
    }));
    this.loaded = true;
    this.start(this.epoch, this.startBlock);
  }

  private makeTrack(ti: StreamTrackInit, sizes: Uint16Array, head: Uint8Array): Track {
    return {
      init: ti, index: new PacketIndex(sizes), silence: restMap(fromBase64(ti.silence), this.g.nb), head: zeroPreSkip(head), channels: headChannels(head),
      codec: null, ranges: [], fetching: [],
      tag: 0, fed: 0, outs: 0, inflight: [], hungry: false, nextPacket: 0, drop: 0, runBlock: -1, outBlock: -1,
      stageL: new Float32Array(this.g.block), stageR: new Float32Array(this.g.block), fill: 0,
      sched: 0, emit: 0, kinds: [], chunkSeq: 0, chunkScales: [], chunkData: [],
    };
  }

  /** A message from the mixer. */
  onSink(m: SinkMessage): void {
    if (m.type === "start") this.start(m.epoch, m.block);
    else if (m.type === "recycle") this.recycle(m.bufs);
    else if (m.type === "pos") {
      if (m.bufs) this.recycle(m.bufs);
      if (m.epoch !== this.epoch || !this.loaded) return;
      const want = wanted(this.g, this.total, m.seq);
      if (want > this.target) this.target = want;
      if (this.target - this.goal >= REFILL_STEP || this.target === this.total) this.goal = this.target;
      this.pump();
    }
  }

  private recycle(bufs: ArrayBuffer[]): void {
    // keep a few seconds' worth for the next blocks; the rest (the ring of an epoch a seek gave up) is let go
    const keep = FREE_BLOCKS * this.init.tracks.length;
    for (const b of bufs) {
      if (this.free.length < keep) this.free.push(b);
      else this.stats.poolBuffers--;
    }
    this.stats.poolFree = this.free.length;
  }

  private take(): ArrayBuffer {
    const b = this.free.pop();
    if (b) return b;
    this.stats.poolBuffers++;
    return new ArrayBuffer(this.g.block * 4); // stereo, 16-bit
  }

  /** A hard seek (or the first start): produce blocks from unit block `block`, as sequence 0 of `epoch`. */
  start(epoch: number, block: number): void {
    this.epoch = epoch;
    this.stats.epoch = epoch;
    this.startBlock = Math.min(Math.max(0, block), this.g.nb - 1);
    this.total = epochTotal(this.g, this.startBlock);
    this.target = wanted(this.g, this.total, 0);
    this.goal = this.target;
    this.buffered = false;
    if (!this.loaded) return;
    for (const t of this.tracks) {
      for (const d of t.chunkData) this.free.push(d.buffer as ArrayBuffer);
      t.chunkScales = [];
      t.chunkData = [];
      t.chunkSeq = 0;
      t.kinds = [];
      t.sched = 0;
      t.emit = 0;
      // whatever the codec still owes belongs to the old epoch: forget the run (its outputs carry the old tag)
      t.tag = ++this.tagCounter;
      t.fed = 0;
      t.outs = 0;
      t.inflight.length = 0;
    t.hungry = false;
      t.hungry = false;
      t.runBlock = -1;
      t.outBlock = -1;
      t.fill = 0;
      for (const f of t.fetching) f.abort.abort();
      t.fetching.length = 0;
    }
    this.pump();
  }

  // ------------------------------------------------------------------------------------------ scheduling
  private pump(): void {
    if (this.pumping) {
      this.again = true;
      return;
    }
    this.pumping = true;
    do {
      this.again = false;
      for (let i = 0; i < this.tracks.length; i++) this.pumpTrack(this.tracks[i], i);
    } while (this.again);
    this.pumping = false;
    if (!this.buffered) {
      const need = Math.min(RESUME_BLOCKS, this.total);
      if (this.tracks.every((t) => t.emit >= need)) {
        this.buffered = true;
        this.deps.notify({ type: "buffered", epoch: this.epoch });
      }
    }
  }

  private pumpTrack(t: Track, ti: number): void {
    const g = this.g;
    while (t.sched < this.goal && t.sched - t.emit < MAX_INFLIGHT) {
      const b = unitBlock(g, this.startBlock, t.sched);
      if (isSilent(t.silence, b)) {
        // a rest. A short one inside a running decode is decoded and thrown away, so the codec's state stays
        // continuous; a long one is not decoded at all, and the next sounding block starts a run with pre-roll
        if (t.runBlock === b && silentRun(t.silence, b, g.nb, SKIP_MIN) < SKIP_MIN) {
          if (!this.feed(t, ti, b)) break;
          t.kinds.push(MUTED);
        } else {
          if (t.runBlock === b) t.runBlock = -1;
          t.kinds.push(SKIP);
        }
      } else {
        if (t.runBlock !== b) {
          if (t.fed > t.outs) break; // the old run still owes outputs; a restart would lose them
          this.startRun(t, ti, b);
        }
        if (!this.feed(t, ti, b)) break;
        t.kinds.push(KEPT);
      }
      t.sched++;
      this.flushSkips(t);
    }
    this.flushChunk(t, ti, false);
  }

  private startRun(t: Track, ti: number, b: number): void {
    const plan = seekPlan(t.init.preSkip, b * this.g.block, this.init.preroll);
    if (!t.codec) {
      t.codec = this.deps.makeCodec(ti, t.head, t.channels, (o) => this.onOutput(t, ti, o), (e) => this.onError(t, ti, e));
    } else t.codec.restart();
    this.stats.runs++;
    t.tag = ++this.tagCounter;
    t.fed = 0;
    t.outs = 0;
    t.inflight.length = 0;
    t.hungry = false;
    t.nextPacket = plan.first;
    t.drop = plan.drop;
    t.runBlock = b;
    t.outBlock = b;
    t.fill = 0;
    // packets that the new run does not start in are of no use to it
    for (let i = t.ranges.length - 1; i >= 0; i--) {
      const r = t.ranges[i];
      if (r.first + r.count <= plan.first || r.first > plan.first + 4 * READ) this.dropRange(t, i);
    }
  }

  /** Feed the packets that complete unit block b. False if their bytes are not here yet (they are being fetched;
   * the pump runs again when they arrive). */
  private feed(t: Track, ti: number, b: number): boolean {
    const g = this.g;
    const end = Math.min(g.frames, (b + 1) * g.block);
    const last = Math.min(t.index.packets - 1, lastPacketFor(t.init.preSkip, end));
    for (let p = t.nextPacket; p <= last; ) {
      const r = this.rangeOf(t, p);
      if (!r) {
        this.fetch(t, ti, p);
        this.flushChunk(t, ti, true); // the mixer should not wait for blocks that are ready behind a fetch
        return false;
      }
      p = r.first + r.count;
    }
    const codec = t.codec!;
    const group = this.group;
    for (let p = t.nextPacket; p <= last; ) {
      if (t.fed - t.outs >= FEED_MAX) {
        // enough for the codec to chew on (the pre-roll of a new run is ten calls): go on when it has answered
        t.nextPacket = p;
        t.hungry = true;
        return false;
      }
      // single-frame packets with the same TOC byte go to the codec as one packet of up to MERGE frames
      group.length = 0;
      group.push(this.packet(t, p));
      const toc = group[0][0];
      if (group[0].length > 0 && mergeable(toc)) {
        while (group.length < MERGE && p + group.length <= last) {
          const next = this.packet(t, p + group.length);
          if (next.length === 0 || next[0] !== toc) break;
          group.push(next);
        }
      }
      const ts = (t.tag % 65536) * TAG + p * PACKET_US;
      if (group.length === 1) codec.decode(group[0], ts);
      else codec.decode(this.merged.subarray(0, mergePackets(group, this.merged)), ts);
      t.inflight.push(p);
      t.fed++;
      this.stats.packets += group.length;
      this.stats.decodes++;
      p += group.length;
    }
    t.nextPacket = Math.max(t.nextPacket, last + 1);
    t.hungry = false;
    t.runBlock = b + 1 < g.nb ? b + 1 : -1; // after the unit's last block the run is over
    this.readAhead(t, ti);
    return true;
  }

  private rangeOf(t: Track, p: number): Range | undefined {
    for (const r of t.ranges) if (p >= r.first && p < r.first + r.count) return r;
    return undefined;
  }

  private packet(t: Track, p: number): Uint8Array {
    const r = this.rangeOf(t, p)!;
    return r.bytes.subarray(r.offsets[p - r.first], r.offsets[p - r.first + 1]);
  }

  /** Keep about 2 s of packets fetched ahead of the decoder, and let go of what it has been fed. */
  private readAhead(t: Track, ti: number): void {
    const g = this.g;
    const n = t.index.packets;
    // the first packet from the next one to feed that is neither here nor on its way
    let have = t.nextPacket;
    for (let moved = true; moved && have < n; ) {
      moved = false;
      for (const r of t.ranges) if (have >= r.first && have < r.first + r.count) (have = r.first + r.count), (moved = true);
      for (const f of t.fetching) if (have >= f.first && have < f.first + f.count) (have = f.first + f.count), (moved = true);
    }
    const wrap = g.loop && have >= n; // a loop goes on at the stream's start
    const want = wrap ? 0 : have;
    if (want < n && (wrap ? n - t.nextPacket : have - t.nextPacket) < READ_AHEAD) {
      // worth fetching only if the decoder gets there: not when a long rest begins
      const frame = Math.max(0, want * PACKET - t.init.preSkip);
      const block = Math.min(g.nb - 1, Math.floor(frame / g.block));
      if (silentRun(t.silence, block, g.nb, SKIP_MIN) < SKIP_MIN) this.fetch(t, ti, want);
    }
    // packets behind the decoder are done with (the start of a loop is kept when the end is near)
    for (let i = t.ranges.length - 1; i >= 0; i--) {
      const r = t.ranges[i];
      const behind = r.first + r.count <= t.nextPacket;
      const far = r.first > t.nextPacket + 4 * READ;
      if ((behind && !(g.loop && r.first === 0 && t.nextPacket + 2 * READ >= n)) || far) this.dropRange(t, i);
    }
  }

  private dropRange(t: Track, i: number): void {
    const [r] = t.ranges.splice(i, 1);
    this.stats.cacheBytes -= r.bytes.byteLength;
    this.bytesFree.push(new Uint8Array(r.bytes.buffer));
  }

  /** Fetch READ packets from packet p (fewer if what follows is already here), unless that is under way. */
  private fetch(t: Track, ti: number, p: number): void {
    for (const f of t.fetching) if (p >= f.first && p < f.first + f.count) return;
    let stop = Math.min(t.index.packets, p + READ);
    for (const r of t.ranges) if (r.first > p && r.first < stop) stop = r.first;
    for (const f of t.fetching) if (f.first > p && f.first < stop) stop = f.first;
    const job: Fetching = { first: p, count: stop - p, abort: new AbortController() };
    t.fetching.push(job);
    const a = t.index.offsetOf(p);
    const b = t.index.offsetOf(stop);
    // a buffer from the pool that is long enough, or a new one (whole kilobytes, so it fits the next range too)
    let k = this.bytesFree.findIndex((u) => u.byteLength >= b - a);
    const into = k >= 0 ? this.bytesFree.splice(k, 1)[0] : new Uint8Array(Math.max(32768, Math.ceil((b - a) / 8192) * 8192));
    k = -1;
    this.stats.fetches++;
    this.deps.fetchRange(t.init.packetsUrl, a, b, job.abort.signal, into).then((bytes) => {
      const at = t.fetching.indexOf(job);
      if (at < 0) return; // a seek gave this fetch up
      t.fetching.splice(at, 1);
      if (bytes.byteLength === t.index.bytes && bytes.byteLength !== b - a) {
        // the server ignored the Range header and sent the whole file: keep this range's part of it
        this.stats.wholeFiles++;
        bytes = bytes.slice(a, b);
      }
      if (bytes.byteLength !== b - a) throw new Error(`${t.init.id}: asked for bytes ${a}-${b - 1}, got ${bytes.byteLength}`);
      t.ranges.push({ first: job.first, count: job.count, bytes, offsets: t.index.offsets(job.first, job.count) });
      this.stats.fetchedBytes += bytes.byteLength;
      this.stats.cacheBytes += bytes.byteLength;
      this.pump();
    }).catch((e) => {
      const at = t.fetching.indexOf(job);
      if (at < 0) return;
      t.fetching.splice(at, 1);
      this.fail(ti, e);
    });
  }

  // ------------------------------------------------------------------------------------------ outputs
  private onOutput(t: Track, ti: number, o: CodecOutput): void {
    const ts = o.timestamp;
    if (Math.floor(ts / TAG) !== t.tag % 65536) {
      this.stats.staleOutputs++; // from a run that a seek abandoned
      o.close();
      return;
    }
    if (Math.round((ts % TAG) / PACKET_US) !== t.inflight.shift()) this.stats.timestampMismatches++;
    t.outs++;
    const n = o.numberOfFrames;
    if (n > this.scratchL.length) {
      this.scratchL = new Float32Array(n);
      this.scratchR = new Float32Array(n);
    }
    const l = this.scratchL;
    const r = o.numberOfChannels > 1 ? this.scratchR : l;
    o.copyTo(l.subarray(0, n), { planeIndex: 0, format: "f32-planar" });
    if (o.numberOfChannels > 1) o.copyTo(r.subarray(0, n), { planeIndex: 1, format: "f32-planar" });
    o.close();
    let i = 0;
    if (t.drop > 0) {
      i = Math.min(n, t.drop);
      t.drop -= i;
    }
    let done = false;
    // frames past the unit's last block (the end trim at the final granule) fall off here: outBlock is -1
    while (i < n && t.outBlock >= 0) {
      const len = blockLength(this.g, t.outBlock);
      const take = Math.min(n - i, len - t.fill);
      t.stageL.set(l.subarray(i, i + take), t.fill);
      t.stageR.set(r.subarray(i, i + take), t.fill);
      t.fill += take;
      i += take;
      if (t.fill === len) {
        this.blockDone(t, len);
        done = true;
      }
    }
    if (done || t.hungry || t.fed === t.outs) {
      this.flushChunk(t, ti, false);
      this.pump();
    }
  }

  private blockDone(t: Track, len: number): void {
    const kind = t.kinds.shift();
    if (kind === KEPT) {
      const buf = this.take();
      const samples = new Int16Array(buf);
      const scale = packBlock(t.stageL, t.stageR, len, samples);
      if (scale > 0) {
        t.chunkScales.push(scale);
        t.chunkData.push(samples);
        this.stats.blocksKept++;
      } else {
        this.free.push(buf);
        t.chunkScales.push(0);
        this.stats.blocksMuted++;
      }
      t.emit++;
    } else if (kind === MUTED) {
      t.chunkScales.push(0);
      this.stats.blocksMuted++;
      t.emit++;
    }
    // (no entry: the block finished after a seek abandoned it)
    t.fill = 0;
    t.outBlock = t.outBlock + 1 < this.g.nb ? t.outBlock + 1 : -1;
    this.flushSkips(t);
  }

  /** Silent blocks at the head of the queue wait for nothing. */
  private flushSkips(t: Track): void {
    while (t.kinds.length && t.kinds[0] === SKIP) {
      t.kinds.shift();
      t.chunkScales.push(0);
      t.emit++;
      this.stats.blocksSkipped++;
    }
  }

  private flushChunk(t: Track, ti: number, force: boolean): void {
    const n = t.chunkScales.length;
    if (!n) return;
    // a full step, or everything that is wanted for now (or the track waits for packets: send what there is)
    if (!force && n < REFILL_STEP && t.emit < Math.min(this.goal, this.total)) return;
    const msg: ChunkMessage = { type: "chunk", epoch: this.epoch, track: ti, seq: t.chunkSeq, scales: Float32Array.from(t.chunkScales), data: t.chunkData };
    const transfer: ArrayBuffer[] = [msg.scales.buffer as ArrayBuffer];
    for (const d of t.chunkData) transfer.push(d.buffer as ArrayBuffer);
    t.chunkSeq += n;
    t.chunkScales = [];
    t.chunkData = [];
    this.deps.post(msg, transfer);
  }

  // ------------------------------------------------------------------------------------------ errors
  private onError(t: Track, ti: number, e: unknown): void {
    // a codec that reported an error is closed: make a new one and decode again from the first block not yet sent
    this.stats.errors++;
    this.deps.notify({ type: "warning", message: `${t.init.id}: decoder error (${String(e)}); restarting it` });
    try {
      t.codec?.close();
    } catch { /* already closed */ }
    t.codec = null;
    t.tag = ++this.tagCounter;
    t.fed = 0;
    t.outs = 0;
    t.inflight.length = 0;
    t.hungry = false;
    t.runBlock = -1;
    t.outBlock = -1;
    t.fill = 0;
    t.kinds = [];
    t.sched = t.emit;
    if (this.stats.errors > 64) {
      this.fail(ti, new Error("the decoder keeps failing"));
      return;
    }
    this.pump();
  }

  private fail(ti: number, e: unknown): void {
    if ((e as { name?: string })?.name === "AbortError") return;
    this.stats.errors++;
    this.deps.notify({ type: "error", message: `${this.init.tracks[ti]?.id ?? "stream"}: ${String((e as Error)?.message ?? e)}` });
  }

  close(): void {
    for (const t of this.tracks) {
      for (const f of t.fetching) f.abort.abort();
      try {
        t.codec?.close();
      } catch { /* already closed */ }
    }
  }
}
