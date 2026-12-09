// The stage: the orchestra seen from the front, in the room the piece names (scenes.ts: the Drowned Nave, the
// Concert Hall, a studio). Every track sits where the mix places it (seat x from pan, depth from the hall send,
// height for an organ, choir risers and a bell tower) and is drawn from its visual kind (kinds.ts): a group of
// players that light up with the music (flashes for short notes, a glow that follows the expression for held ones,
// a shimmer for tremolo and rolls, a decaying ring for struck bells), kettles, drums, a piano, an organ façade
// whose pipes light by pitch, a bell that swings.
import { Container, Graphics, Sprite, Text } from "pixi.js";
import { activeLo, dynamicMark, envelopeAt, loudness01, noteIntensity, onsetRanges, startedHi } from "../core/timeline";
import type { Note, Piece, Track } from "../data/types";
import { type Burst, type SeatPlan, type Structures, type Tone, emptyBurst, onsetBurst, seatPlan, structures } from "./kinds";
import { Particles } from "./particles";
import { type Scene, type SceneKit, makeScene, q64 } from "./scenes";
import { PALETTE, type Textures, hex } from "./textures";

export interface StageFrame {
  t: number; // unit time now
  prevT: number; // unit time at the previous frame
  jump: boolean; // the time jumped since the previous frame (a seek): no onsets are fired, old particles go
  section: number; // the section now (index), or -1
  dt: number; // real seconds since the previous frame
  clock: number; // real seconds since start (for flicker and drift of the scenery)
  playing: boolean;
  gains: number[]; // audible gain per track (mute, solo, intensity)
  statementTracks: Set<number>; // tracks playing an active leitmotif statement
  headTracks: Set<number>; // tracks playing an active head cell
  masterLevel: number; // 0..1, the master's loudness now
  lift: number; // 0..1, how much a marked key change is in force (such as Lemon Street's lift to G major at 2:27)
}

interface Player {
  s: Sprite; // the light
  x: number;
  y: number;
  phase: number;
  size: number;
}

interface SeatViz {
  track: Track;
  index: number;
  plan: SeatPlan;
  colour: number;
  sx: number;
  sy: number;
  scale: number;
  pool: Sprite; // light on the water under the section
  halo: Sprite; // glow around the section
  players: Player[];
  label: Text;
  motifRing: Sprite;
  extra: Graphics | null; // drums, figures and other shapes, drawn once
  act: number; // smoothed activity
  ring: number; // smoothed brightness of the motif ring
  lastDyn: string;
  gold: boolean; // the label is gold (its section plays a statement)
}

interface Pipe {
  s: Sprite;
  glow: Sprite;
  pedal: boolean;
  lo: number;
  hi: number;
  level: number;
  want: number; // this frame's target level
}

const ORGAN_PIPES = 25;
const PEDAL_PIPES = 5; // per tower

export class StageView {
  readonly container = new Container();
  // Each layer is a render group, drawn from its own buffers: the scenery (thousands of vertices that never
  // change) is uploaded to the GPU once, and a frame in which the players' lights change uploads only theirs.
  private bg = new Container({ isRenderGroup: true });
  private atmosphere = new Container({ isRenderGroup: true });
  private seatLayer = new Container({ isRenderGroup: true });
  private labelLayer = new Container({ isRenderGroup: true });
  private particles: Particles;
  private seats: SeatViz[] = [];
  private pipes: Pipe[] = [];
  private bell: { g: Graphics; x: number; y: number; size: number; swing: number; vel: number } | null = null;
  private cx = 0;
  private horizon = 0;
  private front = 0;
  private xs = 1;
  private ys = 1;
  private readonly D = 1.0;
  private ranges = new Int32Array(4);
  private scene: Scene;
  private st: Structures;
  private plans: SeatPlan[];
  private burst: Burst = emptyBurst();

  /** `scene` overrides the room the piece names (the address's ?scene=). */
  constructor(private piece: Piece, private tex: Textures, scene: string = piece.scene) {
    this.particles = new Particles(tex);
    this.container.addChild(this.bg, this.atmosphere, this.seatLayer, this.particles.container, this.labelLayer);
    this.scene = makeScene(scene);
    this.st = structures(piece.tracks);
    // chimes hang behind a tower's windows; where the bell has only a frame they stand at their own seat
    if (this.st.tower && this.scene.style.belfry !== "tower") this.st.tower.chimes = null;
    this.plans = piece.tracks.map((_, i) => seatPlan(piece.tracks, i, this.st));
  }

  get sceneId(): string {
    return this.scene.id;
  }

