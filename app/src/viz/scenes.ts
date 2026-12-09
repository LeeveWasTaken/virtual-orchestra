// The rooms the orchestra plays in (piece.v2.json: scene). A scene draws the scenery around the seats, lights it
// with the music, and says in which colours the stage draws the things that stand in it (an organ case, a bell's
// frame, risers). The seats themselves are the same in every room: stage.ts places them from the mix.
//   nave    the Drowned Nave: a gothic nave under water, moonlight through a rose window, candles (an organ's room)
//   hall    the Concert Hall: a gilded classical hall, chandeliers, a wooden stage with risers
//   studio  a neutral room: a grid floor, wall panels, two soft lights
import { Container, Graphics, Sprite, Texture } from "pixi.js";
import { PALETTE, type Textures, mix } from "./textures";

export type SceneId = "nave" | "hall" | "studio";

/** What a scene builds with: the stage's layers, its size and its projection. */
export interface SceneKit {
  tex: Textures;
  bg: Container; // scenery that never changes (uploaded once)
  atmosphere: Container; // lights that change with the music
  w: number;
  h: number;
  horizon: number;
  front: number;
  /** world (x left/right, y up, z into the stage) -> screen */
  project(x: number, y: number, z: number): { sx: number; sy: number; s: number };
}

export interface SceneFrame {
  dt: number;
  clock: number; // real seconds since start (flicker and drift)
  masterLevel: number; // 0..1, the master's loudness now
  role: string | null; // the section's role (intro, build, climax, resolution), if the piece names one
  lift: number; // 0..1, a marked key change in force (a last chorus a tone up, such as Lemon Street's G major)
}

/** Colours for what the stage itself draws in this room. */
export interface SceneStyle {
  edge: number; // lit edges of dark shapes
  label: number; // seat labels
  caseDark: number; // organ: the case
  caseLit: number; // its impost
  pipeFoot: number;
  pipeBody: number;
  pipeShine: number;
  pipeShade: number;
  pipeMouth: number;
  pipeTop: number;
  towerFill: number; // the bell's tower or frame
  towerArch: number;
  towerWindow: number;
  belfry: "tower" | "frame"; // a gothic tower, or a plain frame the bell hangs in
  riser: number; // choir risers
  hood: number; // the singers' figures
}

export interface Scene {
  readonly id: SceneId;
  readonly style: SceneStyle;
  /** The light's colour now (bell rings take it). */
  mood: number;
  /** Walls and floor, into kit.bg; the stage then adds the organ and the tower. */
  backdrop(kit: SceneKit): void;
  /** Lights and haze, into kit.atmosphere, over the organ's and the bell's own. */
  lights(kit: SceneKit): void;
  update(f: SceneFrame): void;
  /** Free what a layout made (textures); the stage destroys the display objects. */
  dispose(): void;
}

/** A value in steps of 1/64: lights that fade smoothly change a sprite a few dozen times, not every frame (each
 * change costs a transform or colour update inside Pixi; the step is below what an 8-bit screen shows). */
export function q64(v: number): number {
  return Math.round(v * 64) / 64;
}

/** A vertical gradient as a sprite; `made` collects the textures so a new layout can free them. */
function gradient(stops: [number, string][], w: number, h: number, made: Texture[]): Sprite {
  const c = document.createElement("canvas");
  c.width = 4;
  c.height = 256;
  const g = c.getContext("2d")!;
  const gr = g.createLinearGradient(0, 0, 0, 256);
  for (const [o, col] of stops) gr.addColorStop(o, col);
  g.fillStyle = gr;
  g.fillRect(0, 0, 4, 256);
  const t = Texture.from(c);
  made.push(t);
  const s = new Sprite(t);
  s.width = w;
  s.height = h;
  return s;
}

function additive(tex: Texture, tint: number, alpha: number): Sprite {
  const s = new Sprite(tex);
  s.anchor.set(0.5);
  s.tint = tint;
  s.alpha = alpha;
  s.blendMode = "add";
  return s;
}

abstract class BaseScene {
  mood = 0xffffff;
  protected made: Texture[] = [];

  dispose(): void {
    for (const t of this.made) t.destroy(true);
    this.made = [];
  }
}

// ================================================================================================ the Drowned Nave
class Nave extends BaseScene implements Scene {
  readonly id = "nave" as const;
  readonly style: SceneStyle = {
    edge: PALETTE.moon, label: 0xe8e2d4, caseDark: 0x080d14, caseLit: 0x1b2833, pipeFoot: 0x1d2933, pipeBody: 0x223140, pipeShine: 0x9fd8dc,
    pipeShade: 0x05080c, pipeMouth: 0x04060a, pipeTop: 0x0a1016, towerFill: 0x070c13, towerArch: 0x0c1d27, towerWindow: 0x0b1820,
    belfry: "tower", riser: 0x0d141d, hood: 0x0b0e15,
  };
  mood: number = PALETTE.moon;
  private rays: Sprite[] = [];
  private candles: { flame: Sprite; glow: Sprite; refl: Sprite; phase: number }[] = [];
  private mists: { s: Sprite; vx: number; base: number }[] = [];
  private rose: { glow: Sprite; x: number; y: number; r: number } | null = null;
  private w = 1;

