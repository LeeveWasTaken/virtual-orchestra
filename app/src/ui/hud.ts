// The DOM layer over the WebGL canvas for one unit of a piece: header (the way back to the library, title and
// composer, the movement with its chapter menu, section, bar:beat, chord, key, time), the motif banner, the
// mixer (lane headers with mute and solo), the transport (play, overview timeline, intensity, zoom, volume) and the
// performance panel. Text and controls stay crisp and accessible as HTML. Everything sits in one element, so a unit
// can be prepared out of sight and thrown away whole.
import { lengthLabel, stepUnit } from "../core/library";
import { formatTime, motifTitle, spell, stemGain, tempoLabel } from "../core/timeline";
import type { Piece } from "../data/types";
import { MAX_VIEW } from "../viz/noteview";

export interface HudActions {
  togglePlay(): void;
  seek(t: number): void;
  setIntensity(v: number): void;
  setVolume(v: number): void;
  toggleMute(i: number): void;
  toggleSolo(i: number): void;
  setZoom(seconds: number): void;
  toggleDebug(): void;
  openLibrary(): void;
  openUnit(index: number): void; // another movement of this piece
}

export interface HudState {
  t: number;
  playing: boolean; // the user's intent (the pause button shows)
  buffering: boolean; // the audio waits for data
  bar: number;
  beat: number;
  beats: number; // beats in this bar
  beatFrac: number;
  section: number;
  chord: number;
  key: number;
  banner: number; // motif index shown in the banner, or -1
  intensity: number;
  mute: boolean[];
  solo: boolean[];
  mixRev: number; // changes whenever mute, solo or intensity do
  zoom: number;
}


function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls?: string, text?: string): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

/** Titles longer than this are set smaller and may take two lines. */
const LONG_TITLE = 16;

export class Hud {
  readonly el = el("div", "session");
  private chapterMenu: HTMLDivElement | null = null;
  /** A click anywhere else, or Escape, closes the chapter menu. */
  private closeMenu = (e: Event) => {
    const inside = e.type === "pointerdown" && e.target instanceof Node && this.chapterMenu?.parentElement?.contains(e.target);
    if (this.chapterMenu && !inside && (e.type === "pointerdown" || (e as KeyboardEvent).key === "Escape")) this.chapterMenu.hidden = true;
  };
  private resize: ResizeObserver | null = null;
  private hasIntensity = false;
  private secLetter = el("span", "sec-letter");
  private secTitle = el("span", "sec-title");
  private secRole = el("span", "sec-role");
  private secBar = el("div", "sec-progress-fill");
  private barNo = el("span", "big-num");
  private beatNo = el("span", "big-num");
  private beatDots: HTMLSpanElement[] = [];
  private beatsEl = el("span", "beats");
  private chordEl = el("span", "chord");
  private chordBass = el("span", "chord-bass");
  private keyEl = el("span", "key");
  private keyTag = el("span", "key-tag");
  private timeEl = el("span", "time");
  private banner = el("div", "banner");
  private bannerKind = el("div", "banner-kind");
  private bannerForm = el("div", "banner-form");
  private bannerChips = el("div", "banner-chips");
  private chipNotes = new Map<number, number[]>(); // per motif shown: the notes its chips stand for
  private shownBanner = -2;
  private playBtn = el("button", "play");
  private overview = el("canvas", "overview");
  private overviewBg: HTMLCanvasElement | null = null;
  private intensityIn = el("input", "slider");
  private intensityVal = el("span", "val");
  private stemMeters: HTMLSpanElement[] = [];
  private zoomBtns: HTMLButtonElement[] = [];
  private volumeIn = el("input", "slider");
  private lanes = el("div", "lanes");
  private laneRows: { row: HTMLDivElement; m: HTMLButtonElement; s: HTMLButtonElement }[] = [];
  private debug = el("pre", "debug");
  private last: Partial<Record<string, string | number | boolean>> = {};
  private hoverT = -1;
  private overviewPx = -1; // what the overview shows now: the playhead's and the pointer's pixel
  private overviewHover = -1;
  private overviewDpr = 1;

