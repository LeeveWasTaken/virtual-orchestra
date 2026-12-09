// The orchestra's mixer, running on the audio thread (AudioWorkletGlobalScope).
//
// It does not hold the piece: per track it keeps a ring of decoded blocks (15 s: about 3 s behind the playhead, 12 s
// ahead), filled by the decode worker over a MessageChannel. Every quantum it reads all tracks at one position,
// applies each track's gain (mute, solo, stem intensity: ramped, no zipper noise), wraps a loop at its end
// sample-exactly and stops a piece that does not loop at its last frame.
//
// Every change of motion is reported to the main thread as an anchor {frame, pos, playing, buffering, jump}: the
// context frame at which it took effect and the unit frame playing there. Between anchors the position advances
// exactly one frame per context frame (or not at all), so the main thread knows the position of every audio frame
// without drift (core/timeline.ts: positionAt). When the ring runs dry the mixer fades out, reports a `buffering`
// anchor that freezes the position, and reports a playing anchor again once every track has RESUME_BLOCKS ahead:
// the visual clock stops exactly as long as the audio does.
//
// Blocks are addressed by their sequence number in the current epoch (stream.ts). A seek inside what the ring
// holds only moves the playhead ("soft"). Any other seek starts a new epoch ("hard"): the worker restarts at the
// target, and blocks that are still on their way from the old epoch are recognised by their epoch and returned.
//
// Several mixers may run in one AudioContext, one per unit of a piece. `playAt` starts a mixer at an exact context
// frame, also inside a quantum: at the frame after another unit's last one, the two join without a gap or an
// overlap (the next movement follows attacca). `dispose` ends a mixer for good.
//
//   main   -> init {frames, loop, block, tracks, ring, ahead, epoch, startBlock}, port {port}, gains, master,
//             play {req}, pause, seek {pos, req}, playAt {frame, fade, req}, dispose
//   worker -> chunk {epoch, track, seq, scales, data}
//   -> worker: start {epoch, block}, pos {epoch, seq, bufs?} (bufs: 16-bit buffers the ring no longer holds)
//   -> main:   anchor, tick {frame, pos} twice a second while playing, stats twice a second
import { type Geometry, RESUME_BLOCKS, blockLength, epochTotal, geometry } from "./stream";

declare const currentFrame: number;
declare function registerProcessor(name: string, ctor: unknown): void;
declare class AudioWorkletProcessor {
  readonly port: MessagePort;
}

interface Ring {
  seq: Int32Array; // slot -> the sequence number it holds
  ep: Int32Array; // slot -> the epoch it was stored in
  scale: Float32Array; // slot -> sample scale
  data: (Int16Array | null)[]; // slot -> samples (null = a silent block)
  got: number; // blocks received in a row in this epoch
  gain: number; // current (ramped)
  target: number;
}

interface Chunk {
  epoch: number;
  track: number;
  seq: number;
  scales: Float32Array;
  data: Int16Array[];
}

type Pending = { kind: "pause" } | { kind: "seek"; pos: number } | { kind: "stall" };

const FADE = 192; // frames of declick fade (4 ms)
const STOPPED = 0;
const RUNNING = 1; // the position advances
const STALLED = 2; // wants to play, waits for the ring

class OrchestraMixer extends AudioWorkletProcessor {
  private g: Geometry = geometry(1, true);
  private tracks: Ring[] = [];
  private sink: MessagePort | null = null;
  private epoch = 1;
  private startBlock = 0;
  private total = 0; // blocks this epoch can produce
  private cov = 0; // blocks every track has, in a row from the epoch's start
  private hi = 0; // the furthest sequence number played in this epoch
  private pos = 0; // unit frame at the next quantum's first frame
  private cur = 0; // the unit block holding pos
  private seq = 0; // its sequence number
  private wantPlay = false;
  private state = STOPPED;
  private fade = 0; // 0..1 declick gain
  private fadeDir = 0; // +1 fading in, -1 fading out, 0 steady
  private pending: Pending | null = null;
  private master = 1;
  private masterTarget = 1;
  private jump = 0; // counts seeks: an anchor with a new value is a discontinuity
  private req = 0; // the last play/seek request seen (the main thread measures its latency)
  private needAnchor = false; // post an anchor at the start of the next quantum (where currentFrame is exact)
  private report = false; // tell the worker where the playhead is
  private recycle: ArrayBuffer[] = [];
  private sweep = 0; // ring slots still to be looked at for blocks of earlier epochs
  private lastTick = 0;
  private lastStats = 0;
  private lastSend = 0;
  private stored = 0; // blocks with samples in the ring
  private startAt = -1; // a scheduled start: the context frame to play the first frame at (-1: none)
  private startFade = true; // with the declick fade-in (false: at full level from its first sample)
  private dead = false; // disposed: process() returns false and the node goes away
  private counters = { underruns: 0, hardCuts: 0, misses: 0, stale: 0, gaps: 0, softSeeks: 0, hardSeeks: 0, resumes: 0, chunks: 0 };