  /** Free everything the stage made (when another piece or unit takes its place). */
  destroy(): void {
    // (context: a Graphics keeps what was drawn into it, and Pixi its vertices, until its context is destroyed)
    this.container.destroy({ children: true, context: true });
    this.scene.dispose();
    this.seats = [];
    this.pipes = [];
    this.bell = null;
  }

  /** world (x left/right, y up, z into the stage) -> screen */
  project(x: number, y: number, z: number): { sx: number; sy: number; s: number } {
    const s = 1 / (1 + z * this.D);
    const floorY = this.horizon + (this.front - this.horizon) * s;
    return { sx: this.cx + x * this.xs * s, sy: floorY - y * this.ys * s, s };
  }

  layout(w: number, h: number): void {
    this.cx = w / 2;
    this.horizon = h * 0.3;
    this.front = h * 0.92;
    this.xs = Math.min(w * 0.82, h * 2.5);
    this.ys = h * 0.7;
    for (const c of [this.bg, this.atmosphere, this.seatLayer, this.labelLayer]) {
      for (const ch of c.removeChildren()) ch.destroy();
    }
    this.particles.clear();
    this.seats = [];
    this.pipes = [];
    this.bell = null;
    this.scene.dispose();
    const kit: SceneKit = {
      tex: this.tex, bg: this.bg, atmosphere: this.atmosphere, w, h, horizon: this.horizon, front: this.front,
      project: (x, y, z) => this.project(x, y, z),
    };
    // the room, then what stands in it (organ, bell), then the room's lights over them, then the players
    this.scene.backdrop(kit);
    this.buildOrgan();
    this.buildTower();
    this.scene.lights(kit);
    this.buildSeats();
  }