  constructor(root: HTMLElement, private piece: Piece, private act: HudActions) {
    this.buildHeader();
    this.buildBanner();
    this.buildTransport();
    this.buildLanes();
    this.el.append(this.debug);
    this.debug.hidden = true;
    root.append(this.el);
    // the overview is a picture of the unit at the canvas's size: draw it again whenever that size changes (a
    // font that arrives late changes the widths of the controls beside it)
    if (typeof ResizeObserver !== "undefined") {
      this.resize = new ResizeObserver(() => this.drawOverviewBg());
      this.resize.observe(this.overview);
    }
    document.addEventListener("pointerdown", this.closeMenu);
    document.addEventListener("keydown", this.closeMenu);
  }

  /** Show or hide the whole layer (a unit prepared ahead waits out of sight, laid out all the same). */
  setVisible(on: boolean): void {
    this.el.classList.toggle("waiting", !on);
  }

  dispose(): void {
    this.resize?.disconnect();
    document.removeEventListener("pointerdown", this.closeMenu);
    document.removeEventListener("keydown", this.closeMenu);
    this.el.remove();
  }

  // ---------------------------------------------------------------------------------------------- build
  private buildHeader(): void {
    const d = this.piece;
    const h = el("header", "hud-top");
    const brand = el("div", "brand");
    const lib = el("button", "lib-btn");
    lib.innerHTML = LIBRARY_ICON;
    lib.title = "Library (L)";
    lib.setAttribute("aria-label", "Library");
    lib.onclick = () => this.act.openLibrary();
    const facts = [d.composer, d.subtitle, d.key, tempoLabel(d.time), `${d.loop ? "loop " : ""}${formatTime(d.length, false)}`].filter(Boolean);
    const title = el("div", d.title.length > LONG_TITLE ? "title long" : "title", d.title.toUpperCase());
    const sub = el("div", "subtitle", facts.join(" · "));
    sub.title = facts.join(" · ");
    const words = el("div", "brand-text");
    words.append(title, sub);
    brand.append(lib, words);
    const sec = el("div", "section");
    if (d.units > 1) sec.append(this.buildChapters());
    const secLine = el("div", "sec-line");
    secLine.append(this.secLetter, this.secTitle, this.secRole);
    const prog = el("div", "sec-progress");
    prog.append(this.secBar);
    sec.append(secLine, prog);
    const info = el("div", "info");
    const bb = el("div", "cell");
    this.setBeats(Math.max(1, d.time.barBeat0.length > 1 ? d.time.barBeat0[1] - d.time.barBeat0[0] : 4));
    const bbVal = el("div", "cell-val");
    bbVal.append(this.barNo, el("span", "sep", ":"), this.beatNo, this.beatsEl);
    bb.append(el("div", "cell-label", "Bar : beat"), bbVal);
    const ch = el("div", "cell");
    const chVal = el("div", "cell-val");
    chVal.append(this.chordEl, this.chordBass);
    ch.append(el("div", "cell-label", "Chord"), chVal);
    const ky = el("div", "cell");
    const kyVal = el("div", "cell-val");
    kyVal.append(this.keyEl, this.keyTag);
    ky.append(el("div", "cell-label", "Key"), kyVal);
    const tm = el("div", "cell");
    const tmVal = el("div", "cell-val");
    tmVal.append(this.timeEl, el("span", "time-total", ` / ${formatTime(d.length)}`));
    tm.append(el("div", "cell-label", "Time"), tmVal);
    // a piece without a harmony track (a symphony read from its score) has no chord to show
    if (d.harmony.length) info.append(bb, ch, ky, tm);
    else info.append(bb, ky, tm);
    h.append(brand, sec, info);
    this.el.append(h);
  }

  /** The movement that plays, with a step to the one before and after and a menu of all of them. */
  private buildChapters(): HTMLElement {
    const d = this.piece;
    const row = el("div", "chapters");
    const step = (dir: 1 | -1, label: string, icon: string) => {
      const b = el("button", "chap-step", icon);
      const to = stepUnit(d.units, d.unitIndex, dir);
      b.disabled = to === null;
      b.title = to === null ? label : `${label}: ${d.unitList[to].title} (${dir > 0 ? "Page Down" : "Page Up"})`;
      b.setAttribute("aria-label", label);
      if (to !== null) b.onclick = () => this.act.openUnit(to);
      return b;
    };
    const now = el("button", "chap-now");
    now.append(el("span", "chap-title", d.unitTitle), el("span", "chap-count", `${d.unitIndex + 1} / ${d.units}`));
    now.title = "Movements";
    now.setAttribute("aria-haspopup", "menu");
    const menu = el("div", "chap-menu");
    menu.hidden = true;
    menu.setAttribute("role", "menu");
    d.unitList.forEach((u, i) => {
      const item = el("button", i === d.unitIndex ? "chap-item now" : "chap-item");
      item.setAttribute("role", "menuitem");
      item.append(el("span", "chap-item-title", u.title), el("span", "chap-item-len", lengthLabel(u.length)));
      item.onclick = () => {
        menu.hidden = true;
        if (i !== d.unitIndex) this.act.openUnit(i);
      };
      menu.append(item);
    });
    now.onclick = () => (menu.hidden = !menu.hidden);
    this.chapterMenu = menu;
    row.append(step(-1, "Previous movement", "‹"), now, step(1, "Next movement", "›"), menu);
    return row;
  }

