// The audio side on the main thread, for one unit of a piece: the mixer worklet (mixer.worklet.ts), the decode
// worker that streams every track's packets into it (decode.worker.ts), and the clock that tells the views which
// position of the unit is audible right now. Every engine plays into the same AudioContext (48 kHz), so two units
// share one clock: the next one can be loaded while the current one plays and be started at an exact frame of it.
//
//   decode worker ══ MessageChannel ══> mixer worklet ──> volume ──> speakers
//        ▲  packets by HTTP Range             │ anchors, ticks, stats
//        └──── init ──── main thread <────────┘
//
// The main thread never touches audio data. It sends play, pause, seek and gains to the mixer and reads the mixer's
// anchors; the worker and the mixer arrange between themselves what to decode.
import workletUrl from "./mixer.worklet.ts?worker&url";
import { type Anchor, anchorAt, positionAt } from "../core/timeline";
import type { Piece } from "../data/types";
import type { DecoderStats, StreamInit } from "./decoder";
import { BLOCK } from "./stream";

export interface LoadProgress {
  loaded: number;
  total: number;
  label: string;
}

export interface ClockReading {
  time: number; // unit time (s) audible at the requested moment
  playing: boolean; // the position advances
  buffering: boolean; // it stands still because the audio waits for decoded data
  ended: boolean; // a piece that does not loop has played its last frame
  jump: number; // counts seeks: a change since the last reading is a discontinuity
  contextTime: number;
  outputLatency: number;
}

/** The mixer's own counters, posted twice a second. */
export interface MixerStats {
  epoch: number;
  state: number; // 0 stopped, 1 running, 2 stalled
  ahead: number; // blocks every track has ahead of the playhead; -1 = everything to the end
  stored: number; // blocks with samples in the ring
  underruns: number; // stalls because the ring ran dry (not after a seek)
  hardCuts: number; // stops without a completed fade-out (a click)
  misses: number; // a block the mixer wanted and did not find (never, by construction)
  stale: number; // chunks from before a hard seek, dropped
  gaps: number;
  softSeeks: number;
  hardSeeks: number;
  resumes: number;
  chunks: number;
}

interface Request {
  id: number;
  perf: number;
  kind: "play" | "seek";
}

// one AudioContext per sample rate for the life of the page, and the mixer's module loaded into it once
const contexts = new Map<number, { ctx: AudioContext; module: Promise<void> | null }>();

function sharedContext(sampleRate: number): { ctx: AudioContext; module: Promise<void> | null } {
  let c = contexts.get(sampleRate);
  if (!c) {
    c = { ctx: new AudioContext({ sampleRate, latencyHint: "interactive" }), module: null };
    contexts.set(sampleRate, c);
  }
  return c;
}

export class AudioEngine {
  readonly ctx: AudioContext;
  readonly sr: number;
  readonly frames: number;
  readonly loop: boolean;
  private node!: AudioWorkletNode;
  private worker!: Worker;
  private volume!: GainNode;
  private analyser!: AnalyserNode;
  private scope = new Float32Array(4096);
  private anchors: Anchor[] = [{ frame: 0, pos: 0, playing: false, jump: 0 }];
  private wantPlaying = false;
  private reqId = 0;
  private requests: Request[] = []; // asked for, not yet audible
  private measuring: { perf: number; frame: number; kind: "play" | "seek" }[] = []; // audible at `frame`: waiting for a valid output timestamp
  private statsWaiters: ((s: DecoderStats | null) => void)[] = [];
  private mixerAt = -1; // the context frame of the mixer's last stats
  private armed: number | null = null; // the context frame a start is scheduled for
  /** The context frame after this unit's last one, once it has played it (from the mixer's `ended` anchor). */
  lastEndFrame: number | null = null;
  /** The context frame at which a scheduled start took effect (the mixer's anchor for it). */
  startFrame: number | null = null;
  private disposed = false;
  /** Verification of the position mapping: worklet ticks checked against positionAt (frames of error). */
  tickChecks = 0;
  tickWorstFrames = 0;
  /** From load() to the first blocks of every track being in the ring. */
  readyMs = 0;
  /** Milliseconds from a play() or seek() call to the first sample it leads to leaving the speakers. */
  readonly playToSoundMs: number[] = [];
  readonly seekToSoundMs: number[] = [];
  mixer: MixerStats = { epoch: 1, state: 0, ahead: 0, stored: 0, underruns: 0, hardCuts: 0, misses: 0, stale: 0, gaps: 0, softSeeks: 0, hardSeeks: 0, resumes: 0, chunks: 0 };
  /** Anchors with `buffering`: every time the audio (and so the visual clock) stood still to wait for data. */
  stalls = 0;
  onError: (message: string) => void = (m) => console.error(m);

