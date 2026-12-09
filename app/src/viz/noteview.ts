// The note view: one piano-roll lane per track, scrolling under a fixed playhead.
//
// The notes are static geometry, built lazily in tiles of 8 s: a tile is built the first time it comes into view
// (at most two per frame, so a seek never builds a screenful at once) and thrown away when 64 others were used
// more recently. A tile is one mesh: rectangles and expression shapes written straight into typed arrays, their
// colour and opacity picked from a small palette texture by their texture coordinates. Building one makes three
// arrays and no other objects, so scrolling or seeking through a long piece leaves the garbage collector idle. Each frame only places the tiles that can be seen, redraws the few notes that are sounding and
// lays bar lines, chords, sections, key changes and the motif callouts over them. All of those are found by
// binary search in tables sorted by start, so a frame costs the same in a 2-minute loop and a 30-minute symphony.
// A loop scrolls seamlessly: the same tile is shown once per pass that is in view.
// Whatever scrolls (bar lines, tiles, the sounding notes, labels and their plates) sits in two containers that
// are Pixi render groups: a frame moves the two groups and nothing inside them, so Pixi recomputes two transforms
// instead of several hundred, and a label or a line is touched only when it enters or leaves the view. Rectangles
// are pooled sprites; label sizes are measured once. A frame allocates next to nothing, which keeps the garbage
// collector (and with it the page's memory) quiet while the music plays.
import { BufferImageSource, Container, Graphics, Mesh, MeshGeometry, Sprite, Text, Texture } from "pixi.js";
import { activeLo, exprAt, lowerBound, motifTag, noteIntensity, spanHi, spanLo, startedHi, upperBound, wrap } from "../core/timeline";
import type { Note, Piece } from "../data/types";
import { PALETTE, type Textures, hex, mix } from "./textures";

const U = 100; // local units per second in the static geometry
const STRIP = 22; // the chord/section strip above the lanes
const TILE = 8; // seconds of notes per tile
const MAX_TILES = 64; // tiles kept built (512 s of notes)
const BUILDS_PER_FRAME = 2;
export const MAX_VIEW = 120; // the widest zoom, in seconds

export interface NoteFrame {
  t: number;
  gains: number[];
  activeMotifs: number[];
}

interface Tile {
  geom: MeshGeometry;
  used: number; // the frame it was last shown in
}

const PALETTE_W = 128; // colours the palette holds: a piece's tracks and gold

/** The tiles' paint: texel (c, a) is colour c at opacity a / 255, premultiplied. A shape whose corners all carry
 * that texel's coordinates is filled with it, so one mesh holds shapes of every colour and opacity.
 * There is one palette texture for the app, repainted for the piece on stage. (A texture of its own per piece would
 * have to be destroyed with the piece, while Pixi's mesh shader still holds the last one it drew with.) The unit
 * prepared behind the one that plays belongs to the same piece, so it paints the same colours. */
let palette: { texture: Texture; data: Uint8Array } | null = null;

function usePalette(colours: number[]): Texture {
  if (colours.length > PALETTE_W) throw new Error(`the note view paints at most ${PALETTE_W - 1} tracks; this piece has ${colours.length - 1}`);
  if (!palette) {
    const data = new Uint8Array(PALETTE_W * 256 * 4);
    palette = { data, texture: new Texture({ source: new BufferImageSource({ resource: data, width: PALETTE_W, height: 256, alphaMode: "premultiplied-alpha", scaleMode: "nearest" }) }) };
  }
  const data = palette.data;
  let changed = false;
  for (let a = 0; a < 256; a++) {
    for (let c = 0; c < colours.length; c++) {
      const o = (a * PALETTE_W + c) * 4;
      const r = Math.round((((colours[c] >> 16) & 255) * a) / 255);
      const g = Math.round((((colours[c] >> 8) & 255) * a) / 255);
      const b = Math.round(((colours[c] & 255) * a) / 255);
      if (data[o] !== r || data[o + 1] !== g || data[o + 2] !== b || data[o + 3] !== a) changed = true;
      data[o] = r;
      data[o + 1] = g;
      data[o + 2] = b;
      data[o + 3] = a;
    }
  }
  if (changed) palette.texture.source.update();
  return palette.texture;
}

/** Triangles for one tile, written into arrays that grow as needed and are reused from tile to tile. */
class Shapes {
  private pos = new Float32Array(8192);
  private uv = new Float32Array(8192);
  private idx = new Uint32Array(8192);
  private nv = 0;
  private ni = 0;

  constructor(private colours: number) {}

  reset(): void {
    this.nv = 0;
    this.ni = 0;
  }

  private room(verts: number, indices: number): void {
    if ((this.nv + verts) * 2 > this.pos.length) {
      const n = Math.max(this.pos.length * 2, (this.nv + verts) * 2);
      const pos = new Float32Array(n);
      pos.set(this.pos);
      this.pos = pos;
      const uv = new Float32Array(n);
      uv.set(this.uv);
      this.uv = uv;
    }
    if (this.ni + indices > this.idx.length) {
      const idx = new Uint32Array(Math.max(this.idx.length * 2, this.ni + indices));
      idx.set(this.idx);
      this.idx = idx;
    }
  }