  backdrop(k: SceneKit): void {
    const { w, h } = k;
    this.w = w;
    this.rays = [];
    this.candles = [];
    this.mists = [];
    // the vault: night above, a faint teal haze at the horizon (moonlight through the windows), black water below
    k.bg.addChild(gradient([[0, "#020309"], [0.3, "#07101b"], [0.4, "#0d2230"], [0.42, "#071520"], [0.7, "#040a11"], [1, "#020407"]], w, h, this.made));

    // rose window, high on the back wall
    const rw = k.project(0, 1.25, 1.75);
    const R = Math.min(h * 0.15, w * 0.09);
    const glow = new Sprite(k.tex.glow);
    glow.anchor.set(0.5);
    glow.position.set(rw.sx, rw.sy);
    glow.scale.set((R * 5.5) / 256);
    glow.tint = PALETTE.moon;
    glow.alpha = 0.32;
    glow.blendMode = "add";
    const glass = new Graphics();
    this.drawRose(glass, rw.sx, rw.sy, R);
    k.bg.addChild(glow, glass);
    this.rose = { glow, x: rw.sx, y: rw.sy, r: R };

    // back wall and apse: a pointed arch framing the window and the organ
    const g = new Graphics();
    const backL = k.project(-1.25, 0, 1.75);
    const backR = k.project(1.25, 0, 1.75);
    const topY = k.project(0, 1.75, 1.75).sy;
    g.moveTo(backL.sx, backL.sy)
      .lineTo(backL.sx, k.project(-1.25, 0.95, 1.75).sy)
      .quadraticCurveTo(backL.sx + (rw.sx - backL.sx) * 0.15, topY, rw.sx, topY - 4)
      .quadraticCurveTo(backR.sx - (backR.sx - rw.sx) * 0.15, topY, backR.sx, k.project(1.25, 0.95, 1.75).sy)
      .lineTo(backR.sx, backR.sy)
      .stroke({ width: 1.2, color: PALETTE.moon, alpha: 0.18 });
    k.bg.addChild(g);

    // the arcade: columns and pointed arches receding on both sides
    const arc = new Graphics();
    const zs = [-0.3, 0.05, 0.4, 0.75, 1.1, 1.45, 1.75];
    // lancet windows in the outer walls, one per bay: moonlight falls in from both sides
    const win = new Graphics();
    for (const side of [-1, 1]) {
      for (let i = 0; i + 1 < zs.length; i++) {
        const zc = (zs[i] + zs[i + 1]) / 2;
        const X = side * 1.48;
        const half = (zs[i + 1] - zs[i]) * 0.18;
        const a0 = k.project(X, 0.5, zc - half);
        const a1 = k.project(X, 0.5, zc + half);
        const t0 = k.project(X, 1.2, zc - half);
        const t1 = k.project(X, 1.2, zc + half);
        const apex = k.project(X, 1.42, zc);
        win.moveTo(a0.sx, a0.sy).lineTo(t0.sx, t0.sy).quadraticCurveTo(t0.sx, apex.sy + (t0.sy - apex.sy) * 0.2, apex.sx, apex.sy)
          .quadraticCurveTo(t1.sx, apex.sy + (t1.sy - apex.sy) * 0.2, t1.sx, t1.sy).lineTo(a1.sx, a1.sy).closePath()
          .fill({ color: 0x0f3640, alpha: 0.5 }).stroke({ width: 1, color: PALETTE.moon, alpha: 0.35 });
        const m0 = k.project(X, 0.5, zc);
        win.moveTo(m0.sx, m0.sy).lineTo(apex.sx, apex.sy + 4 * a0.s).stroke({ width: 1, color: 0x0a1118, alpha: 0.9 });
        const gl = new Sprite(k.tex.glow);
        gl.anchor.set(0.5);
        gl.position.set((a0.sx + a1.sx) / 2, (t0.sy + a0.sy) / 2);
        gl.scale.set(((Math.abs(a1.sx - a0.sx) + 20) * 3) / 256, ((a0.sy - apex.sy) * 1.6) / 256);
        gl.tint = PALETTE.moon;
        gl.alpha = 0.12;
        gl.blendMode = "add";
        k.bg.addChild(gl);
      }
    }
    k.bg.addChild(win);
    for (const side of [-1, 1]) {
      const X = side * 1.32;
      for (let i = 0; i < zs.length; i++) {
        const b = k.project(X, 0, zs[i]);
        const t = k.project(X, 1.15, zs[i]);
        const cw = 26 * b.s;
        // column shaft (darker than the vault so it reads as a silhouette), rim-lit on the inner edge
        arc.rect(b.sx - cw / 2, t.sy, cw, b.sy - t.sy).fill({ color: 0x060a10, alpha: 0.96 });
        arc.moveTo(b.sx - (side * cw) / 2, t.sy).lineTo(b.sx - (side * cw) / 2, b.sy).stroke({ width: Math.max(1, 1.6 * b.s), color: PALETTE.moon, alpha: 0.22 });
        // capital
        arc.rect(b.sx - cw * 0.7, t.sy - 6 * b.s, cw * 1.4, 6 * b.s).fill({ color: 0x0b131d });
        if (i + 1 < zs.length) {
          const t2 = k.project(X, 1.15, zs[i + 1]);
          const peak = k.project(X, 1.55, (zs[i] + zs[i + 1]) / 2);
          arc.moveTo(t.sx, t.sy)
            .quadraticCurveTo(t.sx, peak.sy + (t.sy - peak.sy) * 0.1, peak.sx, peak.sy)
            .quadraticCurveTo(t2.sx, peak.sy + (t2.sy - peak.sy) * 0.1, t2.sx, t2.sy)
            .stroke({ width: Math.max(1, 5 * t.s), color: 0x0b131d, alpha: 1 })
            .moveTo(t.sx, t.sy)
            .quadraticCurveTo(t.sx, peak.sy + (t.sy - peak.sy) * 0.1, peak.sx, peak.sy)
            .quadraticCurveTo(t2.sx, peak.sy + (t2.sy - peak.sy) * 0.1, t2.sx, t2.sy)
            .stroke({ width: 1, color: PALETTE.moon, alpha: 0.12 });
        }
      }
      // the outer wall behind the arcade: dark, so the nave reads as a corridor of light
      const o0 = k.project(side * 2.4, 0, -0.3);
      const o1 = k.project(side * 1.32, 0, 1.75);
      const o2 = k.project(side * 1.32, 1.6, 1.75);
      arc.poly([o0.sx, h, o0.sx, 0, o2.sx, 0, o2.sx, o2.sy, o1.sx, o1.sy, o1.sx, h]).fill({ color: 0x020408, alpha: 0.25 });
    }
    k.bg.addChild(arc);

    // the water: horizontal ripple lines, denser towards the back
    const water = new Graphics();
    for (let i = 0; i < 34; i++) {
      const z = -0.3 + (i / 34) ** 1.6 * 2.0;
      const l = k.project(-1.3, 0, z);
      const r = k.project(1.3, 0, z);
      water.moveTo(l.sx, l.sy).lineTo(r.sx, r.sy).stroke({ width: 1, color: PALETTE.moon, alpha: 0.025 + 0.05 * l.s });
    }
    // the rose window's reflection: a soft vertical smear on the water
    const refl = new Sprite(k.tex.ray);
    refl.anchor.set(0.5, 0);
    refl.position.set(rw.sx, k.horizon + 4);
    refl.width = R * 1.4;
    refl.height = k.front - k.horizon;
    refl.tint = PALETTE.moon;
    refl.alpha = 0.08;
    refl.blendMode = "add";
    k.bg.addChild(water, refl);
  }