  constructor(private piece: Piece) {
    this.ctx = sharedContext(piece.sampleRate).ctx;
    this.sr = this.ctx.sampleRate;
    this.frames = piece.frames;
    this.loop = piece.loop;
  }

  /** Wake the audio output inside a click or a key press, before anything is loaded: a browser lets a page start
   * sound only once its user has touched it. */
  static unlock(sampleRate = 48000): void {
    const { ctx } = sharedContext(sampleRate);
    if (ctx.state !== "running") void ctx.resume().catch(() => {});
  }


  /** Start the mixer and the decode worker; resolves when the first blocks of every track are decoded (play then
   * starts at once). The rest is decoded as the music plays. */
  async load(onProgress: (p: LoadProgress) => void): Promise<void> {
    const piece = this.piece;
    if (this.sr !== piece.sampleRate) console.warn(`AudioContext runs at ${this.sr} Hz, the data at ${piece.sampleRate} Hz`);
    if (piece.stream.blockFrames !== BLOCK) throw new Error(`the piece's silence bitmap uses blocks of ${piece.stream.blockFrames} frames; the app expects ${BLOCK}`);
    const t0 = performance.now();
    const shared = sharedContext(piece.sampleRate);
    await (shared.module ??= this.ctx.audioWorklet.addModule(workletUrl));
    if (this.disposed) throw new Error("the unit was closed while it loaded");
    this.node = new AudioWorkletNode(this.ctx, "orchestra-mixer", { numberOfInputs: 0, numberOfOutputs: 1, outputChannelCount: [2] });
    // mixer -> volume -> speakers; a tap before the volume measures what the mixer plays (mute/solo/intensity)
    this.volume = this.ctx.createGain();
    this.analyser = this.ctx.createAnalyser();
    this.analyser.fftSize = 4096;
    this.node.connect(this.volume).connect(this.ctx.destination);
    this.node.connect(this.analyser);
    this.node.port.onmessage = (e) => this.onMixer(e.data);
    const channel = new MessageChannel();
    this.node.port.postMessage({ type: "init", frames: this.frames, loop: this.loop, block: BLOCK, tracks: piece.tracks.length, epoch: 1, startBlock: 0 });
    this.node.port.postMessage({ type: "port", port: channel.port1 }, [channel.port1]);
    this.worker = new Worker(new URL("./decode.worker.ts", import.meta.url), { type: "module" });
    const init: StreamInit = {
      sampleRate: piece.sampleRate, frames: this.frames, loop: this.loop, blockFrames: BLOCK, preroll: piece.stream.preroll,
      tracks: piece.stream.tracks, epoch: 1, startBlock: 0,
    };
    await new Promise<void>((resolve, reject) => {
      let ready = false;
      this.worker.onerror = (e) => (ready ? this.onError(e.message) : reject(new Error(e.message)));
      this.worker.onmessage = (e) => {
        const m = e.data as { type: string; [k: string]: unknown };
        if (m.type === "progress") onProgress({ loaded: m.loaded as number, total: m.total as number, label: this.piece.tracks[this.piece.trackIndex.get(m.label as string) ?? -1]?.name ?? String(m.label) });
        else if (m.type === "buffered") {
          if (!ready) {
            ready = true;
            this.readyMs = performance.now() - t0;
            resolve();
          }
        } else if (m.type === "warning") console.warn(m.message);
        else if (m.type === "error") {
          if (ready) this.onError(String(m.message));
          else reject(new Error(String(m.message)));
        } else if (m.type === "stats") {
          for (const w of this.statsWaiters.splice(0)) w(m.stats as DecoderStats | null);
        }
      };
      this.worker.postMessage({ type: "init", init, port: channel.port2 }, [channel.port2]);
    });
  }