  // ---------------------------------------------------------------------------------------------- organ and bell
  private buildOrgan(): void {
    const o = this.st.organ;
    if (!o) return;
    const tracks = this.piece.tracks;
    const style = this.scene.style;
    const anchor = tracks[o.anchor];
    const seat = anchor.seat;
    const z = seat.z + 0.32;
    const y0 = 0.36; // the impost the pipes stand on
    const base = this.project(0, y0, z);
    const span = 0.62; // half-width of the façade in world x
    const tint = hex(anchor.colour);
    const g = new Graphics();
    // the case: a dark impost with a lit edge, and a gallery front below it
    const l = this.project(-span - 0.2, y0, z);
    const r = this.project(span + 0.2, y0, z);
    const lb = this.project(-span - 0.2, y0 - 0.12, z);
    g.rect(l.sx, base.sy, r.sx - l.sx, lb.sy - base.sy).fill({ color: style.caseDark });
    g.rect(l.sx, base.sy, r.sx - l.sx, Math.max(2, 5 * base.s)).fill({ color: style.caseLit }).stroke({ width: 1, color: style.edge, alpha: 0.3 });
    for (let k = 0; k <= 16; k++) {
      // gallery tracery: small pointed arches
      const x0 = l.sx + ((r.sx - l.sx) * k) / 16;
      const x1 = l.sx + ((r.sx - l.sx) * (k + 1)) / 16;
      if (k === 16) break;
      const top = base.sy + 9 * base.s;
      const bot = lb.sy - 4 * base.s;
      g.moveTo(x0 + 3, bot).lineTo(x0 + 3, top + (x1 - x0) * 0.4).quadraticCurveTo(x0 + 3, top, (x0 + x1) / 2, top)
        .quadraticCurveTo(x1 - 3, top, x1 - 3, top + (x1 - x0) * 0.4).lineTo(x1 - 3, bot).stroke({ width: 1, color: style.edge, alpha: 0.12 });
    }
    this.bg.addChild(g);
    // the manuals' range (all of them together), and the pedal's
    const oRange = o.manuals.length
      ? [Math.min(...o.manuals.map((i) => tracks[i].pitchRange[0])), Math.max(...o.manuals.map((i) => tracks[i].pitchRange[1]))]
      : [36, 96];
    const pRange = o.pedal !== null ? tracks[o.pedal].pitchRange : [24, 55];
    const add = (x: number, height: number, width: number, pedalPipe: boolean, lo: number, hi: number) => {
      const b = this.project(x, y0, z);
      const t = this.project(x, y0 + height, z);
      const pw = Math.max(3, width * this.xs * b.s);
      const foot = Math.min((b.sy - t.sy) * 0.22, pw * 2.2);
      const mouthY = b.sy - foot;
      const body = new Graphics();
      // conical foot, cylindrical body with a lit left edge and a dark right edge, the mouth
      body.poly([b.sx - pw * 0.12, b.sy, b.sx + pw * 0.12, b.sy, b.sx + pw / 2, mouthY, b.sx - pw / 2, mouthY]).fill({ color: style.pipeFoot });
      body.roundRect(b.sx - pw / 2, t.sy, pw, mouthY - t.sy, Math.min(pw / 2, 3)).fill({ color: style.pipeBody });
      body.rect(b.sx - pw / 2 + pw * 0.12, t.sy + 2, pw * 0.18, mouthY - t.sy - 4).fill({ color: style.pipeShine, alpha: 0.22 });
      body.rect(b.sx + pw / 2 - pw * 0.22, t.sy + 2, pw * 0.22, mouthY - t.sy - 4).fill({ color: style.pipeShade, alpha: 0.45 });
      body.poly([b.sx - pw * 0.32, mouthY + 1, b.sx + pw * 0.32, mouthY + 1, b.sx + pw * 0.22, mouthY - pw * 0.55, b.sx - pw * 0.22, mouthY - pw * 0.55])
        .fill({ color: style.pipeMouth });
      body.ellipse(b.sx, t.sy + 1, pw / 2, Math.max(1, pw * 0.15)).fill({ color: style.pipeTop }).stroke({ width: 1, color: style.edge, alpha: 0.35 });
      this.bg.addChild(body);
      const sp = new Sprite(this.tex.white);
      sp.anchor.set(0.5, 1);
      sp.position.set(b.sx, mouthY);
      sp.width = pw * 0.86;
      sp.height = mouthY - t.sy;
      sp.tint = tint;
      sp.alpha = 0;
      sp.blendMode = "add";
      const glowS = new Sprite(this.tex.glow);
      glowS.anchor.set(0.5);
      glowS.position.set(b.sx, (mouthY + t.sy) / 2);
      glowS.scale.set((pw * 6) / 256, ((mouthY - t.sy) * 1.7) / 256);
      glowS.tint = tint;
      glowS.alpha = 0;
      glowS.blendMode = "add";
      this.atmosphere.addChild(glowS, sp);
      this.pipes.push({ s: sp, glow: glowS, pedal: pedalPipe, lo, hi, level: 0, want: 0 });
    };
    // manual pipes: a V-shaped flat, low notes in the tall pipes at both ends, high notes in the middle. Pipes come
    // in mirrored pairs, so the range is split into (pipes + 1) / 2 slices.
    const slices = (ORGAN_PIPES + 1) / 2;
    const step = (oRange[1] - oRange[0] + 1) / slices;
    for (let k = 0; k < ORGAN_PIPES; k++) {
      const u = k / (ORGAN_PIPES - 1);
      const x = -span * 0.8 + u * span * 1.6;
      const rank = Math.abs(u - 0.5) * 2; // 0 centre .. 1 ends
      const height = 0.14 + 0.26 * rank;
      const slice = Math.round((1 - rank) * (slices - 1));
      const lo = oRange[0] - 0.5 + slice * step;
      add(x, height, 0.03, false, lo, lo + step);
    }
    // pedal towers: the biggest pipes, outside the flat
    const pstep = (pRange[1] - pRange[0] + 1) / PEDAL_PIPES;
    for (const side of [-1, 1]) {
      for (let k = 0; k < PEDAL_PIPES; k++) {
        const x = side * (span * 0.9 + k * 0.05);
        const height = 0.56 - k * 0.04;
        const lo = pRange[0] - 0.5 + k * pstep;
        add(x, height, 0.042, true, lo, lo + pstep);
      }
    }
  }