  private vertex(x: number, y: number, u: number, v: number): void {
    const o = this.nv * 2;
    this.pos[o] = x;
    this.pos[o + 1] = y;
    this.uv[o] = u;
    this.uv[o + 1] = v;
    this.nv++;
  }

  rect(x: number, y: number, w: number, h: number, colour: number, alpha: number): void {
    this.room(4, 6);
    const u = (colour + 0.5) / this.colours;
    const v = (Math.round(alpha * 255) + 0.5) / 256;
    const b = this.nv;
    this.vertex(x, y, u, v);
    this.vertex(x + w, y, u, v);
    this.vertex(x + w, y + h, u, v);
    this.vertex(x, y + h, u, v);
    const i = this.ni;
    this.idx[i] = b;
    this.idx[i + 1] = b + 1;
    this.idx[i + 2] = b + 2;
    this.idx[i + 3] = b;
    this.idx[i + 4] = b + 2;
    this.idx[i + 5] = b + 3;
    this.ni += 6;
  }

  /** A band around the line y = mid whose half height changes along x: columns [x, halfHeight, x, halfHeight, ...]. */
  band(cols: number[], mid: number, colour: number, alpha: number): void {
    const n = cols.length / 2;
    this.room(n * 2, (n - 1) * 6);
    const u = (colour + 0.5) / this.colours;
    const v = (Math.round(alpha * 255) + 0.5) / 256;
    const b = this.nv;
    for (let k = 0; k < n; k++) {
      this.vertex(cols[2 * k], mid - cols[2 * k + 1], u, v);
      this.vertex(cols[2 * k], mid + cols[2 * k + 1], u, v);
    }
    for (let k = 0; k < n - 1; k++) {
      const a = b + 2 * k;
      const i = this.ni;
      this.idx[i] = a;
      this.idx[i + 1] = a + 2;
      this.idx[i + 2] = a + 3;
      this.idx[i + 3] = a;
      this.idx[i + 4] = a + 3;
      this.idx[i + 5] = a + 1;
      this.ni += 6;
    }
  }

  get empty(): boolean {
    return this.ni === 0;
  }

  geometry(): MeshGeometry {
    return new MeshGeometry({ positions: this.pos.slice(0, this.nv * 2), uvs: this.uv.slice(0, this.nv * 2), indices: this.idx.slice(0, this.ni) });
  }
}

/** Rectangles for one frame, as sprites of a white texel from a pool: place them between begin() and end(). A
 * sprite that is not needed stays in the scene at alpha 0 (hiding it would make Pixi rebuild the group's draw
 * list every time a note starts or ends). */
class Rects {
  private sprites: Sprite[] = [];
  private n = 0;
  private shown = 0;

  constructor(private parent: Container, private tex: Texture) {}

  begin(): void {
    this.n = 0;
  }

  add(x: number, y: number, w: number, h: number, colour: number, alpha: number): void {
    let s = this.sprites[this.n];
    if (!s) {
      s = new Sprite(this.tex);
      this.parent.addChild(s);
      this.sprites.push(s);
    }
    this.n++;
    s.position.set(x, y);
    s.width = w;
    s.height = h;
    s.tint = colour;
    s.alpha = alpha;
  }

  end(): void {
    for (let i = this.n; i < this.shown; i++) this.sprites[i].alpha = 0;
    this.shown = this.n;
  }
}

interface Label {
  text: Text;
  w: number; // measured once per string (asking Pixi every frame builds a style key each time)
  h: number;
  sx: number; // screen x where it was placed this frame
  show: boolean; // placed this frame (applied to the Text once, in end(): toggling it twice a frame would make Pixi
  // rebuild the group's draw list and every text's cache key each frame)
  flag: boolean; // the state its style was last set for (a chord sounding now, a statement's bold face)
  stamp: number; // the frame it was last asked for
}

/** Text objects for the labels in view, reused as items scroll in and out: a piece may have thousands of chords,
 * the screen shows a few dozen. */
class Labels {
  private free: Label[] = [];
  private used = new Map<number, Label>();
  private list: Label[] = []; // the labels asked for this frame: the first `n` entries (the array is never emptied:
  private n = 0; // an emptied array gives its storage back and grows again every frame)
  private frame = 0;

  constructor(private parent: Container, private make: () => Text) {}

  begin(): void {
    this.frame++;
    this.n = 0;
  }

  /** The label of item `key`, not shown until the caller sets `show`. */
  get(key: number, text: string): Label {
    let lb = this.used.get(key);
    if (!lb) {
      lb = this.free.pop();
      if (!lb) {
        const t = this.make();
        this.parent.addChild(t);
        lb = { text: t, w: 0, h: 0, sx: 0, show: false, flag: false, stamp: 0 };
      }
      if (lb.text.text !== text) {
        lb.text.text = text;
        this.measure(lb);
      }
      this.used.set(key, lb);
    }
    if (lb.stamp !== this.frame) {
      lb.stamp = this.frame;
      lb.show = false;
      this.list[this.n++] = lb;
    }
    return lb;
  }