  constructor() {
    super();
    this.port.onmessage = (e: MessageEvent) => this.onMessage(e.data);
  }

  // ------------------------------------------------------------------------------------------ messages
  private onMessage(m: { type: string; [k: string]: unknown }): void {
    switch (m.type) {
      case "init": {
        const g = geometry(m.frames as number, m.loop as boolean, m.block as number, m.ring as number | undefined, m.ahead as number | undefined);
        this.g = g;
        this.tracks = Array.from({ length: m.tracks as number }, () => ({
          seq: new Int32Array(g.ring).fill(-1), ep: new Int32Array(g.ring), scale: new Float32Array(g.ring),
          data: new Array<Int16Array | null>(g.ring).fill(null), got: 0, gain: 1, target: 1,
        }));
        this.epoch = (m.epoch as number) ?? 1;
        this.startBlock = (m.startBlock as number) ?? 0;
        this.total = epochTotal(g, this.startBlock);
        this.cur = this.startBlock;
        this.pos = this.startBlock * g.block;
        this.seq = 0;
        this.hi = 0;
        this.cov = 0;
        break;
      }
      case "port":
        this.sink = m.port as MessagePort;
        this.sink.onmessage = (e: MessageEvent) => this.onChunk(e.data as Chunk);
        break;
      case "gains": {
        const g = m.gains as number[];
        for (let i = 0; i < g.length; i++) {
          const t = this.tracks[i];
          if (t) t.target = g[i];
        }
        break;
      }
      case "master":
        this.masterTarget = m.value as number;
        break;
      case "stats":
        this.postStats(currentFrame);
        break;
      case "play":
        this.req = (m.req as number) ?? this.req;
        this.wantPlay = true;
        this.startAt = -1;
        if (!this.g.loop && this.pos >= this.g.frames) {
          this.jumpTo(0); // at the end of a piece that does not loop: play it again
          this.needAnchor = true;
        } else if (this.state === STOPPED) {
          this.pending = null;
          this.start();
          this.needAnchor = true;
        } else if (this.state === RUNNING && this.fadeDir < 0 && this.pending?.kind === "pause") {
          this.pending = null; // resumed during the pause fade: keep going
          this.fadeDir = 1;
          this.needAnchor = true;
        }
        break;
      case "playAt":
        // (the mixer only waits: wantPlay stays false until the frame comes, so a seek meanwhile starts nothing)
        this.req = (m.req as number) ?? this.req;
        this.startAt = Math.max(0, Math.round(m.frame as number));
        this.startFade = m.fade !== false;
        break;
      case "dispose":
        this.dead = true;
        this.state = STOPPED;
        this.wantPlay = false;
        this.tracks = [];
        this.recycle = [];
        if (this.sink) {
          this.sink.onmessage = null;
          this.sink.close?.();
          this.sink = null;
        }
        break;
      case "pause":
        this.wantPlay = false;
        this.startAt = -1;
        if (this.state === RUNNING) {
          this.fadeDir = -1;
          if (this.pending?.kind !== "seek") this.pending = { kind: "pause" }; // a seek under way lands paused
        } else if (this.state === STALLED) {
          this.state = STOPPED;
          this.needAnchor = true;
        }
        break;
      case "seek": {
        this.req = (m.req as number) ?? this.req;
        const pos = Math.max(0, Math.min(this.g.frames - 1, Math.round(m.pos as number)));
        if (this.state === RUNNING && this.fade > 0) {
          this.fadeDir = -1;
          this.pending = { kind: "seek", pos };
        } else {
          this.pending = null;
          this.jumpTo(pos);
          this.needAnchor = true;
        }
        break;
      }
    }
  }