  /** The bell of the first tower-bell track: in a gothic tower (with windows for the chimes below it), or, in a
   * room without one, hanging in a plain frame. */
  private buildTower(): void {
    const tw = this.st.tower;
    if (!tw) return;
    const tracks = this.piece.tracks;
    const style = this.scene.style;
    const seat = tracks[tw.bell].seat;
    const z = seat.z + 0.05;
    const x = seat.x;
    const g = new Graphics();
    const b = this.project(x, 0, z);
    const top = this.project(x, seat.y + 0.32, z);
    const half = 0.11;
    const l = this.project(x - half, 0, z);
    const r = this.project(x + half, 0, z);
    const tw0 = r.sx - l.sx;
    const bell = this.project(x, seat.y, z);
    const aw = tw0 * 0.62;
    const ah = tw0 * 0.95;
    if (style.belfry === "tower") {
      // the tower: a dark shaft with a pointed roof and an open belfry arch where the bell hangs
      g.rect(l.sx, top.sy, tw0, b.sy - top.sy).fill({ color: style.towerFill }).stroke({ width: 1, color: style.edge, alpha: 0.2 });
      g.poly([l.sx - tw0 * 0.08, top.sy, r.sx + tw0 * 0.08, top.sy, (l.sx + r.sx) / 2, top.sy - tw0 * 1.3]).fill({ color: style.towerFill })
        .stroke({ width: 1, color: style.edge, alpha: 0.25 });
      g.moveTo(bell.sx - aw / 2, bell.sy + ah * 0.45).lineTo(bell.sx - aw / 2, bell.sy - ah * 0.2)
        .quadraticCurveTo(bell.sx - aw / 2, bell.sy - ah * 0.62, bell.sx, bell.sy - ah * 0.7)
        .quadraticCurveTo(bell.sx + aw / 2, bell.sy - ah * 0.62, bell.sx + aw / 2, bell.sy - ah * 0.2)
        .lineTo(bell.sx + aw / 2, bell.sy + ah * 0.45).closePath().fill({ color: style.towerArch }).stroke({ width: 1, color: style.edge, alpha: 0.35 });
      // lower windows (the chimes hang behind them)
      if (tw.chimes !== null) {
        const tb = this.project(x, tracks[tw.chimes].seat.y, z);
        g.roundRect(tb.sx - aw * 0.42, tb.sy - ah * 0.45, aw * 0.84, ah * 0.75, aw * 0.4).fill({ color: style.towerWindow })
          .stroke({ width: 1, color: style.edge, alpha: 0.25 });
      }
    } else {
      // a frame: two posts on the floor and a beam the bell hangs from
      const beamY = bell.sy - ah * 0.72;
      const post = Math.max(2, tw0 * 0.07);
      for (const side of [-1, 1]) {
        g.rect(bell.sx + side * aw * 0.62 - post / 2, beamY, post, b.sy - beamY).fill({ color: style.towerFill }).stroke({ width: 1, color: style.edge, alpha: 0.35 });
      }
      g.rect(bell.sx - aw * 0.74, beamY - post, aw * 1.48, post * 1.4).fill({ color: style.towerArch }).stroke({ width: 1, color: style.edge, alpha: 0.5 });
    }
    this.bg.addChild(g);
    const bellG = new Graphics();
    const size = aw * 0.38;
    // a bell silhouette drawn around (0, 0) = the pivot at its crown
    bellG.moveTo(-size * 0.18, 0).quadraticCurveTo(-size * 0.42, size * 0.1, -size * 0.45, size * 0.7)
      .quadraticCurveTo(-size * 0.5, size * 0.95, -size * 0.7, size * 1.05).lineTo(size * 0.7, size * 1.05)
      .quadraticCurveTo(size * 0.5, size * 0.95, size * 0.45, size * 0.7).quadraticCurveTo(size * 0.42, size * 0.1, size * 0.18, 0)
      .closePath().fill({ color: 0x3a2f22 }).stroke({ width: 1.2, color: PALETTE.gold, alpha: 0.6 });
    bellG.position.set(bell.sx, bell.sy - size * 0.6);
    this.atmosphere.addChild(bellG);
    this.bell = { g: bellG, x: bell.sx, y: bell.sy, size, swing: 0, vel: 0 };
  }

  // ---------------------------------------------------------------------------------------------- seats
  private buildSeats(): void {
    const tracks = this.piece.tracks;
    const style = this.scene.style;
    const order = tracks.map((t, i) => ({ t, i })).sort((a, b) => b.t.seat.z - a.t.seat.z); // back to front
    for (const { t, i } of order) {
      const plan = this.plans[i];
      const p = this.project(t.seat.x, t.seat.y, t.seat.z);
      const colour = hex(t.colour);
      const pool = new Sprite(this.tex.glow);
      pool.anchor.set(0.5);
      const floor = this.project(t.seat.x, Math.min(0, t.seat.y), t.seat.z);
      pool.position.set(floor.sx, floor.sy);
      const spread = (0.05 + Math.sqrt(t.players) * 0.022) * this.xs * p.s;
      pool.scale.set((spread * 4) / 256, (spread * 1.1) / 256);
      pool.tint = colour;
      pool.alpha = 0;
      pool.blendMode = "add";
      const halo = new Sprite(this.tex.glow);
      halo.anchor.set(0.5);
      halo.position.set(p.sx, p.sy - 6 * p.s);
      halo.scale.set((spread * 2.8) / 256);
      halo.tint = colour;
      halo.alpha = 0;
      halo.blendMode = "add";
      const motifRing = new Sprite(this.tex.ring);
      motifRing.anchor.set(0.5);
      motifRing.position.set(floor.sx, floor.sy);
      motifRing.scale.set((spread * 1.7) / 256, (spread * 0.5) / 256);
      motifRing.tint = PALETTE.gold;
      motifRing.alpha = 0;
      motifRing.blendMode = "add";
      this.seatLayer.addChild(pool, motifRing, halo);
      const extra = this.drawFigure(t, plan, p.sx, p.sy, p.s);
      if (extra) this.seatLayer.addChild(extra);
      const players = this.makePlayers(t, plan, colour);
      const label = new Text({
        text: t.short,
        style: { fontFamily: "Inter, sans-serif", fontSize: Math.round(10 + 3 * Math.min(1, p.s)), fill: style.label, fontWeight: "500", letterSpacing: 0.4, padding: 4 },
        resolution: Math.min(2, window.devicePixelRatio || 1),
      });
      label.anchor.set(0.5, 0);
      const labelY = plan.labelUnder ? p.sy + 8 : Math.max(floor.sy, p.sy) + 6 + 6 * p.s;
      label.position.set(p.sx, labelY);
      label.alpha = 0.5;
      this.labelLayer.addChild(label);
      this.seats[i] = { track: t, index: i, plan, colour, sx: p.sx, sy: p.sy, scale: p.s, pool, halo, players, label, motifRing, extra, act: 0, ring: 0, lastDyn: "", gold: false };
    }
    this.separateLabels();
  }

