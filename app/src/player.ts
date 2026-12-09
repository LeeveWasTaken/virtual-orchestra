// One unit of a piece on stage: its audio engine, its views (stage, note view, HUD) and the frame that draws them
// from the audio clock. The app (main.ts) has one player in front and, near the end of a unit that is followed by
// another, a second one prepared behind it; what outlives a unit (the canvas, the volume, the mixer settings of a
// piece) belongs to the app and is handed in.
import type { Application } from "pixi.js";
import { AudioEngine, type ClockReading } from "./audio/engine";
import { Rolling, driftStats, percentile } from "./core/stats";
import { barBeatAt, barStart, barStep, indexAt, isJump, keyAt, slewClock, spanHi, spanLo, stemGain, trackGains, wrap } from "./core/timeline";
import type { Piece } from "./data/types";
import { Hud } from "./ui/hud";
import { NoteView } from "./viz/noteview";
import { StageView } from "./viz/stage";
import type { Textures } from "./viz/textures";

export const TRANSPORT_H = 66;
export const LANE_W = 156;

/** A piece's mixer settings: they stay when the next movement begins and start afresh with another piece. */
export interface MixState {
  piece: string;
  intensity: number;
  mute: boolean[];
  solo: boolean[];
  zoom: number;
}

export function newMix(piece: Piece): MixState {
  const n = piece.tracks.length;
  return { piece: piece.id, intensity: 1, mute: new Array<boolean>(n).fill(false), solo: new Array<boolean>(n).fill(false), zoom: 16 };
}

/** What the app shares with every player. */
export interface Shared {
  app: Application;
  tex: Textures;
  root: HTMLElement;
  volume: number;
  debug: boolean;
  scene: string | null; // the address's ?scene=: a room for every piece, whatever it names
}

export interface PlayerActions {
  togglePlay(): void;
  openLibrary(): void;
  openUnit(index: number): void;
  setVolume(v: number): void;
  toggleDebug(): void;
}

export class Player {
  readonly engine: AudioEngine;
  readonly hud: Hud;
  readonly stage: StageView;
  readonly notes: NoteView;
  ready = false; // the first blocks of every track are decoded
  failed: string | null = null;
  disposed = false;
  /** The clock as the last frame read it. */
  reading: ClockReading = { time: 0, playing: false, buffering: false, ended: false, jump: 0, contextTime: 0, outputLatency: 0 };
  visT = 0;
  jumps = 0;
  onsetFrames = 0; // frames in which onsets could fire (playing, no jump)
  private gains: number[];
  private mixRev = 0; // counts changes of mute, solo and intensity (the HUD redraws its buttons when it moves)
  private drift = new Rolling(1200);
  private jitter = new Rolling(1200);
  private recent = new Float64Array(30);
  private recentSum = 0;
  private recentAt = 0;
  private recentN = 0;
  private prevT = 0;
  private prevRaw = NaN;
  private lastJump = 0;
  private lift = 0;
  private clock = 0;
  private visible = false;
  private active: number[] = [];
  private stmtTracks = new Set<number>();
  private headTracks = new Set<number>();

  constructor(readonly piece: Piece, private shared: Shared, readonly mix: MixState, act: PlayerActions) {
    this.gains = new Array<number>(piece.tracks.length).fill(1);
    this.engine = new AudioEngine(piece);
    this.hud = new Hud(shared.root, piece, {
      togglePlay: act.togglePlay,
      seek: (t) => this.seek(t),
      setIntensity: (v) => {
        this.mix.intensity = v;
        this.pushGains();
      },
      setVolume: act.setVolume,
      toggleMute: (i) => {
        this.mix.mute[i] = !this.mix.mute[i];
        this.pushGains();
      },
      toggleSolo: (i) => {
        this.mix.solo[i] = !this.mix.solo[i];
        this.pushGains();
      },
      setZoom: (s) => this.setZoom(s),
      toggleDebug: act.toggleDebug,
      openLibrary: act.openLibrary,
      openUnit: act.openUnit,
    });
    this.hud.setVolume(shared.volume);
    this.stage = new StageView(piece, shared.tex, shared.scene ?? piece.scene);
    this.notes = new NoteView(piece, shared.tex);
    shared.app.stage.addChild(this.stage.container, this.notes.container);
    this.setVisible(false);
    this.layout();
  }

  /** Start the engine: resolves when the first blocks of every track are decoded. */
  async load(onProgress: (loaded: number, total: number, label: string) => void): Promise<void> {
    try {
      await this.engine.load((p) => onProgress(p.loaded, p.total, p.label));
    } catch (e) {
      this.failed = String((e as Error)?.message ?? e);
      throw e;
    }
    if (this.disposed) return;
    this.pushGains();
    this.engine.setMaster(this.shared.volume * this.shared.volume);
    this.ready = true;
  }