  /** Blocks from the worker go into their slots; the buffers they push out go back to the worker. */
  private onChunk(m: Chunk): void {
    const r = this.tracks[m.track];
    this.counters.chunks++;
    if (!r || m.epoch !== this.epoch || m.seq !== r.got) {
      // from before a hard seek (or, which never happens on an ordered port, out of order)
      if (r && m.epoch === this.epoch) this.counters.gaps++;
      else this.counters.stale++;
      for (const d of m.data) this.recycle.push(d.buffer as ArrayBuffer);
    } else {
      const ring = this.g.ring;
      let k = 0;
      for (let i = 0; i < m.scales.length; i++) {
        const s = m.seq + i;
        const slot = s % ring;
        const old = r.data[slot];
        if (old) {
          this.recycle.push(old.buffer as ArrayBuffer);
          this.stored--;
        }
        const sc = m.scales[i];
        r.seq[slot] = s;
        r.ep[slot] = this.epoch;
        r.scale[slot] = sc;
        if (sc > 0) {
          r.data[slot] = m.data[k++];
          this.stored++;
        } else r.data[slot] = null;
      }
      const was = r.got;
      r.got += m.scales.length;
      if (was === this.cov) {
        // this track was (one of) the furthest behind: every track's blocks in a row decide what can be played
        let c = r.got;
        for (const t of this.tracks) if (t.got < c) c = t.got;
        this.cov = c;
      }
    }
    if (this.recycle.length >= 48) this.sendPos();
  }

  private sendPos(): void {
    this.report = false;
    this.lastSend = currentFrame;
    if (!this.sink) return;
    if (this.recycle.length) {
      const bufs = this.recycle;
      this.recycle = [];
      this.sink.postMessage({ type: "pos", epoch: this.epoch, seq: this.hi, bufs }, bufs);
    } else this.sink.postMessage({ type: "pos", epoch: this.epoch, seq: this.hi });
  }

  private postAnchor(frame: number): void {
    this.port.postMessage({
      type: "anchor", frame, pos: this.pos, playing: this.state === RUNNING, buffering: this.state === STALLED,
      jump: this.jump, req: this.req, ended: !this.g.loop && this.pos >= this.g.frames,
    });
  }

  // ------------------------------------------------------------------------------------------ the ring
  /** Can playback (re)start here: RESUME_BLOCKS of every track ahead, or everything there is? */
  private ready(): boolean {
    return this.cov >= this.total || this.cov - this.seq >= RESUME_BLOCKS;
  }

  /** Frames every track has from the playhead on. */
  private avail(): number {
    if (this.cov >= this.total) return Infinity;
    const ahead = this.cov - this.seq;
    if (ahead <= 0) return 0;
    const g = this.g;
    let f = this.cur * g.block + blockLength(g, this.cur) - this.pos + (ahead - 1) * g.block;
    if (g.loop) {
      const toLast = g.nb - 1 - this.cur; // the loop's last block may be short
      if (toLast > 0 && toLast < ahead) f -= g.block - blockLength(g, g.nb - 1);
    }
    return f;
  }

  private start(): void {
    if (this.ready()) {
      this.state = RUNNING;
      this.fadeDir = 1;
    } else this.state = STALLED;
  }

  /** Move the playhead (at a quantum boundary, the output silent): inside the ring if it can, else a new epoch. */
  private jumpTo(pos: number): void {
    this.jump++;
    this.fade = 0;
    this.fadeDir = 0;
    if (!this.softSeek(pos)) this.hardSeek(pos);
    if (this.wantPlay) this.start();
    else this.state = STOPPED;
    this.report = true;
  }

  private softSeek(pos: number): boolean {
    const g = this.g;
    const tb = Math.floor(pos / g.block);
    let s: number;
    if (g.resident) s = (tb - this.startBlock + g.nb) % g.nb;
    else if (g.loop) {
      s = this.seq + ((tb - this.cur + g.nb) % g.nb); // ahead in the buffer ...
      if (s >= this.cov) s -= g.nb; // ... or behind, in what the ring still holds
    } else s = this.seq + (tb - this.cur);
    // the worker never produces past hi + ahead, so nothing from hi + ahead - ring on has been overwritten
    const low = g.resident ? 0 : Math.max(0, this.hi + g.ahead - g.ring);
    if (s < low || s >= this.cov) return false;
    const end = Math.min(this.cov, s + RESUME_BLOCKS);
    for (const r of this.tracks) {
      for (let q = s; q < end; q++) {
        const slot = q % g.ring;
        if (r.ep[slot] !== this.epoch || r.seq[slot] !== q) return false;
      }
    }
    this.pos = pos;
    this.cur = tb;
    this.seq = s;
    if (s > this.hi) this.hi = s;
    this.counters.softSeeks++;
    return true;
  }