  private onMixer(m: { type: string; frame: number; pos: number } & Partial<Anchor> & Partial<MixerStats>): void {
    if (m.type === "anchor") {
      const a: Anchor = { frame: m.frame, pos: m.pos, playing: !!m.playing, buffering: !!m.buffering, jump: m.jump ?? 0, req: m.req ?? 0, ended: !!m.ended };
      this.anchors.push(a);
      this.anchors.sort((x, y) => x.frame - y.frame); // stable: anchors on the same frame keep their order
      if (this.anchors.length > 32) this.anchors.splice(0, this.anchors.length - 32);
      if (a.buffering) this.stalls++;
      if (a.ended) {
        this.wantPlaying = false;
        this.lastEndFrame = a.frame;
      }
      if (a.playing && this.armed !== null && this.startFrame === null) this.startFrame = a.frame;
      if (a.playing) {
        // sound starts at this anchor's frame: it answers the newest request the mixer had seen by then
        const req = this.requests.filter((r) => r.id <= (a.req ?? 0)).pop();
        this.requests = this.requests.filter((r) => r.id > (a.req ?? 0));
        if (req) this.measuring.push({ perf: req.perf, frame: a.frame, kind: req.kind });
      }
    } else if (m.type === "tick") {
      const expect = positionAt(this.anchors, m.frame, this.frames, this.loop);
      let err = Math.abs(expect - m.pos);
      if (this.loop) err = Math.min(err, this.frames - err);
      this.tickChecks++;
      this.tickWorstFrames = Math.max(this.tickWorstFrames, err);
    } else if (m.type === "stats") {
      this.mixer = m as unknown as MixerStats;
      this.mixerAt = m.frame;
    }
  }