  private drawRose(g: Graphics, x: number, y: number, R: number): void {
    g.circle(x, y, R).fill({ color: 0x0c2b33, alpha: 0.55 });
    g.circle(x, y, R).stroke({ width: Math.max(2, R * 0.06), color: 0x0a1118 });
    g.circle(x, y, R).stroke({ width: 1, color: PALETTE.moon, alpha: 0.5 });
    for (let k = 0; k < 12; k++) {
      const a = (k / 12) * Math.PI * 2;
      const px = x + Math.cos(a) * R * 0.62;
      const py = y + Math.sin(a) * R * 0.62;
      g.circle(px, py, R * 0.27).fill({ color: PALETTE.moon, alpha: 0.1 }).stroke({ width: 1, color: PALETTE.moon, alpha: 0.42 });
      g.moveTo(x + Math.cos(a) * R * 0.3, y + Math.sin(a) * R * 0.3).lineTo(x + Math.cos(a) * R, y + Math.sin(a) * R)
        .stroke({ width: Math.max(1, R * 0.03), color: 0x0a1118, alpha: 0.9 });
    }
    g.circle(x, y, R * 0.3).fill({ color: PALETTE.moon, alpha: 0.18 }).stroke({ width: 1, color: PALETTE.moon, alpha: 0.6 });
    for (let k = 0; k < 6; k++) {
      const a = (k / 6) * Math.PI * 2 + Math.PI / 6;
      g.circle(x + Math.cos(a) * R * 0.15, y + Math.sin(a) * R * 0.15, R * 0.09).stroke({ width: 1, color: PALETTE.moon, alpha: 0.45 });
    }
  }

  lights(k: SceneKit): void {
    const { w, h } = k;
    const rose = this.rose!;
    const R = rose.r;
    // god rays from the rose window down into the nave
    for (let i = 0; i < 5; i++) {
      const s = new Sprite(k.tex.ray);
      s.anchor.set(0.5, 0);
      s.position.set(rose.x + (i - 2) * R * 0.25, rose.y);
      s.width = R * (0.9 + (i % 2) * 0.5);
      s.height = k.front - rose.y + h * 0.1;
      s.rotation = (i - 2) * 0.16;
      s.tint = PALETTE.moon;
      s.alpha = 0.05;
      s.blendMode = "add";
      k.atmosphere.addChild(s);
      this.rays.push(s);
    }
    // candles along both sides, at the column bases, with their reflections
    for (const side of [-1, 1]) {
      for (const z of [-0.12, 0.22, 0.57, 0.92, 1.27]) {
        const p = k.project(side * 1.18, 0.14, z);
        const glowS = new Sprite(k.tex.glow);
        glowS.anchor.set(0.5);
        glowS.position.set(p.sx, p.sy);
        glowS.scale.set((70 * p.s) / 256);
        glowS.tint = PALETTE.candle;
        glowS.blendMode = "add";
        const flame = new Sprite(k.tex.flame);
        flame.anchor.set(0.5, 0.9);
        flame.position.set(p.sx, p.sy);
        flame.scale.set(0.42 * p.s);
        flame.tint = PALETTE.candle;
        flame.blendMode = "add";
        const fl = k.project(side * 1.18, 0, z);
        const reflS = new Sprite(k.tex.flame);
        reflS.anchor.set(0.5, 0.9);
        reflS.position.set(fl.sx, fl.sy + (fl.sy - p.sy));
        reflS.scale.set(0.42 * p.s, -0.6 * p.s);
        reflS.tint = PALETTE.candle;
        reflS.alpha = 0.25;
        reflS.blendMode = "add";
        const stick = new Graphics().rect(p.sx - 2 * p.s, p.sy, 4 * p.s, fl.sy - p.sy).fill({ color: 0xcdbb94, alpha: 0.5 });
        k.atmosphere.addChild(stick, glowS, reflS, flame);
        this.candles.push({ flame, glow: glowS, refl: reflS, phase: (side + 2) * 3.1 + z * 7.3 });
      }
    }
    // mist drifting over the water
    for (let i = 0; i < 6; i++) {
      const s = new Sprite(k.tex.mist);
      s.anchor.set(0.5);
      const p = k.project(-1 + i * 0.4, 0.05, 0.2 + (i % 3) * 0.45);
      s.position.set(p.sx, p.sy);
      s.scale.set((w * 0.5) / 256, (h * 0.12) / 256);
      s.tint = PALETTE.moonDeep;
      s.alpha = 0.06;
      s.blendMode = "add";
      k.atmosphere.addChild(s);
      this.mists.push({ s, vx: (i % 2 ? 1 : -1) * (6 + i * 1.5), base: p.sx });
    }
  }