  private hardSeek(pos: number): void {
    const g = this.g;
    this.epoch++;
    this.startBlock = Math.floor(pos / g.block);
    this.cur = this.startBlock;
    this.pos = pos;
    this.seq = 0;
    this.hi = 0;
    this.cov = 0;
    this.total = epochTotal(g, this.startBlock);
    for (const r of this.tracks) r.got = 0;
    this.sweep = this.tracks.length * g.ring; // what the ring holds is of no use now: give it back, a little per quantum
    this.counters.hardSeeks++;
    this.sink?.postMessage({ type: "start", epoch: this.epoch, block: this.startBlock });
  }

  // ------------------------------------------------------------------------------------------ the audio
  process(_inputs: Float32Array[][], outputs: Float32Array[][]): boolean {
    const out = outputs[0];
    const outL = out[0];
    const outR = out[1] ?? out[0];
    const n = outL.length;
    const g = this.g;
    if (this.dead) return false;
    // a scheduled start that falls into this quantum (or is overdue): the first `off` frames stay silent
    let off = 0;
    if (this.startAt >= 0 && currentFrame + n > this.startAt) {
      const at = Math.max(0, this.startAt - currentFrame);
      this.startAt = -1;
      if (this.state !== RUNNING) {
        this.wantPlay = true;
        this.pending = null;
        if (this.ready()) {
          this.state = RUNNING;
          this.fade = this.startFade ? 0 : 1;
          this.fadeDir = this.startFade ? 1 : 0;
          off = at;
          this.postAnchor(currentFrame + off);
        } else {
          this.state = STALLED; // not decoded yet: it starts, with a fade, as soon as it is
          this.needAnchor = true;
        }
      }
    }
    if (this.state === STALLED && this.wantPlay && this.ready()) {
      this.state = RUNNING;
      this.fadeDir = 1;
      this.counters.resumes++;
      this.needAnchor = true;
    }
    if (this.state === RUNNING) {
      const have = this.avail();
      if (have < n) {
        // the ring cannot fill this quantum: stop here. The fade-out below normally got there first
        if (this.fade > 0) this.counters.hardCuts++;
        const p = this.pending;
        this.pending = null;
        this.fade = 0;
        this.fadeDir = 0;
        if (p?.kind === "seek") this.jumpTo(p.pos);
        else if (p?.kind === "pause") this.state = STOPPED;
        else {
          this.state = STALLED;
          if (p?.kind !== "stall") this.counters.underruns++;
        }
        this.needAnchor = true;
      } else if (have < 2 * n + FADE && this.fadeDir >= 0 && !this.pending) {
        // running dry: fade out over the frames that are left, then stall
        this.fadeDir = -1;
        this.pending = { kind: "stall" };
        this.counters.underruns++;
      }
    }
    if (this.needAnchor) {
      // currentFrame is this quantum's first frame, which plays unit frame this.pos
      this.needAnchor = false;
      this.postAnchor(currentFrame);
    }
    if (this.state !== RUNNING) {
      this.housekeeping(n);
      return true; // outputs are already zero
    }
    const B = g.block;
    const nb = g.nb;
    const ring = g.ring;
    const ep = this.epoch;
    // a piece that does not loop ends inside this quantum: render what is left of it
    const span = n - off;
    const m = !g.loop && this.pos + span > g.frames ? g.frames - this.pos : span;
    // ---- mix every track at this quantum's positions
    for (let t = 0; t < this.tracks.length; t++) {
      const r = this.tracks[t];
      const g0 = r.gain;
      const g1 = Math.abs(r.target - g0) < 1e-4 ? r.target : g0 + (r.target - g0) * 0.2;
      r.gain = g1;
      if (g0 === 0 && g1 === 0) continue;
      const dg = (g1 - g0) / n;
      let s = this.seq;
      let b = this.cur;
      let w = this.pos - b * B;
      let i = 0;
      while (i < m) {
        const len = b === nb - 1 ? g.frames - b * B : B;
        const cnt = Math.min(m - i, len - w);
        const slot = s % ring;
        if (r.ep[slot] === ep && r.seq[slot] === s) {
          const d = r.data[slot];
          if (d) {
            const sc = r.scale[slot];
            let o = w * 2;
            for (let k = off + i, k1 = k + cnt; k < k1; k++) {
              const gg = (g0 + dg * k) * sc;
              outL[k] += d[o++] * gg;
              outR[k] += d[o++] * gg;
            }
          }
        } else this.counters.misses++; // never happens: avail() said the block is here
        i += cnt;
        w += cnt;
        if (w >= len) {
          w = 0;
          b = b + 1 < nb ? b + 1 : 0;
          s = g.resident && s + 1 >= nb ? 0 : s + 1;
        }
      }
    }
    // ---- declick fade and master volume
    const m0 = this.master;
    const m1 = Math.abs(this.masterTarget - m0) < 1e-4 ? this.masterTarget : m0 + (this.masterTarget - m0) * 0.2;
    this.master = m1;
    let fade = this.fade;
    let switchAt = -1;
    for (let i = off; i < n; i++) {
      if (this.fadeDir > 0) fade = Math.min(1, fade + 1 / FADE);
      else if (this.fadeDir < 0) {
        fade = Math.max(0, fade - 1 / FADE);
        if (fade === 0 && switchAt < 0) switchAt = i + 1;
      }
      const gg = fade * fade * (m0 + ((m1 - m0) * i) / n); // squared: a smooth (quadratic) fade curve
      outL[i] *= gg;
      outR[i] *= gg;
    }
    this.fade = fade;
    if (this.fadeDir > 0 && fade >= 1) this.fadeDir = 0;
    // ---- advance the playhead
    let rem = m;
    let ended = false;
    while (rem > 0) {
      const len = this.cur === nb - 1 ? g.frames - this.cur * B : B;
      const cnt = Math.min(rem, this.cur * B + len - this.pos);
      this.pos += cnt;
      rem -= cnt;
      if (this.pos >= this.cur * B + len) {
        if (this.cur + 1 < nb) this.cur++;
        else if (g.loop) {
          this.cur = 0;
          this.pos = 0;
        } else {
          ended = true;
          break;
        }
        this.seq = g.resident && this.seq + 1 >= nb ? 0 : this.seq + 1;
        if (this.seq > this.hi) this.hi = this.seq;
        this.report = true;
      }
    }
    if (ended) {
      // the last frame of a piece that does not loop has played: stop exactly there
      this.state = STOPPED;
      this.wantPlay = false;
      this.pending = null;
      this.fade = 0;
      this.fadeDir = 0;
      this.postAnchor(currentFrame + off + m);
    } else if (switchAt >= 0 && this.pending) {
      // the fade-out finished in this quantum: pause, seek or stall at the next quantum boundary
      const p = this.pending;
      this.pending = null;
      this.fadeDir = 0;
      if (p.kind === "pause") this.state = STOPPED;
      else if (p.kind === "seek") this.jumpTo(p.pos);
      else this.state = STALLED;
      this.postAnchor(currentFrame + n);
    } else if (currentFrame - this.lastTick >= 24000) {
      // a tick now and then: (frame, pos) for the main thread to verify its position mapping
      this.lastTick = currentFrame;
      this.port.postMessage({ type: "tick", frame: currentFrame + n, pos: this.pos });
    }
    this.housekeeping(n);
    return true;
  }