  measure(lb: Label): void {
    lb.w = lb.text.width;
    lb.h = lb.text.height;
  }

  end(): void {
    for (let i = 0; i < this.n; i++) {
      const lb = this.list[i];
      if (lb.text.visible !== lb.show) lb.text.visible = lb.show;
    }
    if (this.n === this.used.size) return;
    for (const key of this.used.keys()) {
      const lb = this.used.get(key)!;
      if (lb.stamp === this.frame) continue;
      if (lb.text.visible) lb.text.visible = false;
      this.free.push(lb);
      this.used.delete(key);
    }
  }

  /** The right edge of the labels placed this frame that cover screen [x0, x1]; -Infinity if none does. */
  rightOf(x0: number, x1: number): number {
    let right = -Infinity;
    for (let i = 0; i < this.n; i++) {
      const lb = this.list[i];
      if (lb.show && x0 < lb.sx + lb.w + 6 && x1 > lb.sx - 4) right = Math.max(right, lb.sx + lb.w);
    }
    return right;
  }

  /** Does a label placed this frame cover screen [x0, x1]? */
  overlaps(x0: number, x1: number): boolean {
    for (let i = 0; i < this.n; i++) {
      const lb = this.list[i];
      if (lb.show && x0 < lb.sx + lb.w + 6 && x1 > lb.sx - 4) return true;
    }
    return false;
  }
}

export class NoteView {
  readonly container = new Container();
  private lanesBg = new Graphics();
  // what scrolls under the shade of the past: lines, bands, tiles, sounding notes; and over it: plates and labels.
  // Their children sit at x = time * pixels per second; a frame only moves the two groups.
  private scrollA = new Container({ isRenderGroup: true });
  private scrollB = new Container({ isRenderGroup: true });
  private grid: Rects; // bar and beat lines
  private marks: Rects; // section and key lines
  private lines = new Float64Array(4096); // this frame's bar and beat lines: time, alpha, time, alpha, ...
  private linesWas = new Float64Array(0); // and the ones the sprites are placed for
  private linesN = -1;
  private linesPps = 0;
  private linesTall = 0;
  private roll = new Container(); // the tiles
  private activeBands: Rects;
  private active: Rects;
  private sparkLayer = new Container();
  private shade: Sprite; // the past, dimmed
  private labelBacks: Rects;
  private muteShade = new Graphics();
  private playhead = new Graphics();
  private playheadAt = [NaN, NaN, NaN]; // x, y and height it was drawn for
  private trackCol: number[];
  private trackBright: number[];
  private placed = new Float64Array(3 * 256); // motif label plates this frame: x0, x1, y
  private headGlow: Sprite;
  private sparks: Sprite[] = [];
  private chordLabels: Labels;
  private motifLabels: Labels;
  private sectionLabels: Labels;
  private keyLabels: Labels;
  private sectionText: string[];
  private chordText: string[];
  private motifText: string[];
  private sparkN = 0;
  private sparkShown = 0;
  private tiles = new Map<number, Tile>();
  private shownTiles = new Map<number, { mesh: Mesh; stamp: number }>(); // (pass, tile) -> its mesh
  private pool: Mesh[] = [];
  private palette: Texture;
  private gold: number; // the palette's index of gold (the tracks' colours come before it)
  private shapes: Shapes;
  private blank: MeshGeometry; // what a pooled mesh holds
  private cols: number[] = [];
  private tileReach: Float64Array; // per tile: how far (s) its notes and bands extend
  private tileReachMax: Float64Array; // running maximum of tileReach
  private nTiles: number;
  private frameNo = 0;
  private x0 = 0;
  private y0 = 0;
  private w = 1;
  private h = 1;
  private laneH = 10;
  private playX = 0;
  private visible = 14; // seconds across the view
  private pps = 100; // pixels per second
  private muteSig = "";
  private laneTop: number[] = [];
  private motifOrder: Int32Array; // motif -> rank: statements are labelled before the others