  update(f: SceneFrame): void {
    // mood: moonlit teal, warming to candle gold in the climax and flaring at the lift
    const role = f.role;
    const target = role === "climax" ? mix(PALETTE.moon, PALETTE.candle, 0.55 + 0.45 * f.lift) : role === "build" ? mix(PALETTE.moon, PALETTE.candle, 0.2) : PALETTE.moon;
    this.mood = mix(this.mood, target, Math.min(1, f.dt * 1.2));
    const ml = f.masterLevel;
    for (let i = 0; i < this.rays.length; i++) {
      const r = this.rays[i];
      r.tint = this.mood;
      r.alpha = q64(4 * (0.03 + 0.1 * ml + 0.012 * Math.sin(f.clock * 0.3 + i * 1.7))) / 4;
      r.rotation = (i - 2) * 0.16 + q64(8 * 0.02 * Math.sin(f.clock * 0.11 + i)) / 8;
    }
    if (this.rose) {
      this.rose.glow.tint = this.mood;
      this.rose.glow.alpha = q64(0.22 + 0.4 * ml);
    }
    for (const c of this.candles) {
      const fl = q64(0.85 + 0.1 * Math.sin(f.clock * 9.1 + c.phase) + 0.06 * Math.sin(f.clock * 23.7 + c.phase * 2.1));
      c.flame.alpha = fl;
      c.flame.scale.y = Math.abs(c.flame.scale.x) * q64(0.95 + 0.15 * Math.sin(f.clock * 7.3 + c.phase));
      c.glow.alpha = q64(0.22 * fl + 0.12 * ml);
      c.refl.alpha = q64(0.18 * fl);
    }
    for (const m of this.mists) {
      m.s.x = Math.round(m.base + Math.sin(f.clock * 0.05 * (m.vx / 6)) * this.w * 0.08);
      m.s.alpha = q64(4 * (0.04 + 0.04 * ml)) / 4;
    }
  }
}

// ================================================================================================ the Concert Hall
const GILT = 0xe8c26a; // gold leaf in lamplight
const LAMP = 0xffc46b;
const WARM = 0xffe2b0;

class Hall extends BaseScene implements Scene {
  readonly id = "hall" as const;
  readonly style: SceneStyle = {
    edge: GILT, label: 0xf1e8d6, caseDark: 0x1a0f08, caseLit: 0x3a2814, pipeFoot: 0x3b3122, pipeBody: 0x4b4130, pipeShine: 0xffe9bf,
    pipeShade: 0x0a0604, pipeMouth: 0x0a0604, pipeTop: 0x1c130a, towerFill: 0x1a0f08, towerArch: 0x24160b, towerWindow: 0x1f1309,
    belfry: "frame", riser: 0x2a1a0d, hood: 0x140c07,
  };
  mood: number = LAMP;
  private chandeliers: { glow: Sprite; cone: Sprite; flames: Sprite[]; phase: number }[] = [];
  private sconces: { glow: Sprite; flame: Sprite; phase: number }[] = [];
  private niches: Sprite[] = [];
  private sheen: Sprite | null = null;
  private wallGlow: Sprite | null = null;
  private haze: { s: Sprite; base: number; rate: number }[] = [];
  private w = 1;