  /** Move labels apart so none overlaps another (room is kept for a dynamic mark such as " fff"). */
  private separateLabels(): void {
    const placed: { x0: number; x1: number; y0: number; y1: number }[] = [];
    const seats = this.seats.filter(Boolean).sort((a, b) => a.label.y - b.label.y || a.label.x - b.label.x);
    for (const seat of seats) {
      const lb = seat.label;
      const w = lb.width + 26;
      const h = lb.height;
      let y = lb.y;
      for (let tries = 0; tries < 6; tries++) {
        const hit = placed.find((b) => lb.x - w / 2 < b.x1 && lb.x + w / 2 > b.x0 && y < b.y1 && y + h > b.y0);
        if (!hit) break;
        y = hit.y1 + 1;
      }
      lb.y = y;
      placed.push({ x0: lb.x - w / 2, x1: lb.x + w / 2, y0: y, y1: y + h });
    }
  }

  /** Players laid out on the floor around the seat, in rows facing the conductor (front centre); a choir stands on
   * risers, each singer a hooded figure whose face is the light. */
  private makePlayers(t: Track, plan: SeatPlan, colour: number): Player[] {
    const out: Player[] = [];
    const n = t.players;
    if (plan.lights === "none") return out;
    const choir = plan.lights === "risers";
    const cols = choir ? 8 : Math.max(1, Math.ceil(Math.sqrt(n * 2.2)));
    const rows = Math.ceil(n / cols);
    const ang = Math.atan2(t.seat.x, t.seat.z + 0.35);
    const ca = Math.cos(ang);
    const sa = Math.sin(ang);
    const dx = choir ? 0.075 : 0.042;
    const dz = choir ? 0.06 : 0.05;
    const figures = new Graphics();
    if (choir) this.seatLayer.addChild(figures);
    for (let k = 0; k < n; k++) {
      const r = Math.floor(k / cols);
      const c = k % cols;
      const inRow = Math.min(cols, n - r * cols);
      const lx = (c - (inRow - 1) / 2) * dx;
      const lz = (r - (rows - 1) / 2) * dz;
      const wx = t.seat.x + lx * ca + lz * sa;
      const wz = t.seat.z - lx * sa + lz * ca;
      const wy = t.seat.y + (choir ? r * 0.06 : 0) + plan.hover;
      const p = this.project(wx, wy, wz);
      if (choir) {
        // a hooded singer: the light is the face
        const hw = 5.5 * p.s;
        const hh = 15 * p.s;
        figures.moveTo(p.sx - hw, p.sy + hh * 0.75).lineTo(p.sx - hw, p.sy - hh * 0.05)
          .quadraticCurveTo(p.sx - hw, p.sy - hh * 0.45, p.sx, p.sy - hh * 0.5)
          .quadraticCurveTo(p.sx + hw, p.sy - hh * 0.45, p.sx + hw, p.sy - hh * 0.05).lineTo(p.sx + hw, p.sy + hh * 0.75)
          .closePath().fill({ color: this.scene.style.hood }).stroke({ width: 1, color: colour, alpha: 0.22 });
      }
      const s = new Sprite(this.tex.core);
      s.anchor.set(0.5);
      const size = (choir ? 9 : 11) * p.s * (t.players === 1 ? 1.8 : 1);
      s.scale.set(size / 64);
      s.position.set(p.sx, p.sy);
      s.tint = colour;
      s.alpha = 0.2;
      s.blendMode = "add";
      this.seatLayer.addChild(s);
      out.push({ s, x: p.sx, y: p.sy, phase: (k * 2.399) % (Math.PI * 2), size: size / 64 });
    }
    if (!choir) figures.destroy();
    return out;
  }