  constructor(private piece: Piece, tex: Textures) {
    this.headGlow = new Sprite(tex.glow);
    this.headGlow.anchor.set(0.5);
    this.headGlow.blendMode = "add";
    this.headGlow.tint = PALETTE.gold;
    const layer = (parent: Container) => parent.addChild(new Container());
    this.grid = new Rects(layer(this.scrollA), tex.white);
    this.marks = new Rects(layer(this.scrollA), tex.white);
    this.activeBands = new Rects(layer(this.scrollA), tex.white);
    this.scrollA.addChild(this.roll);
    this.active = new Rects(layer(this.scrollA), tex.white);
    this.labelBacks = new Rects(layer(this.scrollB), tex.white);
    const labelLayer = layer(this.scrollB);
    this.shade = new Sprite(tex.white);
    this.shade.tint = 0x000000;
    this.shade.alpha = 0.34;
    this.trackCol = piece.tracks.map((t) => hex(t.colour));
    this.trackBright = this.trackCol.map((c) => mix(c, 0xffffff, 0.5));
    this.palette = usePalette([...this.trackCol, PALETTE.gold]);
    this.gold = this.trackCol.length;
    this.shapes = new Shapes(PALETTE_W);
    this.blank = new MeshGeometry({ positions: new Float32Array(6), uvs: new Float32Array(6), indices: new Uint32Array([0, 1, 2]) });
    this.container.addChild(this.lanesBg, this.scrollA, this.shade, this.muteShade, this.scrollB, this.sparkLayer, this.playhead, this.headGlow);
    const style = (size: number, fill: number, weight = "500") =>
      ({ fontFamily: "Inter, sans-serif", fontSize: size, fill, fontWeight: weight as "500", letterSpacing: 0.3, padding: 3 });
    const res = Math.min(2, window.devicePixelRatio || 1);
    const text = (st: object, ax: number, ay: number) => () => {
      const t = new Text({ text: "", style: st, resolution: res });
      t.anchor.set(ax, ay);
      t.visible = false;
      return t;
    };
    this.chordLabels = new Labels(labelLayer, text(style(11, 0xcfc6b2), 0, 0.5));
    this.motifLabels = new Labels(labelLayer, text(style(10, 0xd9c48c, "500"), 0, 1));
    this.sectionLabels = new Labels(labelLayer, text({ ...style(11, 0xeadfc6, "600"), fontFamily: "Cinzel, serif", letterSpacing: 1 }, 0, 0.5));
    this.keyLabels = new Labels(labelLayer, text(style(10, PALETTE.gold, "600"), 0, 0));
    this.motifOrder = Int32Array.from(piece.motifs, (m) => (m.kind === "statement" ? 0 : 1));
    this.sectionText = piece.sections.map((sec) => (sec.letter ? `${sec.letter} · ${sec.title}` : sec.title));
    this.chordText = piece.harmony.map((c) => c.label + c.slash);
    this.motifText = piece.motifs.map((co) => motifTag(co, piece.headCell));
    for (let i = 0; i < 96; i++) {
      const sp = new Sprite(tex.core);
      sp.anchor.set(0.5);
      sp.blendMode = "add";
      sp.alpha = 0;
      this.sparks.push(sp);
      this.sparkLayer.addChild(sp);
    }
    // how far each tile's content reaches, so a tile is shown exactly while something of it is in view
    this.nTiles = Math.max(1, Math.ceil(piece.length / TILE));
    this.tileReach = new Float64Array(this.nTiles).fill(-Infinity);
    const reach = (start: number, end: number) => {
      const k = Math.min(this.nTiles - 1, Math.max(0, Math.floor(start / TILE)));
      if (end > this.tileReach[k]) this.tileReach[k] = end;
    };
    for (const n of piece.notes) reach(n.start, n.start + Math.max(n.duration, 6 / U) + 0.05);
    for (const m of piece.motifs) reach(m.start, m.end);
    this.tileReachMax = new Float64Array(this.nTiles);
    let mx = -Infinity;
    for (let k = 0; k < this.nTiles; k++) this.tileReachMax[k] = mx = Math.max(mx, this.tileReach[k]);
  }

  get visibleSeconds(): number {
    return this.visible;
  }

  /** Free everything the view made (when another piece or unit takes its place). */
  destroy(): void {
    this.container.destroy({ children: true, context: true });
    for (const t of this.tiles.values()) t.geom.destroy(true);
    this.tiles.clear();
    this.shownTiles.clear();
    this.pool = [];
    this.blank.destroy(true);
  }

  /** The widest zoom: the whole unit if it is short, two minutes otherwise. */
  get maxSeconds(): number {
    return Math.min(this.piece.length, MAX_VIEW);
  }

  setZoom(seconds: number): void {
    this.visible = Math.min(this.maxSeconds, Math.max(3, seconds));
    this.pps = this.w / this.visible;
  }

  /** Screen x of the playhead (fraction of the roll width). */
  private get playFrac(): number {
    return this.visible >= this.piece.length - 0.01 ? 0.12 : 0.28;
  }

  layout(x: number, y: number, w: number, h: number): void {
    this.x0 = x;
    this.y0 = y;
    this.w = w;
    this.h = h;
    this.container.position.set(0, 0);
    const n = this.piece.tracks.length;
    this.laneH = (h - STRIP) / n;
    this.laneTop = this.piece.tracks.map((_, i) => y + STRIP + i * this.laneH);
    this.setZoom(this.visible);
    this.drawLanes();
    // the tiles were drawn for the old lane heights: build them again as they come into view
    for (const sh of this.shownTiles.values()) this.release(sh.mesh);
    this.shownTiles.clear();
    for (const t of this.tiles.values()) t.geom.destroy(true);
    this.tiles.clear();
    this.muteSig = "";
  }

  laneRect(i: number): { y: number; h: number } {
    return { y: this.laneTop[i], h: this.laneH };
  }

  private pitchY(i: number, pitch: number, nh: number): number {
    const t = this.piece.tracks[i];
    let [lo, hi] = t.pitchRange;
    if (hi - lo < 7) {
      const c = (lo + hi) / 2;
      lo = c - 3.5;
      hi = c + 3.5;
    }
    const pad = 2;
    const u = (pitch - lo) / (hi - lo);
    return this.laneTop[i] - this.y0 + pad + (1 - u) * (this.laneH - 2 * pad - nh);
  }