  backdrop(k: SceneKit): void {
    const { w, h } = k;
    this.w = w;
    this.chandeliers = [];
    this.sconces = [];
    this.niches = [];
    this.haze = [];
    const P = k.project;
    const ZB = 1.75; // the back wall
    const ZF = -0.3; // where the side walls leave the picture
    const XW = 1.32; // the side walls
    const top = 1.75; // the ceiling
    // lamplight: dark above, a warm haze where the back wall meets the stage, the boards falling into shadow in front
    k.bg.addChild(gradient([[0, "#0a0604"], [0.2, "#160d08"], [0.5, "#2a1a0e"], [0.56, "#1d120a"], [0.8, "#120a06"], [1, "#070403"]], w, h, this.made));

    const g = new Graphics();
    const bl = P(-XW, 0, ZB);
    const br = P(XW, 0, ZB);
    const tl = P(-XW, top, ZB);
    // ---- the ceiling: coffers in perspective
    {
      const fl = P(-XW, top, ZF);
      const fr = P(XW, top, ZF);
      g.poly([fl.sx, fl.sy, fr.sx, fr.sy, br.sx, tl.sy, bl.sx, tl.sy]).fill({ color: 0x110a06, alpha: 0.9 });
      for (let i = 0; i <= 6; i++) {
        const x = -XW + (i * 2 * XW) / 6;
        const a = P(x, top, ZF);
        const b = P(x, top, ZB);
        g.moveTo(a.sx, a.sy).lineTo(b.sx, b.sy).stroke({ width: 1, color: GILT, alpha: 0.16 });
      }
      for (const z of [0.05, 0.4, 0.75, 1.1, 1.45]) {
        const a = P(-XW, top, z);
        const b = P(XW, top, z);
        g.moveTo(a.sx, a.sy).lineTo(b.sx, b.sy).stroke({ width: Math.max(1, 3 * a.s), color: 0x2b1b0d, alpha: 0.9 })
          .moveTo(a.sx, a.sy).lineTo(b.sx, b.sy).stroke({ width: 1, color: GILT, alpha: 0.2 });
      }
    }
    // ---- the back wall: a dado, pilasters, arched niches lit from within, a gilded entablature, lunettes above
    {
      const wallTop = tl.sy;
      g.rect(bl.sx, wallTop, br.sx - bl.sx, bl.sy - wallTop).fill({ color: 0x24160b, alpha: 0.95 });
      const y = (v: number) => P(0, v, ZB).sy;
      const x = (v: number) => P(v, 0, ZB).sx;
      const s = bl.s;
      // dado: wooden panelling behind the players
      g.rect(bl.sx, y(0.34), br.sx - bl.sx, bl.sy - y(0.34)).fill({ color: 0x1a0f08, alpha: 0.96 });
      g.rect(bl.sx, y(0.34) - 1, br.sx - bl.sx, 2).fill({ color: GILT, alpha: 0.45 });
      for (let i = 0; i < 14; i++) {
        const p0 = bl.sx + ((br.sx - bl.sx) * (i + 0.12)) / 14;
        const p1 = bl.sx + ((br.sx - bl.sx) * (i + 0.88)) / 14;
        g.rect(p0, y(0.29), p1 - p0, y(0.05) - y(0.29)).stroke({ width: 1, color: GILT, alpha: 0.13 });
      }
      // entablature
      g.rect(bl.sx, y(1.42), br.sx - bl.sx, y(1.28) - y(1.42)).fill({ color: 0x2a1a0c });
      g.rect(bl.sx, y(1.42), br.sx - bl.sx, 1.5).fill({ color: GILT, alpha: 0.7 });
      g.rect(bl.sx, y(1.28) - 1, br.sx - bl.sx, 1.5).fill({ color: GILT, alpha: 0.6 });
      const bays = 7;
      const bw = (2 * XW) / bays;
      for (let i = 0; i < 46; i++) {
        // dentils under the cornice
        const dx = bl.sx + ((br.sx - bl.sx) * (i + 0.25)) / 46;
        g.rect(dx, y(1.42) + 3, (br.sx - bl.sx) / 92, Math.max(2, 9 * s)).fill({ color: GILT, alpha: 0.22 });
      }
      for (let i = 0; i < bays; i++) {
        const x0 = -XW + i * bw + bw * 0.2;
        const x1 = -XW + (i + 1) * bw - bw * 0.2;
        const mid = (x0 + x1) / 2;
        const big = i === 3;
        // an arched niche
        const base = y(0.42);
        const spring = y(big ? 1.02 : 0.96);
        const crown = y(big ? 1.2 : 1.12);
        g.moveTo(x(x0), base).lineTo(x(x0), spring).quadraticCurveTo(x(x0), crown, x(mid), crown).quadraticCurveTo(x(x1), crown, x(x1), spring)
          .lineTo(x(x1), base).closePath().fill({ color: 0x150c06, alpha: 0.92 }).stroke({ width: 1.2, color: GILT, alpha: 0.5 });
        // a keystone and the sill
        g.rect(x(mid) - 3 * s, crown - 4 * s, 6 * s, 8 * s).fill({ color: GILT, alpha: 0.55 });
        g.rect(x(x0) - 3 * s, base, x(x1) - x(x0) + 6 * s, Math.max(1.5, 4 * s)).fill({ color: GILT, alpha: 0.35 });
        const gl = additive(k.tex.glow, LAMP, 0.2);
        gl.position.set(x(mid), base - (base - crown) * 0.3);
        gl.scale.set(((x(x1) - x(x0)) * 2.4) / 256, ((base - crown) * 1.7) / 256);
        k.bg.addChild(gl);
        this.niches.push(gl);
        // a lunette above the entablature
        const lr = (x(x1) - x(x0)) * 0.42;
        const ly = y(1.47);
        g.moveTo(x(mid) - lr, ly).arc(x(mid), ly, lr, Math.PI, 0).closePath().fill({ color: 0x2b1d10, alpha: 0.7 }).stroke({ width: 1, color: GILT, alpha: 0.26 });
        for (const a of [0.25, 0.5, 0.75]) {
          g.moveTo(x(mid), ly).lineTo(x(mid) - Math.cos(a * Math.PI) * lr, ly - Math.sin(a * Math.PI) * lr).stroke({ width: 1, color: GILT, alpha: 0.12 });
        }
      }
      for (let i = 0; i <= bays; i++) {
        // pilasters between the bays: a shaft with a lit edge, a gilded capital and base
        const px = x(-XW + i * bw);
        const pw = Math.max(5, 34 * s);
        g.rect(px - pw / 2, y(1.28), pw, y(0.34) - y(1.28)).fill({ color: 0x302010 });
        g.rect(px - pw / 2 + pw * 0.16, y(1.28), Math.max(1, pw * 0.14), y(0.34) - y(1.28)).fill({ color: WARM, alpha: 0.2 });
        g.rect(px + pw / 2 - pw * 0.24, y(1.28), pw * 0.24, y(0.34) - y(1.28)).fill({ color: 0x080503, alpha: 0.4 });
        g.rect(px - pw * 0.72, y(1.28), pw * 1.44, Math.max(3, 16 * s)).fill({ color: GILT, alpha: 0.75 });
        g.rect(px - pw * 0.62, y(0.34) - Math.max(2, 9 * s), pw * 1.24, Math.max(2, 9 * s)).fill({ color: GILT, alpha: 0.5 });
      }
    }
    // ---- the side walls: a gallery on gilded columns, arched doors above it
    const zs = [ZF, 0.05, 0.4, 0.75, 1.1, 1.45, ZB];
    for (const side of [-1, 1]) {
      const X = side * XW;
      const n0 = P(X, 0, ZF);
      const n1 = P(X, top, ZF);
      const f0 = P(X, 0, ZB);
      const f1 = P(X, top, ZB);
      g.poly([n0.sx, n0.sy, n1.sx, n1.sy, f1.sx, f1.sy, f0.sx, f0.sy]).fill({ color: 0x170d07, alpha: 0.94 });
      // what lies beyond the picture's edge
      g.poly([side < 0 ? 0 : w, 0, n1.sx, n1.sy, n0.sx, n0.sy, side < 0 ? 0 : w, h]).fill({ color: 0x0a0604, alpha: 0.9 });
      for (let i = 0; i + 1 < zs.length; i++) {
        const zc = (zs[i] + zs[i + 1]) / 2;
        const half = (zs[i + 1] - zs[i]) * 0.26;
        // an arched door in the upper storey
        const a0 = P(X, 0.9, zc - half);
        const a1 = P(X, 0.9, zc + half);
        const t0 = P(X, 1.26, zc - half);
        const t1 = P(X, 1.26, zc + half);
        const apex = P(X, 1.4, zc);
        g.moveTo(a0.sx, a0.sy).lineTo(t0.sx, t0.sy).quadraticCurveTo(t0.sx, apex.sy, apex.sx, apex.sy).quadraticCurveTo(t1.sx, apex.sy, t1.sx, t1.sy)
          .lineTo(a1.sx, a1.sy).closePath().fill({ color: 0x0b0603, alpha: 0.85 }).stroke({ width: 1, color: GILT, alpha: 0.34 });
      }
      // cornice under the ceiling and the gallery's front: a band with two gilt rails and balusters
      const c0 = P(X, 1.5, ZF);
      const c1 = P(X, 1.5, ZB);
      g.moveTo(c0.sx, c0.sy).lineTo(c1.sx, c1.sy).stroke({ width: 1.5, color: GILT, alpha: 0.4 });
      const g0 = P(X, 0.74, ZF);
      const g1 = P(X, 0.74, ZB);
      const h0 = P(X, 0.6, ZF);
      const h1 = P(X, 0.6, ZB);
      g.poly([g0.sx, g0.sy, g1.sx, g1.sy, h1.sx, h1.sy, h0.sx, h0.sy]).fill({ color: 0x2c1c0e });
      g.moveTo(g0.sx, g0.sy).lineTo(g1.sx, g1.sy).stroke({ width: 1.6, color: GILT, alpha: 0.75 });
      g.moveTo(h0.sx, h0.sy).lineTo(h1.sx, h1.sy).stroke({ width: 1.2, color: GILT, alpha: 0.55 });
      for (let i = 0; i < 44; i++) {
        const z = ZF + ((ZB - ZF) * (i + 0.5)) / 44;
        const a = P(X, 0.72, z);
        const b = P(X, 0.62, z);
        g.moveTo(a.sx, a.sy).lineTo(b.sx, b.sy).stroke({ width: 1, color: GILT, alpha: 0.2 });
      }
      for (let i = 0; i < zs.length; i++) {
        // the columns that carry the gallery
        const b = P(X, 0, zs[i]);
        const t = P(X, 0.6, zs[i]);
        const cw = 18 * b.s;
        g.rect(b.sx - cw / 2, t.sy, cw, b.sy - t.sy).fill({ color: 0x2e1e0f });
        g.rect(b.sx - (side * cw) / 2 - (side > 0 ? cw * 0.2 : 0), t.sy, cw * 0.2, b.sy - t.sy).fill({ color: WARM, alpha: 0.22 });
        g.rect(b.sx - cw * 0.75, t.sy, cw * 1.5, Math.max(2, 9 * b.s)).fill({ color: GILT, alpha: 0.7 });
        g.rect(b.sx - cw * 0.65, b.sy - Math.max(2, 6 * b.s), cw * 1.3, Math.max(2, 6 * b.s)).fill({ color: GILT, alpha: 0.4 });
      }
    }
    // ---- the stage: boards running to the back wall, two risers for the winds and the percussion
    {
      const fl = P(-XW, 0, ZF);
      const fr = P(XW, 0, ZF);
      g.poly([fl.sx, fl.sy, fr.sx, fr.sy, br.sx, br.sy, bl.sx, bl.sy]).fill({ color: 0x30200f, alpha: 0.6 });
      for (let i = 0; i <= 26; i++) {
        const x = -XW + (i * 2 * XW) / 26;
        const a = P(x, 0, ZF);
        const b = P(x, 0, ZB);
        g.moveTo(a.sx, a.sy).lineTo(b.sx, b.sy).stroke({ width: 1, color: 0x050302, alpha: 0.42 });
      }
      // (the mix seats winds and brass behind the strings at z 0.5 to 0.57, the percussion from 0.69)
      for (const [z, half] of [[0.455, 0.8], [0.64, 0.7]] as [number, number][]) {
        const a = P(-half, 0, z);
        const b = P(half, 0, z);
        const a2 = P(-half, 0.03, z);
        g.rect(a.sx, a2.sy, b.sx - a.sx, a.sy - a2.sy).fill({ color: 0x1a0f07, alpha: 0.75 });
        g.rect(a.sx, a2.sy, b.sx - a.sx, 1).fill({ color: WARM, alpha: 0.17 });
      }
    }
    k.bg.addChild(g);
    // lamplight on the back wall
    const wallGlow = additive(k.tex.glow, LAMP, 0.1);
    const wc = P(0, 0.85, ZB);
    wallGlow.position.set(wc.sx, wc.sy);
    wallGlow.scale.set(((br.sx - bl.sx) * 1.5) / 256, ((bl.sy - tl.sy) * 1.7) / 256);
    k.bg.addChild(wallGlow);
    this.wallGlow = wallGlow;
    // the light on the boards
    const sheen = additive(k.tex.glow, 0xffb86a, 0.14);
    const sp = P(0, 0, 0.42);
    sheen.position.set(sp.sx, sp.sy);
    sheen.scale.set((w * 1.15) / 256, (h * 0.5) / 256);
    k.bg.addChild(sheen);
    this.sheen = sheen;
  }