  /** One dot per beat of the bar (the metre can change from bar to bar). */
  private setBeats(n: number): void {
    if (this.beatDots.length === n) return;
    this.beatDots = Array.from({ length: Math.min(16, n) }, () => el("span", "dot"));
    this.beatsEl.replaceChildren(...this.beatDots);
    this.last.beat = undefined;
  }

  private buildBanner(): void {
    this.banner.append(this.bannerKind, this.bannerForm, this.bannerChips);
    this.el.append(this.banner);
  }

  /** Chips: the motif's melody on its first track (one note per onset, top voice), at most 9. */
  private chipsOf(mi: number): number[] {
    let out = this.chipNotes.get(mi);
    if (out) return out;
    const notes = this.piece.notes;
    const c = this.piece.motifs[mi];
    const ids = c.notes.filter((i) => notes[i].track === c.lanes[0]).sort((a, b) => notes[a].start - notes[b].start || notes[b].pitch - notes[a].pitch);
    out = [];
    for (const i of ids) {
      if (out.length && Math.abs(notes[out[out.length - 1]].start - notes[i].start) < 0.03) continue;
      out.push(i);
    }
    out = out.slice(0, 9);
    this.chipNotes.set(mi, out);
    return out;
  }

  private buildTransport(): void {
    const d = this.piece;
    const f = el("footer", "transport");
    this.playBtn.setAttribute("aria-label", "Play");
    this.playBtn.innerHTML = PLAY_ICON;
    this.playBtn.onclick = () => this.act.togglePlay();
    // overview timeline
    const ovWrap = el("div", "overview-wrap");
    ovWrap.append(this.overview);
    this.overview.onpointerdown = (e) => {
      const r = this.overview.getBoundingClientRect();
      this.act.seek(((e.clientX - r.left) / r.width) * d.length);
    };
    this.overview.onpointermove = (e) => {
      const r = this.overview.getBoundingClientRect();
      this.hoverT = ((e.clientX - r.left) / r.width) * d.length;
      this.overview.title = `${formatTime(this.hoverT)} – click to seek`;
    };
    this.overview.onpointerleave = () => (this.hoverT = -1);
    // intensity
    const inten = el("div", "ctl intensity");
    this.intensityIn.type = "range";
    this.intensityIn.min = "0";
    this.intensityIn.max = "1";
    this.intensityIn.step = "0.01";
    this.intensityIn.value = "1";
    this.intensityIn.setAttribute("aria-label", "Intensity");
    this.intensityIn.oninput = () => this.act.setIntensity(Number(this.intensityIn.value));
    const meters = el("div", "stem-meters");
    for (const s of d.stems) {
      const m = el("span", "stem");
      m.title = `${s.label}${s.fade ? ` (fades in at ${s.fade[0]}–${s.fade[1]})` : " (always on)"}`;
      const fill = el("span", "stem-fill");
      m.append(fill, el("span", "stem-name", s.id));
      meters.append(m);
      this.stemMeters.push(fill);
    }
    const il = el("div", "ctl-label");
    il.append(el("span", "", "Intensity"), this.intensityVal);
    inten.append(il, this.intensityIn, meters);
    // intensity fades stems in and out; a piece whose stems have no fade range has nothing for it to do
    this.hasIntensity = d.stems.some((s) => s.fade);
    // zoom
    const zoom = el("div", "ctl zoom");
    const zl = el("div", "ctl-label");
    zl.append(el("span", "", "Note view"));
    const zb = el("div", "seg");
    // the widest view is the whole unit, or two minutes of a long one
    const widest: [string, number] = d.length <= MAX_VIEW ? ["All", d.length] : ["2 min", MAX_VIEW];
    for (const [label, s] of [["8 s", 8], ["16 s", 16], ["32 s", 32], widest] as [string, number][]) {
      const b = el("button", "seg-btn", label);
      b.onclick = () => this.act.setZoom(s);
      b.dataset.s = String(s);
      this.zoomBtns.push(b);
      zb.append(b);
    }
    zoom.append(zl, zb);
    // volume
    const vol = el("div", "ctl volume");
    const vin = this.volumeIn;
    vin.type = "range";
    vin.min = "0";
    vin.max = "1";
    vin.step = "0.01";
    vin.value = "0.9";
    vin.setAttribute("aria-label", "Volume");
    vin.oninput = () => this.act.setVolume(Number(vin.value));
    const vl = el("div", "ctl-label");
    vl.append(el("span", "", "Volume"));
    vol.append(vl, vin);
    const perf = el("button", "seg-btn perf", "Perf");
    perf.title = "Show frame rate and audio/visual drift (D)";
    perf.onclick = () => this.act.toggleDebug();
    if (this.hasIntensity) f.append(this.playBtn, ovWrap, inten, zoom, vol, perf);
    else f.append(this.playBtn, ovWrap, zoom, vol, perf);
    this.el.append(f);
  }