  private noteH(v: number): number {
    const base = Math.min(6, Math.max(2, this.laneH * 0.26));
    return base * (0.55 + 0.45 * (v / 127));
  }

  private drawLanes(): void {
    const g = this.lanesBg;
    g.clear();
    const { x0, y0, w, h } = this;
    g.rect(x0, y0, w, h).fill({ color: 0x05080d, alpha: 0.97 });
    g.rect(x0, y0, w, STRIP).fill({ color: 0x0a0f16, alpha: 1 });
    const tracks = this.piece.tracks;
    for (let i = 0; i < tracks.length; i++) {
      const yy = this.laneTop[i];
      if (i % 2 === 0) g.rect(x0, yy, w, this.laneH).fill({ color: 0xffffff, alpha: 0.018 });
      if (i > 0 && tracks[i - 1].family !== tracks[i].family) {
        g.rect(x0, yy, w, 1).fill({ color: hex(tracks[i].colour), alpha: 0.22 });
      }
    }
    g.rect(x0, y0 + STRIP - 1, w, 1).fill({ color: PALETTE.gold, alpha: 0.2 });
  }

  // ---------------------------------------------------------------------------------------------- tiles
  /** The static geometry of tile k: the motif bands and notes that start in [k * TILE, (k + 1) * TILE), with x in U
   * from the tile's start (a note may reach past the tile's end; nothing clips it). */
  private buildTile(k: number): MeshGeometry {
    const c = this.shapes;
    c.reset();
    const { piece } = this;
    const t0 = k * TILE;
    const t1 = t0 + TILE;
    const last = k === this.nTiles - 1;
    const gold = this.gold;
    // motif bands behind the notes
    const [m0, m1] = [lowerBound(piece.spans.motifs.start, t0), last ? piece.motifs.length : lowerBound(piece.spans.motifs.start, t1)];
    for (let mi = m0; mi < m1; mi++) {
      const co = piece.motifs[mi];
      const stmt = co.kind === "statement";
      for (const i of co.lanes) {
        const yy = this.laneTop[i] - this.y0;
        c.rect((co.start - t0) * U, yy + 0.5, (co.end - co.start) * U, this.laneH - 1, gold, stmt ? 0.075 : 0.045);
        c.rect((co.start - t0) * U, yy + 0.5, (co.end - co.start) * U, 1, gold, stmt ? 0.45 : 0.25);
      }
    }
    // the notes; expression curves shape the thickness of held notes
    const [n0, n1] = [lowerBound(piece.noteStart, t0), last ? piece.notes.length : lowerBound(piece.noteStart, t1)];
    const cols = this.cols;
    for (let ni = n0; ni < n1; ni++) {
      const n = piece.notes[ni];
      const nh = this.noteH(n.velocity);
      const yy = this.pitchY(n.track, n.pitch, nh);
      const x = (n.start - t0) * U;
      const wN = Math.max(n.duration * U, 6);
      const alpha = 0.38 + 0.5 * (n.velocity / 127);
      if (n.motif >= 0 || n.cell >= 0) c.rect(x - 1.5, yy - 1.2, wN + 3, nh + 2.4, gold, n.motif >= 0 ? 0.75 : 0.4);
      if (n.expr && n.duration > 0.3) {
        const steps = Math.min(24, Math.max(4, Math.round(n.duration * 3)));
        cols.length = 0;
        for (let s = 0; s <= steps; s++) {
          const tr = (s / steps) * n.duration;
          cols.push(x + tr * U, (nh * (0.45 + 0.75 * exprAt(n.expr, tr))) / 2);
        }
        c.band(cols, yy + nh / 2, n.track, alpha);
      } else c.rect(x, yy, wN, nh, n.track, alpha);
    }
    return c.geometry();
  }

  private release(g: Mesh): void {
    g.visible = false;
    g.geometry = this.blank; // so a tile's geometry can be destroyed while a pooled mesh waits
    this.pool.push(g);
  }