  /** After a hard seek: return the blocks of earlier epochs to the worker, a few hundred slots per quantum (all at
   * once would be one long step on the audio thread). A slot is only ever used if it carries the current epoch. */
  private sweepStale(): void {
    const ring = this.g.ring;
    const ep = this.epoch;
    for (let k = 0; k < 512 && this.sweep > 0; k++) {
      const i = --this.sweep;
      const r = this.tracks[(i / ring) | 0];
      const slot = i % ring;
      const d = r.data[slot];
      if (d && r.ep[slot] !== ep) {
        this.recycle.push(d.buffer as ArrayBuffer);
        r.data[slot] = null;
        r.seq[slot] = -1;
        this.stored--;
      }
    }
  }

  private housekeeping(n: number): void {
    if (this.sweep > 0) this.sweepStale();
    // buffers that left the ring go back with the next position report, or after 0.1 s at the latest
    if (this.report || this.recycle.length >= 48 || (this.recycle.length > 0 && currentFrame - this.lastSend >= 4800)) this.sendPos();
    if (currentFrame - this.lastStats >= 24000) {
      this.lastStats = currentFrame;
      this.postStats(currentFrame + n);
    }
  }

  private postStats(frame: number): void {
    this.port.postMessage({
      type: "stats", frame, epoch: this.epoch, state: this.state, ahead: this.cov >= this.total ? -1 : this.cov - this.seq,
      stored: this.stored, ...this.counters,
    });
  }
}

registerProcessor("orchestra-mixer", OrchestraMixer);

export {}; // a module (so tests can import it); the worklet scope only needs registerProcessor above