  /** In front (drawn, its HUD on the page) or waiting behind the unit that plays. */
  setVisible(on: boolean): void {
    this.visible = on;
    this.stage.container.visible = on;
    this.notes.container.visible = on;
    this.hud.setVisible(on);
  }

  layout(): void {
    const { app } = this.shared;
    const w = app.screen.width;
    const h = app.screen.height;
    const avail = h - TRANSPORT_H;
    const stageH = Math.round(avail * 0.6);
    this.stage.layout(w, stageH);
    this.notes.layout(LANE_W, stageH, w - LANE_W, avail - stageH);
    this.notes.setZoom(this.mix.zoom);
    const lr = this.notes.laneRect(0);
    this.hud.layoutLanes(stageH, lr.h, lr.y - stageH, LANE_W);
  }

  dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    this.engine.dispose();
    this.hud.dispose();
    this.stage.destroy();
    this.notes.destroy();
  }

  // ------------------------------------------------------------------------------------------ controls
  pushGains(): void {
    const d = this.piece;
    const sg = d.stems.map((s) => stemGain(this.mix.intensity, s.fade));
    this.gains = trackGains(d.stemIndex, sg, this.mix.mute, this.mix.solo);
    this.engine.setGains(this.gains);
    this.mixRev++;
  }

  seek(t: number): void {
    const L = this.piece.length;
    this.engine.seek(this.piece.loop ? wrap(t, L) : Math.min(L, Math.max(0, t)));
  }

  setZoom(seconds: number): void {
    this.mix.zoom = seconds;
    this.notes.setZoom(seconds);
  }

  /** Zoom by a factor around the current view (the wheel, + and -). */
  zoomBy(factor: number): void {
    this.setZoom(Math.min(this.notes.maxSeconds, Math.max(3, this.mix.zoom * factor)));
  }

  barStep(dir: 1 | -1): void {
    this.seek(barStep(this.piece.time, this.visT, dir, this.piece.loop, dir < 0 && this.engine.playing ? 2 : 1));
  }

  setVolume(v: number): void {
    this.engine.setMaster(v * v);
    this.hud.setVolume(v);
  }

  /** Seconds of the unit left to play. */
  get remaining(): number {
    return this.piece.length - this.reading.time;
  }

  /** Ask the audio clock where the unit is, without drawing anything (a page that is hidden gets no frames). */
  readClock(now: number): void {
    this.reading = this.engine.read(now);
  }

  // ------------------------------------------------------------------------------------------ the frame
  /** One frame: everything follows the audio clock. `now` is performance.now(), `dtMs` the time since the frame
   * before. */
  tick(now: number, dtMs: number): void {
    const d = this.piece;
    const L = d.length;
    const loop = d.loop;
    const engine = this.engine;
    const dt = dtMs / 1000;
    this.clock += dt;
    // what will be audible when this frame reaches the screen (about one refresh from now: the mean of the last
    // 30 frame intervals, kept as a running sum so a frame allocates nothing for it)
    this.recentSum += dtMs - this.recent[this.recentAt];
    this.recent[this.recentAt] = dtMs;
    this.recentAt = (this.recentAt + 1) % this.recent.length;
    this.recentN = Math.min(this.recent.length, this.recentN + 1);
    const lead = Math.min(34, this.recentSum / this.recentN || 16.7);
    const r = engine.read(now + lead);
    this.reading = r;
    // while the audio waits for data its anchors hold the position, so the prediction stands still with it
    const predicted = r.playing ? this.visT + dt : this.visT;
    this.visT = slewClock(this.visT, predicted, r.time, L, loop);
    if (r.playing) {
      let dv = this.visT - r.time;
      if (loop) {
        if (dv > L / 2) dv -= L;
        if (dv < -L / 2) dv += L;
      }
      this.drift.push(dv * 1000);
      if (Number.isFinite(this.prevRaw)) {
        let dr = r.time - this.prevRaw - dt;
        if (loop && dr < -L / 2) dr += L;
        if (Math.abs(dr) < 0.1) this.jitter.push(dr * 1000);
      }
      this.prevRaw = r.time;
    } else this.prevRaw = NaN;
    if (!this.visible) return;
    const t = this.visT;
    const prevT = this.prevT;
    // a seek (the mixer counts them in its anchors) or any other leap of the clock: this frame fires no onsets
    const jump = r.jump !== this.lastJump || isJump(prevT, t, dt, L, loop);
    this.lastJump = r.jump;
    if (jump) this.jumps++;
    else if (r.playing) this.onsetFrames++;

    // musical context
    const sec = indexAt(d.sections, t);
    const ch = indexAt(d.harmony, t);
    const key = keyAt(d.keys, t);
    const bb = barBeatAt(d.time, t);
    const liftTarget = key >= 0 && d.keys[key].lift ? 1 : 0;
    this.lift += (liftTarget - this.lift) * Math.min(1, dt * 2.5);
    const active = this.active;
    const stmtTracks = this.stmtTracks;
    const headTracks = this.headTracks;
    active.length = 0;
    stmtTracks.clear();
    headTracks.clear();
    let banner = -1;
    let linger = -1;
    // the motifs around now (they are sorted by start): active ones, and one that ended a moment ago
    for (let i = spanLo(d.spans.motifs, t - 1.2), m1 = spanHi(d.spans.motifs, t); i < m1; i++) {
      const c = d.motifs[i];
      if (t >= c.start && t < c.end) {
        active.push(i);
        for (const ti of c.lanes) (c.kind === "statement" ? stmtTracks : headTracks).add(ti);
        if (banner < 0 || (c.kind === "statement" && d.motifs[banner].kind !== "statement")) banner = i;
      } else if (t >= c.end && t < c.end + 1.2) linger = i; // its banner stays up a moment, so it can be read
    }
    if (banner < 0) banner = linger;
    const masterDb = d.overview.db;
    let masterLevel = 0;
    if (masterDb.length) {
      const mi = loop ? wrap(t * d.overview.hz, masterDb.length) : Math.min(masterDb.length - 1, Math.max(0, t * d.overview.hz));
      const i0 = Math.floor(mi);
      const m0db = masterDb[i0];
      const m1db = masterDb[loop ? (i0 + 1) % masterDb.length : Math.min(masterDb.length - 1, i0 + 1)];
      masterLevel = Math.min(1, Math.max(0, (m0db + (m1db - m0db) * (mi - i0) + 40) / 30));
    }

    this.stage.update({ t, prevT, dt, clock: this.clock, playing: r.playing, jump, section: sec, gains: this.gains, statementTracks: stmtTracks, headTracks, masterLevel, lift: this.lift });
    this.notes.update({ t, gains: this.gains, activeMotifs: active });
    this.hud.update({
      t, playing: engine.playing, buffering: r.buffering, bar: bb.bar, beat: bb.beat, beats: bb.beats, beatFrac: bb.beatFrac, section: sec, chord: ch, key,
      banner, intensity: this.mix.intensity, mute: this.mix.mute, solo: this.mix.solo, mixRev: this.mixRev, zoom: this.notes.visibleSeconds,
    });
    this.prevT = t;
  }

  // ------------------------------------------------------------------------------------------ measurements
  resetStats(): void {
    this.drift.clear();
    this.jitter.clear();
  }

  stats() {
    const engine = this.engine;
    const ds = driftStats(this.drift.values());
    const js = this.jitter.values();
    const m = engine.mixer;
    const piece = this.piece;
    return {
      driftMeanAbsMs: ds.meanAbsMs, driftP95AbsMs: ds.p95AbsMs, driftMaxAbsMs: ds.maxAbsMs, driftSamples: ds.samples,
      clockJitterP95Ms: percentile(Array.from(js, Math.abs), 95),
      tickChecks: engine.tickChecks, tickWorstFrames: engine.tickWorstFrames,
      outputLatencyMs: engine.read(performance.now()).outputLatency * 1000,
      baseLatencyMs: (engine.ctx.baseLatency ?? 0) * 1000,
      sampleRate: engine.sr, readyMs: engine.readyMs, ringMB: engine.ringMB, aheadS: engine.aheadSeconds,
      playToSoundMs: engine.playToSoundMs.slice(), seekToSoundMs: engine.seekToSoundMs.slice(),
      stalls: engine.stalls, underruns: m.underruns, hardCuts: m.hardCuts, ringMisses: m.misses, softSeeks: m.softSeeks, hardSeeks: m.hardSeeks,
      staleChunks: m.stale, chunkGaps: m.gaps, mixerState: m.state, playbackStats: engine.playbackStats(),
      jumps: this.jumps, onsetFrames: this.onsetFrames, notes: piece.notes.length, tracks: piece.tracks.length, tiles: this.notes.tileCount,
      particles: this.stage.particleCount, zoom: this.notes.visibleSeconds, t: this.visT, length: piece.length, loop: piece.loop,
      streamMB: piece.stream.bytes / 2 ** 20, unit: piece.unitIndex, units: piece.units, scene: this.stage.sceneId,
      armedFrame: engine.armedFrame, startFrame: engine.startFrame, endFrame: engine.lastEndFrame,
    };
  }

  barStart(bar: number): number {
    return barStart(this.piece.time, bar);
  }
}