  /** Place the tiles of every pass that is in view (at their time in the scrolling group); build missing ones, a
   * few per frame. */
  private placeTiles(tA: number, tB: number): void {
    const L = this.piece.length;
    const loop = this.piece.loop;
    this.frameNo++;
    let builds = 0;
    let shown = 0;
    // pass j shows the unit at offset j * L; a note can ring from the pass before into view
    const j0 = loop ? Math.floor(tA / L) - 1 : 0;
    const j1 = loop ? Math.floor(tB / L) : 0;
    for (let j = j0; j <= j1; j++) {
      const a = tA - j * L;
      const b = tB - j * L;
      if (b < 0) continue;
      const kHi = Math.min(this.nTiles - 1, Math.floor(b / TILE));
      for (let k = upperBound(this.tileReachMax, a); k <= kHi; k++) {
        if (!(this.tileReach[k] > a)) continue; // empty, or over before the view begins
        let tile = this.tiles.get(k);
        if (!tile) {
          if (builds >= BUILDS_PER_FRAME) continue; // next frame
          builds++;
          tile = { geom: this.buildTile(k), used: this.frameNo };
          this.tiles.set(k, tile);
        }
        tile.used = this.frameNo;
        const key = (j + 2) * this.nTiles + k; // one mesh per (pass, tile): passes -2..1 can be in view
        let sh = this.shownTiles.get(key);
        if (!sh) {
          let g = this.pool.pop();
          if (g) g.geometry = tile.geom;
          else {
            g = new Mesh({ geometry: tile.geom, texture: this.palette });
            this.roll.addChild(g);
          }
          g.visible = true;
          sh = { mesh: g, stamp: 0 };
          this.shownTiles.set(key, sh);
        } else if (sh.mesh.geometry !== tile.geom) sh.mesh.geometry = tile.geom;
        sh.stamp = this.frameNo;
        sh.mesh.position.set((j * L + k * TILE) * this.pps, 0);
        sh.mesh.scale.set(this.pps / U, 1);
        shown++;
      }
    }
    if (shown !== this.shownTiles.size) {
      for (const key of this.shownTiles.keys()) {
        const sh = this.shownTiles.get(key)!;
        if (sh.stamp === this.frameNo) continue;
        this.release(sh.mesh);
        this.shownTiles.delete(key);
      }
    }
    if (this.tiles.size > MAX_TILES) {
      // forget the tiles that were shown longest ago
      const old = [...this.tiles].filter(([, tl]) => tl.used !== this.frameNo).sort((x, y) => x[1].used - y[1].used);
      for (const [k, tl] of old.slice(0, this.tiles.size - MAX_TILES)) {
        tl.geom.destroy(true);
        this.tiles.delete(k);
      }
    }
  }

  /** Tiles built right now (for the Perf panel). */
  get tileCount(): number {
    return this.tiles.size;
  }

  private drawMuteShade(gains: number[]): void {
    const sig = gains.map((g) => (g < 0.01 ? "0" : g < 0.99 ? "h" : "1")).join("");
    if (sig === this.muteSig) return;
    this.muteSig = sig;
    const g = this.muteShade;
    g.clear();
    for (let i = 0; i < gains.length; i++) {
      if (gains[i] < 0.99) g.rect(this.x0, this.laneTop[i], this.w, this.laneH).fill({ color: 0x000000, alpha: gains[i] < 0.01 ? 0.62 : 0.3 });
    }
  }

  timeAtX(sx: number, tNow: number): number {
    const t = tNow + (sx - this.playX) / this.pps;
    return this.piece.loop ? wrap(t, this.piece.length) : Math.min(this.piece.length, Math.max(0, t));
  }

  contains(sx: number, sy: number): boolean {
    return sx >= this.x0 && sx <= this.x0 + this.w && sy >= this.y0 && sy <= this.y0 + this.h;
  }