  private buildLanes(): void {
    this.piece.tracks.forEach((t, i) => {
      const row = el("div", "lane");
      const sw = el("span", "swatch");
      sw.style.background = t.colour;
      const name = el("span", "lane-name", t.name);
      name.title = `${t.name} · ${t.family} · stem ${t.stem}${t.lufs !== undefined ? ` · ${t.lufs.toFixed(1)} LUFS in the mix` : ""}`;
      const m = el("button", "ms", "M");
      m.title = `Mute ${t.name}`;
      m.onclick = () => this.act.toggleMute(i);
      const s = el("button", "ms", "S");
      s.title = `Solo ${t.name}`;
      s.onclick = () => this.act.toggleSolo(i);
      row.append(sw, name, m, s);
      this.lanes.append(row);
      this.laneRows.push({ row, m, s });
    });
    this.el.append(this.lanes);
  }

  // ---------------------------------------------------------------------------------------------- layout and state
  layoutLanes(top: number, laneH: number, stripH: number, width: number): void {
    this.lanes.style.top = `${top + stripH}px`;
    this.lanes.style.width = `${width}px`;
    for (const r of this.laneRows) {
      r.row.style.height = `${laneH}px`;
      r.row.classList.toggle("tight", laneH < 15);
    }
    this.drawOverviewBg();
  }

  /** The volume slider's position (the volume belongs to the app: it stays from piece to piece). */
  setVolume(v: number): void {
    if (Number(this.volumeIn.value) !== v) this.volumeIn.value = String(v);
  }

  setDebug(text: string | null): void {
    this.debug.hidden = text === null;
    if (text !== null) this.debug.textContent = text;
  }

  /** Apply a value to the page only when it changed since the last frame (numbers and booleans compare without
   * building a string every frame). */
  private set<T extends string | number | boolean>(key: string, v: T, apply: (v: T) => void): void {
    if (this.last[key] !== v) {
      this.last[key] = v;
      apply(v);
    }
  }