  /** Shapes for the instruments that read better as objects, drawn once at the seat. */
  private drawFigure(t: Track, plan: SeatPlan, x: number, y: number, s: number): Graphics | null {
    if (!plan.figure) return null;
    const g = new Graphics();
    const rim = hex(t.colour);
    const style = this.scene.style;
    switch (plan.figure) {
      case "kettles": {
        const n = plan.count;
        for (let k = 0; k < n; k++) {
          const off = k - (n - 1) / 2;
          const kx = x + off * 15 * s;
          const r = (8 - Math.abs(off)) * s;
          g.ellipse(kx, y + 2 * s, r * 1.05, r * 0.45).fill({ color: 0x2b1d14 }).stroke({ width: 1, color: rim, alpha: 0.5 });
        }
        break;
      }
      case "drums": {
        const n = plan.count;
        for (let k = 0; k < n; k++) {
          const off = k - (n - 1) / 2;
          const kx = x + off * 20 * s;
          const r = (Math.abs(off) < 0.5 ? 11 : 8) * s; // the big drum in the middle
          g.ellipse(kx, y - r * 0.6, r * 0.9, r).fill({ color: 0x1e1410 }).stroke({ width: 1.2, color: rim, alpha: 0.55 });
        }
        break;
      }
      case "cymbals":
        g.circle(x + 12 * s, y - 16 * s, 11 * s).fill({ color: 0x2a2416, alpha: 0.9 }).stroke({ width: 1, color: rim, alpha: 0.5 }); // the gong
        g.ellipse(x - 10 * s, y - 6 * s, 8 * s, 2.5 * s).fill({ color: 0x3a3120 }).stroke({ width: 1, color: rim, alpha: 0.5 });
        break;
      case "risers":
        for (let r = 0; r < 3; r++) {
          const p0 = this.project(t.seat.x - 0.32, t.seat.y + r * 0.06 - 0.03, t.seat.z + (r - 1) * 0.06);
          const p1 = this.project(t.seat.x + 0.32, t.seat.y + r * 0.06 - 0.03, t.seat.z + (r - 1) * 0.06);
          g.rect(p0.sx, p0.sy, p1.sx - p0.sx, 3 * s).fill({ color: style.riser }).stroke({ width: 1, color: style.edge, alpha: 0.12 });
        }
        break;
      case "piano":
        g.moveTo(x - 12 * s, y).lineTo(x + 12 * s, y).quadraticCurveTo(x + 16 * s, y - 9 * s, x + 4 * s, y - 12 * s)
          .lineTo(x - 12 * s, y - 6 * s).closePath().fill({ color: 0x0a0d12 }).stroke({ width: 1, color: rim, alpha: 0.45 });
        break;
      case "harp":
        // the column, the curved neck, the soundboard, and a few strings between neck and board
        g.moveTo(x - 9 * s, y).lineTo(x - 9 * s, y - 30 * s).quadraticCurveTo(x + 1 * s, y - 36 * s, x + 10 * s, y - 24 * s)
          .lineTo(x - 6 * s, y).closePath().fill({ color: 0x14100a, alpha: 0.85 }).stroke({ width: 1.2, color: rim, alpha: 0.55 });
        for (let k = 1; k <= 5; k++) {
          const u = k / 6;
          const sx = x - 9 * s + u * 17 * s;
          g.moveTo(sx, y - (31 - 7 * u * u) * s).lineTo(sx, y - Math.max(0, (u * 17 - 3) / 16) * 24 * s).stroke({ width: 1, color: rim, alpha: 0.3 });
        }
        break;
      case "mallets": {
        // bars from low (long, left) to high (short, right) on a frame
        const n = plan.count;
        const bw = 4.2 * s;
        for (let k = 0; k < n; k++) {
          const kx = x + (k - (n - 1) / 2) * (bw + 1.2 * s);
          const len = (15 - k * 0.9) * s;
          g.rect(kx - bw / 2, y - 4 * s - len, bw, len).fill({ color: 0x241a10 }).stroke({ width: 1, color: rim, alpha: 0.5 });
        }
        g.rect(x - (n * (bw + 1.2 * s)) / 2, y - 4 * s, n * (bw + 1.2 * s), 1.5 * s).fill({ color: rim, alpha: 0.35 });
        break;
      }
      case "chimes": {
        // tubes of rising length hanging from a bar
        const top = y - 34 * s;
        g.rect(x - 14 * s, top, 28 * s, 1.6 * s).fill({ color: rim, alpha: 0.5 });
        for (let k = 0; k < 6; k++) {
          const kx = x + (k - 2.5) * 4.6 * s;
          g.rect(kx - 1.2 * s, top + 2 * s, 2.4 * s, (16 + k * 2.6) * s).fill({ color: 0x2a2416 }).stroke({ width: 1, color: rim, alpha: 0.45 });
        }
        break;
      }
      case "bell": {
        const b = 10 * s;
        g.moveTo(x - b * 0.18, y - b * 1.6).quadraticCurveTo(x - b * 0.45, y - b * 1.5, x - b * 0.48, y - b * 0.9)
          .quadraticCurveTo(x - b * 0.52, y - b * 0.62, x - b * 0.72, y - b * 0.52).lineTo(x + b * 0.72, y - b * 0.52)
          .quadraticCurveTo(x + b * 0.52, y - b * 0.62, x + b * 0.48, y - b * 0.9).quadraticCurveTo(x + b * 0.45, y - b * 1.5, x + b * 0.18, y - b * 1.6)
          .closePath().fill({ color: 0x3a2f22 }).stroke({ width: 1, color: rim, alpha: 0.55 });
        break;
      }
    }
    return g;
  }