  update(f: NoteFrame): void {
    const { piece } = this;
    const L = piece.length;
    const loop = piece.loop;
    const t = f.t;
    const pps = this.pps;
    this.playX = this.x0 + this.w * this.playFrac;
    const left = this.x0;
    const right = this.x0 + this.w;
    const tA = t - (this.playX - left) / pps;
    const tB = t + (right - this.playX) / pps;
    // the passes of the unit that are in view: one, or up to three of a loop (and what reaches in from the one before)
    const jA = loop ? Math.floor(tA / L) - 1 : 0;
    const jB = loop ? Math.floor(tB / L) : 0;
    // the scroll: a child at time s sits at x = s * pps in its group, on screen at ox + s * pps. Its place in the
    // group is the same number every frame, so only the groups move.
    const ox = this.playX - t * pps;
    this.scrollA.position.set(ox, this.y0);
    this.scrollB.position.set(ox, this.y0);
    this.placeTiles(tA, tB);
    // ---- shade the past, dim muted lanes
    this.shade.position.set(left, this.y0 + STRIP);
    this.shade.width = Math.max(0, this.playX - left);
    this.shade.height = this.h - STRIP;
    this.drawMuteShade(f.gains);
    // ---- bar lines and beats (1 px wide at any zoom). They sit still in their group: the lines are placed again
    // only when one enters or leaves the view (or the zoom, the pass or the layout changes).
    const g = this.grid;
    const tm = piece.time;
    const showBeats = pps > 55;
    const tall = this.h - STRIP;
    const lines = this.lines;
    let ln = 0;
    for (let j = jA; j <= jB; j++) {
      const off = j * L;
      for (let bi = Math.max(0, upperBound(tm.barT, tA - off) - 1); bi < tm.barT.length && tm.barT[bi] <= tB - off; bi++) {
        const bt = tm.barT[bi] + off;
        if (bt >= tA && bt <= tB) {
          lines[ln++] = bt;
          lines[ln++] = bi % 4 === 0 ? 0.11 : 0.06;
        }
        if (showBeats) {
          for (let q = tm.barBeat0[bi] + 1; q < tm.barBeat0[bi + 1]; q++) {
            const qt = tm.beatT[q] + off;
            if (qt >= tA && qt <= tB) {
              lines[ln++] = qt;
              lines[ln++] = 0.025;
            }
          }
        }
      }
    }
    let same = ln === this.linesN && pps === this.linesPps && tall === this.linesTall;
    for (let i = 0; same && i < ln; i += 2) if (lines[i] !== this.linesWas[i]) same = false;
    if (!same) {
      g.begin();
      for (let i = 0; i < ln; i += 2) g.add(lines[i] * pps, STRIP, 1, tall, 0xffffff, lines[i + 1]);
      g.end();
      if (this.linesWas.length < ln) this.linesWas = new Float64Array(lines.length);
      this.linesWas.set(lines.subarray(0, ln));
      this.linesN = ln;
      this.linesPps = pps;
      this.linesTall = tall;
    }
    const marks = this.marks; // section and key lines: few, placed every frame
    marks.begin();
    // sections and key changes: brighter lines through all lanes, labels in the strip
    this.sectionLabels.begin();
    this.keyLabels.begin();
    this.chordLabels.begin();
    this.motifLabels.begin();
    const sp = piece.spans;
    for (let j = jA; j <= jB; j++) {
      const off = j * L;
      for (let si = spanLo(sp.sections, tA - off - 300 / pps), s1 = spanHi(sp.sections, tB - off); si < s1; si++) {
        const sec = piece.sections[si];
        const st = sec.start + off;
        const x = ox + st * pps;
        if (x < left - 300 || x > right) continue;
        if (x >= left) marks.add(st * pps, 0, 1.5, this.h, PALETTE.gold, 0.35);
        const lb = this.sectionLabels.get(si, this.sectionText[si]);
        if (ox + (sec.end + off) * pps > left && !lb.show) {
          // at its section's start, or held at the left edge while the section plays on
          lb.show = true;
          lb.sx = Math.max(left + 6, x + 6);
          lb.text.position.set(x >= left ? st * pps + 6 : left + 6 - ox, STRIP / 2);
          lb.text.alpha = x < left ? 0.55 : 0.95;
        }
      }
      for (let i = spanLo(sp.keys, tA - off), k1 = spanHi(sp.keys, tB - off); i < k1; i++) {
        const kc = piece.keys[i];
        if (kc.start === 0) continue;
        const kt = kc.start + off;
        if (kt < tA || kt > tB) continue;
        marks.add(kt * pps, STRIP, 1, tall, PALETTE.gold, 0.5);
        const lb = this.keyLabels.get(i, kc.label);
        lb.show = true;
        lb.sx = ox + kt * pps + 4;
        lb.text.position.set(kt * pps + 4, STRIP + 2);
      }
    }
    marks.end();
    // ---- chords in the strip (hidden where they would overlap)
    let lastRight = -1e9;
    for (let j = jA; j <= jB; j++) {
      const off = j * L;
      for (let i = spanLo(sp.harmony, tA - off), c1 = spanHi(sp.harmony, tB - off); i < c1; i++) {
        const c = piece.harmony[i];
        const ct = c.start + off;
        const x = ox + ct * pps;
        const xe = ox + (c.end + off) * pps;
        if (xe < left || x > right) continue;
        const lb = this.chordLabels.get(i, this.chordText[i]);
        const px = Math.max(x + 4, left + 4);
        if (px < lastRight || px + lb.w > xe + 2 || this.sectionLabels.overlaps(px, px + lb.w)) continue;
        const isNow = t >= c.start && t < c.end;
        lb.show = true;
        lb.sx = px;
        lb.text.position.set(x >= left ? ct * pps + 4 : left + 4 - ox, STRIP / 2);
        lb.text.alpha = isNow ? 1 : 0.55;
        if (lb.flag !== isNow) {
          lb.flag = isNow;
          lb.text.style.fill = isNow ? PALETTE.gold : 0xcfc6b2;
        }
        lastRight = px + lb.w + 6;
      }
    }
    // ---- motif callouts: label at the band start (sticky at the left edge), active bands brighter
    const bands = this.activeBands;
    bands.begin();
    const backs = this.labelBacks;
    backs.begin();
    // statements first, then the others; a label that would overlap one already placed is left out
    const placed = this.placed;
    let np = 0;
    for (let rank = 0; rank < 2; rank++) {
      for (let j = jA; j <= jB; j++) {
        const off = j * L;
        for (let ci = spanLo(sp.motifs, tA - off), m1 = spanHi(sp.motifs, tB - off); ci < m1; ci++) {
          if (this.motifOrder[ci] !== rank) continue;
          const co = piece.motifs[ci];
          if (!co.lanes.length) continue;
          const mt = co.start + off;
          const xs = ox + mt * pps;
          const xe = ox + (co.end + off) * pps;
          if (xe < left || xs > right) continue;
          const stmt = co.kind === "statement";
          const lb = this.motifLabels.get(ci, this.motifText[ci]);
          if (lb.flag !== stmt) {
            lb.flag = stmt;
            lb.text.style.fontWeight = stmt ? "600" : "500";
            lb.text.style.fill = stmt ? PALETTE.gold : 0xd9c48c;
            this.motifLabels.measure(lb);
          }
          let topLane = co.lanes[0];
          for (const li of co.lanes) if (li < topLane) topLane = li;
          const isActive = f.activeMotifs.includes(ci);
          let lx = Math.min(Math.max(xs, left + 4), Math.max(left + 4, xe - lb.w));
          let ly = this.laneTop[topLane] - 0.5;
          if (stmt && topLane === 0) {
            // A label stands over its band, in the lane above. Over the first lane is the strip, and a statement
            // tends to begin where a section does: its label would lie on the section's name. It goes inside the
            // lane instead, after the label of a key change that stands at the same place.
            ly = this.laneTop[0] + lb.h + 1;
            const key = this.keyLabels.rightOf(lx, lx + lb.w);
            if (key > lx) lx = key + 8;
          }
          let clash = false;
          for (let q = 0; q < np; q += 3) if (Math.abs(placed[q + 2] - ly) < lb.h && lx < placed[q + 1] + 4 && lx + lb.w > placed[q] - 4) clash = true;
          if ((pps > 9 || stmt) && !clash && !lb.show && np + 3 <= placed.length) {
            const gx = lx === xs ? mt * pps : lx - ox; // in the group: at its band's start, or held at an edge
            const gy = ly - this.y0;
            lb.show = true;
            lb.sx = lx;
            lb.text.position.set(gx, gy);
            placed[np++] = lx;
            placed[np++] = lx + lb.w;
            placed[np++] = ly;
            lb.text.alpha = isActive ? 1 : 0.75;
            // a dark plate behind the label, so it reads over the notes
            backs.add(gx - 3, gy - lb.h + 1, lb.w + 6, lb.h - 1, 0x05070b, 0.82);
          }
          if (isActive) {
            for (const li of co.lanes) bands.add(mt * pps, this.laneTop[li] - this.y0 + 0.5, (co.end - co.start) * pps, this.laneH - 1, PALETTE.gold, 0.09);
          }
        }
      }
    }
    bands.end();
    backs.end();
    this.sectionLabels.end();
    this.keyLabels.end();
    this.chordLabels.end();
    this.motifLabels.end();
    // ---- the sounding notes: bright, plus a spark where they cross the playhead
    this.active.begin();
    this.sparkN = 0;
    for (const tn of piece.byTrack) {
      const hi = startedHi(tn, t);
      for (let k = activeLo(tn, t); k < hi; k++) this.light(tn.notes[k], 0, t, f.gains);
      // in a loop, notes written near the end still sound after the seam (they started in the pass before)
      if (loop) for (let k = Math.max(hi, activeLo(tn, t + L)); k < tn.notes.length; k++) this.light(tn.notes[k], -1, t, f.gains);
    }
    this.active.end();
    for (let i = this.sparkN; i < this.sparkShown; i++) this.sparks[i].alpha = 0;
    this.sparkShown = this.sparkN;
    // ---- the playhead (drawn again only when it moves: a zoom or a resize)
    if (this.playX !== this.playheadAt[0] || this.y0 !== this.playheadAt[1] || this.h !== this.playheadAt[2]) {
      this.playheadAt = [this.playX, this.y0, this.h];
      const p = this.playhead;
      p.clear();
      p.rect(this.playX - 0.75, this.y0, 1.5, this.h).fill({ color: PALETTE.gold, alpha: 0.9 });
      p.poly([this.playX - 6, this.y0, this.playX + 6, this.y0, this.playX, this.y0 + 7]).fill({ color: PALETTE.gold });
      this.headGlow.position.set(this.playX, this.y0 + this.h / 2);
      this.headGlow.scale.set(40 / 256, (this.h * 1.1) / 256);
      this.headGlow.alpha = 0.18;
    }
  }