  update(s: HudState): void {
    const d = this.piece;
    this.set("play", s.playing, () => {
      this.playBtn.innerHTML = s.playing ? PAUSE_ICON : PLAY_ICON;
      this.playBtn.setAttribute("aria-label", s.playing ? "Pause" : "Play");
      this.el.classList.toggle("is-playing", s.playing);
    });
    this.set("buffering", s.buffering, () => this.el.classList.toggle("is-buffering", s.buffering));
    const sec = d.sections[s.section];
    if (sec) {
      this.set("sec", s.section, () => {
        this.secLetter.textContent = sec.letter;
        this.secLetter.hidden = !sec.letter;
        this.secTitle.textContent = sec.title;
        this.secRole.textContent = sec.role ?? "";
        this.el.dataset.role = sec.role ?? "";
      });
      // the progress bar moves in steps of a thousandth of the section (less than a pixel)
      this.set("secprog", Math.round(((s.t - sec.start) / (sec.end - sec.start)) * 1000), (v) => (this.secBar.style.transform = `scaleX(${v / 1000})`));
    }
    this.set("bar", s.bar, (v) => (this.barNo.textContent = String(v)));
    this.setBeats(s.beats);
    this.set("beat", s.beat, (v) => {
      this.beatNo.textContent = String(v);
      this.beatDots.forEach((dot, i) => dot.classList.toggle("on", i === s.beat - 1));
    });
    // a new chord entry: the label pops only if it reads differently from the one before
    this.set("chordIndex", s.chord, () => {
      const c = d.harmony[s.chord];
      this.set("chord", c ? c.label + "|" + c.slash : "", () => {
        this.chordEl.textContent = c ? c.label : "–";
        this.chordBass.textContent = c ? c.slash : "";
        this.chordEl.classList.remove("pop");
        void this.chordEl.offsetWidth;
        this.chordEl.classList.add("pop");
      });
    });
    this.set("keyIndex", s.key, () => {
      const k = d.keys[s.key];
      this.set("key", k ? k.label + k.detail : "", () => {
        this.keyEl.textContent = k ? k.label : d.key;
        const lift = !!k && k.lift;
        this.keyTag.textContent = lift ? "↑ the lift" : k?.label.includes("→") ? "modulating" : k?.detail ?? "";
        this.keyEl.parentElement!.classList.toggle("lift", lift);
      });
    });
    this.set("time", Math.floor(Math.max(0, s.t) * 10), () => (this.timeEl.textContent = formatTime(s.t)));
    if (this.hasIntensity) this.set("inten", s.intensity, () => {
      this.intensityVal.textContent = s.intensity.toFixed(2);
      if (Number(this.intensityIn.value) !== s.intensity) this.intensityIn.value = String(s.intensity);
      d.stems.forEach((st, i) => (this.stemMeters[i].style.transform = `scaleY(${stemGain(s.intensity, st.fade)})`));
    });
    this.set("ms", s.mixRev, () => {
      const anySolo = s.solo.some(Boolean);
      this.laneRows.forEach((r, i) => {
        r.m.classList.toggle("on", s.mute[i]);
        r.s.classList.toggle("on", s.solo[i]);
        r.row.classList.toggle("silent", s.mute[i] || (anySolo && !s.solo[i]));
      });
    });
    this.set("zoom", s.zoom, () => this.zoomBtns.forEach((b) => b.classList.toggle("on", Math.abs(Number(b.dataset.s) - s.zoom) < 0.01)));
    this.updateBanner(s);
    this.drawOverview(s.t);
  }

  private updateBanner(s: HudState): void {
    const d = this.piece;
    if (s.banner !== this.shownBanner) {
      this.shownBanner = s.banner;
      const c = d.motifs[s.banner];
      this.banner.classList.toggle("show", !!c);
      if (c) {
        this.banner.classList.toggle("head", c.kind !== "statement");
        this.bannerKind.textContent = motifTitle(c, d.headCell);
        this.bannerForm.textContent = c.form.charAt(0).toUpperCase() + c.form.slice(1);
        this.bannerChips.replaceChildren(...this.chipsOf(s.banner).map((i) => el("span", "chip", spell(d.notes[i].pitch, c.key))));
      }
    }
    if (s.banner >= 0) {
      const ids = this.chipsOf(s.banner);
      const chips = this.bannerChips.children;
      for (let k = 0; k < ids.length; k++) {
        const st = d.notes[ids[k]].start;
        const en = d.notes[ids[k]].end;
        const chip = chips[k] as HTMLElement;
        const now = s.t >= st && s.t < Math.max(en, st + 0.25);
        chip.classList.toggle("now", now);
        chip.classList.toggle("past", !now && s.t >= en);
      }
    }
  }