  // ---------------------------------------------------------------------------------------------- per frame
  update(f: StageFrame): void {
    const { piece } = this;
    const L = piece.length;
    const loop = piece.loop;
    const hz = piece.envelopeHz;
    const t = f.t;
    // a seek leaves no stale rings or embers behind
    if (f.jump) this.particles.clear();
    // the room: its light follows the music
    this.scene.update({ dt: f.dt, clock: f.clock, masterLevel: f.masterLevel, role: f.section >= 0 ? piece.sections[f.section].role : null, lift: f.lift });

    // ---- seats: each looks only at its track's notes around now (found by binary search), never at the piece
    const ranges = this.ranges;
    const labelFill = this.scene.style.label;
    for (const seat of this.seats) {
      const i = seat.index;
      const tn = piece.byTrack[i];
      const ring = piece.ring[i];
      const gain = f.gains[i];
      let act = 0;
      let shimmer = 0;
      let flashK = 0;
      let loudest: Note | null = null;
      const hi = startedHi(tn, t);
      // pass 0: notes started in this pass; pass 1 (a loop only): notes written near the end that ring over the seam
      for (let pass = 0; pass < (loop ? 2 : 1); pass++) {
        const k0 = pass === 0 ? activeLo(tn, t) : Math.max(hi, activeLo(tn, t + L));
        const k1 = pass === 0 ? hi : tn.notes.length;
        const now = pass === 0 ? t : t + L;
        for (let k = k0; k < k1; k++) {
          const n = tn.notes[k];
          const v = noteIntensity(n, now - n.start, ring);
          if (v <= 0) continue;
          if (v > act) {
            act = v;
            loudest = n;
          }
          if (n.kind === "shimmer") shimmer = Math.max(shimmer, v);
          if (n.kind === "flash" || n.kind === "ring") flashK = Math.max(flashK, v);
        }
      }
      // the notes whose attack this frame crossed (none in a frame that jumped: a seek is not a performance)
      if (f.playing && !f.jump && gain > 0.01) {
        const nr = onsetRanges(tn.start, f.prevT, t, L, loop, ranges);
        for (let r = 0; r < nr; r++) for (let k = ranges[2 * r]; k < ranges[2 * r + 1]; k++) this.onset(seat, tn.notes[k], gain);
      }
      const db = envelopeAt(piece.envelopes[i], hz, t, piece.envelopeFloorDb, loop);
      const loud = loudness01(db);
      const lit = act * (0.45 + 0.55 * loud) + 0.12 * loud;
      const target = lit * gain;
      // fast attack, smoothed release (so a flash still reads at 60 fps)
      seat.act = target > seat.act ? target : seat.act + (target - seat.act) * Math.min(1, f.dt * 10);
      const a = seat.act;
      const ghost = gain > 0.01 ? 1 : 0.35;
      seat.pool.alpha = q64(Math.min(0.85, a * 0.9));
      seat.halo.alpha = q64(Math.min(0.9, a * 0.75));
      const fl = flashK > 0.5 ? 1 + 0.35 * flashK : 1;
      const grow = q64(fl * (1 + 0.25 * a));
      for (const p of seat.players) {
        const sh = shimmer > 0 ? 0.55 + 0.45 * Math.sin(f.clock * 31 + p.phase * 3.7) * Math.sin(f.clock * 17 + p.phase) : 1;
        p.s.alpha = q64(ghost * Math.min(1, 0.16 + a * 1.1 * (shimmer > 0 ? sh : 1)));
        p.s.scale.set(p.size * grow);
      }
      // leitmotif: a gold ring under the section that plays it
      const inStmt = f.statementTracks.has(i);
      const inHead = f.headTracks.has(i);
      const ringTarget = inStmt ? 0.38 + 0.12 * Math.sin(f.clock * 3) : inHead ? 0.25 : 0;
      seat.ring += (ringTarget * (0.4 + 0.6 * Math.min(1, a * 2)) - seat.ring) * Math.min(1, f.dt * 6);
      seat.motifRing.alpha = q64(seat.ring);
      // label: brighter when playing, with the current dynamic
      const dyn = loudest && a > 0.05 ? dynamicMark(loudest.velocity) : "";
      if (dyn !== seat.lastDyn) {
        seat.label.text = dyn ? `${seat.track.short}  ${dyn}` : seat.track.short;
        seat.lastDyn = dyn;
      }
      // (in 16 steps: every change of a text's alpha makes Pixi build the text's cache key again)
      seat.label.alpha = gain > 0.01 ? 0.42 + 0.58 * (Math.round(Math.min(1, a * 2) * 16) / 16) : 0.22;
      if (inStmt !== seat.gold) {
        seat.gold = inStmt;
        seat.label.style.fill = inStmt ? PALETTE.gold : labelFill;
      }
    }
    // organ pipes: each pipe lights with the organ notes in its slice of the range
    const organ = this.st.organ;
    if (this.pipes.length && organ) {
      for (const pipe of this.pipes) pipe.want = 0;
      for (let q = 0; q <= organ.manuals.length; q++) {
        const pedal = q === organ.manuals.length;
        const ti = pedal ? organ.pedal : organ.manuals[q];
        if (ti === null || !(f.gains[ti] > 0.01)) continue;
        const tn = piece.byTrack[ti];
        const scale = f.gains[ti] * (0.5 + 0.5 * loudness01(envelopeAt(piece.envelopes[ti], hz, t, piece.envelopeFloorDb, loop)));
        const hi = startedHi(tn, t);
        for (let pass = 0; pass < (loop ? 2 : 1); pass++) {
          const k0 = pass === 0 ? activeLo(tn, t) : Math.max(hi, activeLo(tn, t + L));
          const k1 = pass === 0 ? hi : tn.notes.length;
          const now = pass === 0 ? t : t + L;
          for (let k = k0; k < k1; k++) {
            const n = tn.notes[k];
            const v = noteIntensity(n, now - n.start, piece.ring[ti]) * scale;
            if (v <= 0) continue;
            for (const pipe of this.pipes) {
              if (pipe.pedal === pedal && n.pitch >= pipe.lo && n.pitch < pipe.hi && v > pipe.want) pipe.want = v;
            }
          }
        }
      }
      for (const pipe of this.pipes) {
        const v = pipe.want;
        pipe.level += (v - pipe.level) * Math.min(1, f.dt * (v > pipe.level ? 30 : 4));
        pipe.s.alpha = q64(Math.min(0.9, pipe.level * 0.9));
        pipe.glow.alpha = q64(Math.min(0.7, pipe.level * 0.6));
      }
    }
    // the bell swings back to rest
    if (this.bell) {
      const b = this.bell;
      b.vel += (-b.swing * 18 - b.vel * 1.6) * f.dt;
      b.swing += b.vel * f.dt;
      b.g.rotation = b.swing;
    }
    this.particles.update(f.dt);
  }