  /** One sounding (or just struck) note of this pass (`pass` 0) or, in a loop, of the one before (-1): a bright bar
   * over its static shape, and a spark at the playhead. Its brightness moves in 32 steps, so a held note is not a
   * new sprite state every frame. */
  private light(n: Note, pass: number, t: number, gains: number[]): void {
    const start = n.start + pass * this.piece.length;
    const rel = t - start;
    const sounding = rel < n.duration;
    const struck = (n.kind === "flash" || n.kind === "ring") && rel < 0.25;
    if (!sounding && !struck) return;
    const gain = gains[n.track];
    const bright = this.trackBright[n.track];
    const nh = this.noteH(n.velocity);
    const yy = this.pitchY(n.track, n.pitch, nh);
    const inten = Math.round(noteIntensity(n, rel, this.piece.ring[n.track]) * 32) / 32;
    const alpha = (0.35 + 0.65 * Math.min(1, inten * 1.3)) * (gain > 0.01 ? 1 : 0.25);
    const u = this.pps / U; // pixels per unit of the static geometry
    this.active.add((start * U - 1) * u, yy - 1, (Math.max(n.duration * U, 6) + 2) * u, nh + 2, bright, alpha);
    if (this.sparkN < this.sparks.length && gain > 0.01) {
      const s = this.sparks[this.sparkN++];
      s.tint = bright;
      s.position.set(this.playX, this.y0 + yy + nh / 2);
      s.scale.set((8 + 18 * (n.velocity / 127) * Math.min(1, inten * 1.5)) / 64);
      s.alpha = Math.min(1, 0.25 + inten);
    }
  }
}