  /** Stop and let go of everything: the worker with its decoders, the mixer with its ring. The AudioContext stays
   * (the next unit plays into it). */
  dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    this.wantPlaying = false;
    this.requests = [];
    for (const w of this.statsWaiters.splice(0)) w(null);
    this.worker?.terminate();
    if (this.node) {
      this.node.port.postMessage({ type: "dispose" });
      this.node.port.onmessage = null;
      this.node.disconnect();
      this.volume.disconnect();
      this.analyser.disconnect();
    }
  }

  // ------------------------------------------------------------------------------------------ the hand-over
  /** The context frame after this unit's last one, if it plays on from here undisturbed: known once it is playing
   * and every block to its end is in the mixer's ring (so it cannot stall any more), and for good once the mixer
   * has played the last frame (which it reports a moment before that frame is heard). Null otherwise, and for a
   * loop, which has no end. */
  endFrame(): number | null {
    if (this.loop) return null;
    const a = this.anchors[this.anchors.length - 1];
    if (a?.ended) return a.frame;
    if (!this.wantPlaying || !a?.playing || this.mixer.ahead >= 0 || this.mixerAt < a.frame) return null;
    return a.frame + (this.frames - a.pos);
  }

  /** Schedule the start of this unit (from its first frame) at an exact frame of the audio context: the frame
   * after another unit's last one for a hand-over without a gap (`fade` false: its first sample plays at full
   * level), or later, after a silence. */
  playAt(frame: number, fade: boolean): void {
    this.armed = frame;
    this.wantPlaying = true;
    this.node.port.postMessage({ type: "playAt", frame, fade, req: ++this.reqId });
  }

  /** Take a scheduled start back; the unit stays at its first frame. */
  cancelStart(): void {
    if (this.armed === null) return;
    this.armed = null;
    this.wantPlaying = false;
    this.node.port.postMessage({ type: "pause" });
    this.node.port.postMessage({ type: "seek", pos: 0, req: ++this.reqId });
  }

  /** The context frame a start is scheduled for, or null. */
  get armedFrame(): number | null {
    return this.armed;
  }

  /** The user's intent: playing, even while the audio waits for data. */
  get playing(): boolean {
    return this.wantPlaying;
  }

  async play(): Promise<void> {
    this.armed = null;
    this.wantPlaying = true;
    const req: Request = { id: ++this.reqId, perf: performance.now(), kind: "play" };
    this.requests.push(req);
    if (this.ctx.state !== "running") await this.ctx.resume();
    this.node.port.postMessage({ type: "play", req: req.id });
  }

  pause(): void {
    this.armed = null;
    this.wantPlaying = false;
    this.requests = [];
    this.node.port.postMessage({ type: "pause" });
  }

  seek(t: number): void {
    const len = this.frames / this.sr;
    const tt = this.loop ? ((t % len) + len) % len : Math.min(len, Math.max(0, t));
    const id = ++this.reqId;
    if (this.wantPlaying) this.requests.push({ id, perf: performance.now(), kind: "seek" });
    this.node.port.postMessage({ type: "seek", pos: Math.round(tt * this.sr), req: id });
  }

  setGains(gains: number[]): void {
    this.node?.port.postMessage({ type: "gains", gains });
  }

  setMaster(v: number): void {
    if (this.volume) this.volume.gain.setTargetAtTime(v, this.ctx.currentTime, 0.015);
  }

  /** RMS level (dBFS) of the last 4096 frames the mixer produced, before the volume control. */
  level(): number {
    this.analyser.getFloatTimeDomainData(this.scope);
    let e = 0;
    for (let i = 0; i < this.scope.length; i++) e += this.scope[i] * this.scope[i];
    return 10 * Math.log10(e / this.scope.length + 1e-30);
  }

  /** Megabytes of decoded audio the mixer holds (16-bit stereo blocks; silent blocks take nothing). */
  get ringMB(): number {
    return (this.mixer.stored * BLOCK * 4) / 2 ** 20;
  }

  /** Seconds of audio every track has decoded ahead of the playhead (Infinity: everything to the end). */
  get aheadSeconds(): number {
    return this.mixer.ahead < 0 ? Infinity : (this.mixer.ahead * BLOCK) / this.sr;
  }

  decoderStats(): Promise<DecoderStats | null> {
    return new Promise((resolve) => {
      this.statsWaiters.push(resolve);
      this.worker.postMessage({ type: "stats" });
    });
  }

  /** The browser's own count of output underruns (AudioContext.playbackStats), where it has one. */
  playbackStats(): { underrunEvents: number; underrunDuration: number; totalDuration: number } | null {
    const ps = (this.ctx as unknown as { playbackStats?: { underrunEvents: number; underrunDuration: number; totalDuration: number } }).playbackStats;
    return ps ? { underrunEvents: ps.underrunEvents, underrunDuration: ps.underrunDuration, totalDuration: ps.totalDuration } : null;
  }

  /** The unit time that is (or will be) audible at performance time `perfNow` (ms): the AudioContext's output
   * timestamp extrapolated to that moment, mapped through the mixer's anchors. While the mixer waits for data the
   * anchors hold the position still, and so does this clock. */
  read(perfNow: number): ClockReading {
    const ctx = this.ctx;
    let ctxTime = ctx.currentTime;
    if (ctx.state === "running" && typeof ctx.getOutputTimestamp === "function") {
      const ts = ctx.getOutputTimestamp();
      if (ts.contextTime !== undefined && ts.performanceTime !== undefined && ts.performanceTime > 0) {
        ctxTime = ts.contextTime + (perfNow - ts.performanceTime) / 1000;
        if (this.measuring.length) {
          // when did the frames that answered a play or a seek leave the speakers?
          for (const m of this.measuring) {
            const heard = ts.performanceTime + (m.frame / this.sr - ts.contextTime) * 1000;
            (m.kind === "play" ? this.playToSoundMs : this.seekToSoundMs).push(heard - m.perf);
          }
          this.measuring = [];
        }
      }
    }
    const frame = ctxTime * this.sr;
    const a = anchorAt(this.anchors, frame);
    return {
      time: positionAt(this.anchors, frame, this.frames, this.loop) / this.sr,
      playing: !!a?.playing,
      buffering: !!a?.buffering,
      ended: !!a?.ended,
      jump: a?.jump ?? 0,
      contextTime: ctxTime,
      outputLatency: (ctx as AudioContext & { outputLatency?: number }).outputLatency ?? 0,
    };
  }
}