  private tone(tone: Tone, seat: SeatViz): number {
    return tone === "track" ? seat.colour : tone === "gold" ? PALETTE.gold : tone === "ember" ? PALETTE.ember : this.scene.mood;
  }

  /** A note starts: particles and motion, as its track's plan says (kinds.ts: onsetBurst), by articulation and
   * velocity. */
  private onset(seat: SeatViz, n: Note, gain: number): void {
    const b = this.burst;
    if (!onsetBurst(seat.plan, n, seat.track.players, b)) return;
    let x = seat.sx;
    let y = seat.sy;
    let u = seat.scale;
    if (b.swing && this.bell) {
      // a toll: the bell swings, and everything is measured in bells from where it hangs
      const bell = this.bell;
      bell.vel += (bell.swing > 0 ? -1 : 1) * b.swing;
      x = bell.x;
      y = bell.y;
      u = bell.size;
    }
    for (let k = 0; k < b.rings; k++) {
      this.particles.ring(x, y, this.tone(b.ringTone[k], seat), b.ringR0[k] * u, b.ringR1[k] * u, b.ringLife[k], b.ringAlpha[k] * gain, b.ringSquash[k]);
    }
    if (b.flash) this.particles.flash(x, y - b.flashRise * u, this.tone(b.flashTone, seat), b.flash * u, b.flashLife, b.flashAlpha * gain);
    if (b.embers) this.particles.embers(x, y, this.tone(b.emberTone, seat), b.embers, b.emberPower, b.emberSpread * u);
  }

  /** Screen position of a track's seat (the HUD uses it to point at the bell, for example). */
  seatPosition(track: number): { x: number; y: number } | null {
    const s = this.seats[track];
    return s ? { x: s.sx, y: s.sy } : null;
  }

  get particleCount(): number {
    return this.particles.count;
  }
}