  lights(k: SceneKit): void {
    const { w, h } = k;
    const P = k.project;
    // chandeliers: a ring of candles under a gilt crown, each with its pool of light
    for (const [x, y, z] of [[-0.6, 1.04, 0.2], [0.6, 1.04, 0.2], [-0.52, 1.2, 0.95], [0.52, 1.2, 0.95]] as [number, number, number][]) {
      const p = P(x, y, z);
      const top = P(x, 1.75, z);
      const r = 46 * p.s;
      const body = new Graphics();
      body.moveTo(p.sx, top.sy).lineTo(p.sx, p.sy - r * 0.5).stroke({ width: 1, color: GILT, alpha: 0.5 });
      body.ellipse(p.sx, p.sy, r, r * 0.26).stroke({ width: Math.max(1, 2.4 * p.s), color: GILT, alpha: 0.8 });
      body.ellipse(p.sx, p.sy - r * 0.34, r * 0.55, r * 0.15).stroke({ width: Math.max(1, 1.8 * p.s), color: GILT, alpha: 0.7 });
      body.moveTo(p.sx - r * 0.55, p.sy - r * 0.34).lineTo(p.sx, p.sy - r * 0.62).lineTo(p.sx + r * 0.55, p.sy - r * 0.34).stroke({ width: 1, color: GILT, alpha: 0.5 });
      body.circle(p.sx, p.sy + r * 0.42, Math.max(1.5, 3.5 * p.s)).fill({ color: GILT, alpha: 0.85 });
      const cone = new Sprite(k.tex.ray);
      cone.anchor.set(0.5, 0);
      cone.position.set(p.sx, p.sy);
      cone.width = r * 5;
      cone.height = h * 0.55;
      cone.tint = LAMP;
      cone.alpha = 0.04;
      cone.blendMode = "add";
      const glow = additive(k.tex.glow, LAMP, 0.3);
      glow.position.set(p.sx, p.sy);
      glow.scale.set((r * 7) / 256);
      const flames: Sprite[] = [];
      for (let i = 0; i < 9; i++) {
        const a = (i / 9) * Math.PI * 2;
        const fx = p.sx + Math.cos(a) * r;
        const fy = p.sy + Math.sin(a) * r * 0.26;
        const f = new Sprite(k.tex.flame);
        f.anchor.set(0.5, 0.9);
        f.position.set(fx, fy - 2 * p.s);
        f.scale.set(0.2 * p.s);
        f.tint = WARM;
        f.blendMode = "add";
        flames.push(f);
      }
      k.atmosphere.addChild(cone, glow, body, ...flames);
      this.chandeliers.push({ glow, cone, flames, phase: x * 5.3 + z * 2.9 });
    }
    // sconces under the gallery, one at each column
    for (const side of [-1, 1]) {
      for (const z of [0.05, 0.4, 0.75, 1.1, 1.45]) {
        const p = P(side * 1.29, 0.44, z);
        const glow = additive(k.tex.glow, LAMP, 0.3);
        glow.position.set(p.sx, p.sy);
        glow.scale.set((84 * p.s) / 256);
        const flame = new Sprite(k.tex.flame);
        flame.anchor.set(0.5, 0.9);
        flame.position.set(p.sx, p.sy);
        flame.scale.set(0.3 * p.s);
        flame.tint = WARM;
        flame.blendMode = "add";
        const arm = new Graphics().moveTo(p.sx + side * 7 * p.s, p.sy + 9 * p.s).quadraticCurveTo(p.sx, p.sy + 12 * p.s, p.sx, p.sy + 2 * p.s)
          .stroke({ width: Math.max(1, 1.6 * p.s), color: GILT, alpha: 0.75 });
        k.atmosphere.addChild(arm, glow, flame);
        this.sconces.push({ glow, flame, phase: (side + 2) * 2.3 + z * 6.1 });
      }
    }
    // warm haze in the air above the orchestra
    for (let i = 0; i < 4; i++) {
      const s = additive(k.tex.mist, 0xffb060, 0.03);
      const p = P(-0.9 + i * 0.6, 0.45, 0.3 + (i % 2) * 0.5);
      s.position.set(p.sx, p.sy);
      s.scale.set((w * 0.55) / 256, (h * 0.2) / 256);
      k.atmosphere.addChild(s);
      this.haze.push({ s, base: p.sx, rate: (i % 2 ? 1 : -1) * (0.03 + i * 0.008) });
    }
  }