  // ---------------------------------------------------------------------------------------------- overview timeline
  private drawOverviewBg(): void {
    const cv = this.overview;
    const r = cv.getBoundingClientRect();
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    cv.width = Math.max(1, Math.round(r.width * dpr));
    cv.height = Math.max(1, Math.round(r.height * dpr));
    const bg = document.createElement("canvas");
    bg.width = cv.width;
    bg.height = cv.height;
    const g = bg.getContext("2d")!;
    const d = this.piece;
    const W = bg.width;
    const H = bg.height;
    const x = (t: number) => (t / d.length) * W;
    const roleCol: Record<string, string> = { intro: "#16303a", build: "#2a2a24", climax: "#3a2616", resolution: "#16263a" };
    for (const s of d.sections) {
      g.fillStyle = roleCol[s.role ?? ""] ?? "#1a1f28";
      g.fillRect(x(s.start), 0, x(s.end) - x(s.start), H);
      g.fillStyle = "rgba(243,207,122,0.55)";
      g.fillRect(x(s.start), 0, Math.max(1, dpr), H);
      g.fillStyle = "rgba(234,223,198,0.85)";
      g.font = `${600} ${10 * dpr}px Cinzel, serif`;
      const label = x(s.end) - x(s.start) > 150 * dpr ? (s.letter ? `${s.letter} · ${s.title}` : s.title) : s.letter;
      g.fillText(label, x(s.start) + 5 * dpr, 12 * dpr);
    }
    // loudness silhouette of the master
    const db = d.overview.db;
    g.beginPath();
    g.moveTo(0, H);
    for (let i = 0; i < db.length; i++) {
      const v = Math.min(1, Math.max(0, (db[i] + 42) / 34));
      g.lineTo((i / db.length) * W, H - v * H * 0.72);
    }
    g.lineTo(W, H);
    g.closePath();
    const grad = g.createLinearGradient(0, 0, 0, H);
    grad.addColorStop(0, "rgba(243,207,122,0.55)");
    grad.addColorStop(1, "rgba(127,227,230,0.12)");
    g.fillStyle = grad;
    g.fill();
    // motif statements (diamonds), head cells and bell tolls (dots), the key changes (a lift stands out)
    for (const c of d.motifs) {
      const cx = x(c.start);
      g.fillStyle = c.kind === "statement" ? "#f3cf7a" : "rgba(217,196,140,0.7)";
      if (c.kind === "statement") {
        g.beginPath();
        g.moveTo(cx, H - 14 * dpr);
        g.lineTo(cx + 4 * dpr, H - 10 * dpr);
        g.lineTo(cx, H - 6 * dpr);
        g.lineTo(cx - 4 * dpr, H - 10 * dpr);
        g.fill();
      } else {
        g.beginPath();
        g.arc(cx, H - 10 * dpr, (c.bell ? 2.6 : 1.8) * dpr, 0, Math.PI * 2);
        g.fill();
      }
    }
    for (const k of d.keys) {
      if (k.start <= 0) continue;
      g.fillStyle = k.lift ? "rgba(255,120,80,0.9)" : "rgba(243,207,122,0.35)";
      g.fillRect(x(k.start), 16 * dpr, Math.max(1, dpr), H - 16 * dpr);
    }
    this.overviewBg = bg;
    this.overviewDpr = dpr;
    this.overviewPx = -1;
  }

  private drawOverview(t: number): void {
    const cv = this.overview;
    if (!this.overviewBg) return;
    const W = cv.width;
    const H = cv.height;
    const dpr = this.overviewDpr;
    const px = Math.round((t / this.piece.length) * W);
    const hx = this.hoverT >= 0 ? Math.round((this.hoverT / this.piece.length) * W) : -1;
    // the playhead moves a pixel every 0.1 s or so: redraw only then, not every frame
    if (px === this.overviewPx && hx === this.overviewHover) return;
    this.overviewPx = px;
    this.overviewHover = hx;
    const g = cv.getContext("2d");
    if (!g) return;
    g.clearRect(0, 0, W, H);
    g.drawImage(this.overviewBg, 0, 0);
    g.fillStyle = "rgba(0,0,0,0.35)";
    g.fillRect(0, 0, px, H);
    g.fillStyle = "#f3cf7a";
    g.fillRect(px - dpr, 0, 2 * dpr, H);
    if (hx >= 0) {
      g.fillStyle = "rgba(255,255,255,0.35)";
      g.fillRect(hx, 0, dpr, H);
    }
  }
}

const LIBRARY_ICON = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h3.2v14H4zM9 5h3.2v14H9zM14.6 6.1l3-1 4 12.9-3 1z" fill="currentColor"/></svg>`;
export const PLAY_ICON = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5.5v13l11-6.5z" fill="currentColor"/></svg>`;
const PAUSE_ICON = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 5h3.5v14H7zM13.5 5H17v14h-3.5z" fill="currentColor"/></svg>`;