  update(f: SceneFrame): void {
    const ml = f.masterLevel;
    // lamplight that brightens with the orchestra
    const target = mix(LAMP, WARM, Math.min(1, ml * 0.7 + (f.role === "climax" ? 0.3 : 0)));
    this.mood = mix(this.mood, target, Math.min(1, f.dt * 1.2));
    for (const c of this.chandeliers) {
      const fl = 0.9 + 0.06 * Math.sin(f.clock * 5.3 + c.phase) + 0.04 * Math.sin(f.clock * 13.1 + c.phase * 1.7);
      c.glow.alpha = q64(0.24 * fl + 0.22 * ml);
      c.cone.alpha = q64(4 * (0.03 + 0.05 * ml)) / 4;
      for (let i = 0; i < c.flames.length; i++) c.flames[i].alpha = q64(0.8 + 0.2 * Math.sin(f.clock * 8.7 + c.phase + i * 2.4));
    }
    for (const s of this.sconces) {
      const fl = q64(0.86 + 0.09 * Math.sin(f.clock * 8.3 + s.phase) + 0.05 * Math.sin(f.clock * 21.1 + s.phase * 2.3));
      s.flame.alpha = fl;
      s.glow.alpha = q64(0.24 * fl + 0.1 * ml);
    }
    for (const n of this.niches) n.alpha = q64(0.16 + 0.14 * ml);
    if (this.wallGlow) this.wallGlow.alpha = q64(4 * (0.08 + 0.1 * ml)) / 4;
    if (this.sheen) {
      this.sheen.tint = this.mood;
      this.sheen.alpha = q64(0.1 + 0.16 * ml);
    }
    for (const m of this.haze) {
      m.s.x = Math.round(m.base + Math.sin(f.clock * m.rate) * this.w * 0.06);
      m.s.alpha = q64(4 * (0.025 + 0.03 * ml)) / 4;
    }
  }
}

// ================================================================================================ the studio
const STEEL = 0xaab4c0;

class Studio extends BaseScene implements Scene {
  readonly id = "studio" as const;
  readonly style: SceneStyle = {
    edge: STEEL, label: 0xe6e8ec, caseDark: 0x0c0e12, caseLit: 0x20252d, pipeFoot: 0x232830, pipeBody: 0x2c323b, pipeShine: 0xdfe6f0,
    pipeShade: 0x050608, pipeMouth: 0x050608, pipeTop: 0x101318, towerFill: 0x0c0e12, towerArch: 0x141820, towerWindow: 0x12151b,
    belfry: "frame", riser: 0x14171c, hood: 0x0d0f13,
  };
  mood = 0xdfe6f0;
  private lamps: Sprite[] = [];
  private wash: Sprite | null = null;

  backdrop(k: SceneKit): void {
    const { w, h } = k;
    const P = k.project;
    this.lamps = [];
    k.bg.addChild(gradient([[0, "#06070a"], [0.3, "#0d1014"], [0.5, "#14181e"], [0.56, "#0e1115"], [0.85, "#090a0d"], [1, "#050608"]], w, h, this.made));
    const g = new Graphics();
    const ZB = 1.75;
    const XW = 1.32;
    const bl = P(-XW, 0, ZB);
    const br = P(XW, 0, ZB);
    const tl = P(-XW, 1.6, ZB);
    // the back wall: tall acoustic panels
    g.rect(bl.sx, tl.sy, br.sx - bl.sx, bl.sy - tl.sy).fill({ color: 0x0f1216, alpha: 0.9 }).stroke({ width: 1, color: STEEL, alpha: 0.14 });
    for (let i = 0; i < 9; i++) {
      const x0 = P(-XW + (i + 0.12) * ((2 * XW) / 9), 0, ZB).sx;
      const x1 = P(-XW + (i + 0.88) * ((2 * XW) / 9), 0, ZB).sx;
      const y0 = P(0, 1.42, ZB).sy;
      const y1 = P(0, 0.2, ZB).sy;
      g.roundRect(x0, y0, x1 - x0, y1 - y0, 3).fill({ color: i % 2 ? 0x151920 : 0x12161b }).stroke({ width: 1, color: STEEL, alpha: 0.1 });
    }
    // side walls, as two lines each
    for (const side of [-1, 1]) {
      for (const y of [0, 1.6]) {
        const a = P(side * XW, y, -0.3);
        const b = P(side * XW, y, ZB);
        g.moveTo(a.sx, a.sy).lineTo(b.sx, b.sy).stroke({ width: 1, color: STEEL, alpha: 0.12 });
      }
    }
    // the floor: a grid
    for (let i = 0; i <= 22; i++) {
      const x = -XW + (i * 2 * XW) / 22;
      const a = P(x, 0, -0.3);
      const b = P(x, 0, ZB);
      g.moveTo(a.sx, a.sy).lineTo(b.sx, b.sy).stroke({ width: 1, color: STEEL, alpha: 0.055 });
    }
    for (let i = 0; i < 16; i++) {
      const z = -0.3 + (i / 16) ** 1.3 * 2.05;
      const a = P(-XW, 0, z);
      const b = P(XW, 0, z);
      g.moveTo(a.sx, a.sy).lineTo(b.sx, b.sy).stroke({ width: 1, color: STEEL, alpha: 0.03 + 0.05 * a.s });
    }
    k.bg.addChild(g);
    const wash = additive(k.tex.glow, 0xdfe6f0, 0.05);
    const c = P(0, 0, 0.45);
    wash.position.set(c.sx, c.sy);
    wash.scale.set((w * 1.1) / 256, (h * 0.45) / 256);
    k.bg.addChild(wash);
    this.wash = wash;
  }

  lights(k: SceneKit): void {
    const { h } = k;
    // two soft lights high on the sides
    for (const side of [-1, 1]) {
      const p = k.project(side * 0.95, 1.5, 0.5);
      const lamp = additive(k.tex.glow, 0xdfe6f0, 0.12);
      lamp.position.set(p.sx, p.sy);
      lamp.scale.set((h * 0.9) / 256, (h * 0.5) / 256);
      const box = new Graphics().roundRect(p.sx - 46 * p.s, p.sy - 9 * p.s, 92 * p.s, 18 * p.s, 3).fill({ color: 0xdfe6f0, alpha: 0.5 }).stroke({ width: 1, color: STEEL, alpha: 0.5 });
      k.atmosphere.addChild(lamp, box);
      this.lamps.push(lamp);
    }
  }

  update(f: SceneFrame): void {
    const ml = f.masterLevel;
    for (const l of this.lamps) l.alpha = q64(0.1 + 0.06 * ml);
    if (this.wash) this.wash.alpha = q64(4 * (0.04 + 0.06 * ml)) / 4;
  }
}

export function makeScene(id: string): Scene {
  return id === "hall" ? new Hall() : id === "studio" ? new Studio() : new Nave();
}

/** What a scene is called: on the loading screen's button and in the library. */
export const SCENE_NAME: Record<SceneId, string> = { nave: "the nave", hall: "the hall", studio: "the studio" };
