// Pure timing and musical math: no DOM, no audio, no Pixi. Everything here is unit-tested (timeline.test.ts).
// Times are seconds from the start of a unit. Nothing here walks a whole piece per frame: bars, beats, sections,
// chords and notes are found by binary search in tables sorted by start.
import type { Note, VisualKind } from "../data/types";

/** t wrapped into [0, length). */
export function wrap(t: number, length: number): number {
  const r = t % length;
  return r < 0 ? r + length : r;
}

/** First index whose value is greater than x (the values ascend). */
export function upperBound(a: ArrayLike<number>, x: number): number {
  let lo = 0;
  let hi = a.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (a[mid] <= x) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

/** First index whose value is at least x (the values ascend). */
export function lowerBound(a: ArrayLike<number>, x: number): number {
  let lo = 0;
  let hi = a.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (a[mid] < x) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

// ------------------------------------------------------------------------------------------ bars and beats
/** A unit's bar and beat times, as the exporter resolved them from the tempo and metre maps (format 2:
 * unit.timeline). The app never computes a tempo: it searches these tables. */
export interface TimeMap {
  barT: Float64Array; // start of each bar
  barN: Int32Array; // its number as written
  barBeat0: Int32Array; // index of its first beat (one entry more than bars: the number of beats)
  qpm: Float64Array; // written tempo at the bar's start
  sig: string[]; // its time signature
  beatT: Float64Array; // start of each beat
  beatBar: Int32Array; // the bar (index) it belongs to
  end: number;
}

export function makeTimeMap(tl: { bars: { n: number[]; t: number[]; qpm: number[]; sig: string[] }; beats: { t: number[]; bar: number[] }; end: number }): TimeMap {
  const nb = tl.bars.t.length;
  const barBeat0 = new Int32Array(nb + 1).fill(tl.beats.t.length);
  for (let i = tl.beats.bar.length - 1; i >= 0; i--) barBeat0[tl.beats.bar[i]] = i;
  for (let b = nb - 1; b >= 0; b--) if (barBeat0[b] > barBeat0[b + 1]) barBeat0[b] = barBeat0[b + 1]; // a bar without beats
  return {
    barT: Float64Array.from(tl.bars.t), barN: Int32Array.from(tl.bars.n), barBeat0, qpm: Float64Array.from(tl.bars.qpm),
    sig: tl.bars.sig, beatT: Float64Array.from(tl.beats.t), beatBar: Int32Array.from(tl.beats.bar), end: tl.end,
  };
}

export interface BarBeat {
  bar: number; // the bar's number as written
  barIndex: number;
  beat: number; // 1-based within the bar
  beats: number; // beats in this bar
  beatFrac: number; // 0..1 within the beat
  barFrac: number; // 0..1 within the bar
}

/** Bar and beat at time t. */
export function barBeatAt(tm: TimeMap, t: number): BarBeat {
  // a hair of tolerance so 2.5 s (exactly bar 2) is not read as 1:4.9999 because of float rounding
  const x = Math.max(0, t) + 1e-9;
  const bi = Math.max(0, upperBound(tm.barT, x) - 1);
  const qi = Math.max(0, upperBound(tm.beatT, x) - 1);
  const b0 = tm.barBeat0[bi];
  const b1 = tm.barBeat0[bi + 1];
  const barEnd = bi + 1 < tm.barT.length ? tm.barT[bi + 1] : tm.end;
  const beatEnd = qi + 1 < tm.beatT.length ? tm.beatT[qi + 1] : tm.end;
  const frac = (a: number, b: number) => (b > a ? Math.min(1, Math.max(0, (t - a) / (b - a))) : 0);
  return {
    bar: tm.barN.length ? tm.barN[bi] : 1, barIndex: bi, beat: Math.max(0, qi - b0) + 1, beats: Math.max(1, b1 - b0),
    beatFrac: tm.beatT.length ? frac(tm.beatT[qi], beatEnd) : 0, barFrac: tm.barT.length ? frac(tm.barT[bi], barEnd) : 0,
  };
}

/** Start of the bar numbered `bar` (as written), or of the first bar if there is none. */
export function barStart(tm: TimeMap, bar: number): number {
  const i = tm.barN.indexOf(bar);
  return tm.barT[Math.max(0, i)] ?? 0;
}

/** The bar line after t (`dir` 1) or before it (`dir` -1; `back` = 2 skips the line just passed, so repeated
 * presses move while the music plays). A loop goes round; a piece that does not loop stops at its ends. */
export function barStep(tm: TimeMap, t: number, dir: 1 | -1, loop: boolean, back = 1): number {
  const n = tm.barT.length;
  if (!n) return 0;
  if (dir > 0) {
    const i = upperBound(tm.barT, t + 1e-6);
    return i < n ? tm.barT[i] : loop ? tm.barT[0] : tm.barT[n - 1];
  }
  const i = lowerBound(tm.barT, t - 1e-6) - back;
  return i >= 0 ? tm.barT[i] : loop ? tm.barT[((i % n) + n) % n] : tm.barT[0];
}

/** "96 BPM", or the range when the tempo changes ("60–132 BPM"). */
export function tempoLabel(tm: TimeMap): string {
  if (!tm.qpm.length) return "";
  let lo = Infinity;
  let hi = -Infinity;
  for (const q of tm.qpm) {
    lo = Math.min(lo, q);
    hi = Math.max(hi, q);
  }
  const f = (q: number) => String(Math.round(q * 10) / 10);
  return lo === hi ? `${f(lo)} BPM` : `${f(lo)}–${f(hi)} BPM`;
}

/** "1:10.0" (minutes:seconds.tenths). */
export function formatTime(t: number, tenths = true): string {
  const s = Math.max(0, t);
  const m = Math.floor(s / 60);
  const rest = s - m * 60;
  const sec = tenths ? (Math.floor(rest * 10) / 10).toFixed(1).padStart(4, "0") : String(Math.floor(rest)).padStart(2, "0");
  return `${m}:${sec}`;
}

/** Index of the item whose [start, end) contains t (items sorted by start, non-overlapping), or -1. */
export function indexAt<T extends { start: number; end: number }>(items: readonly T[], t: number): number {
  let lo = 0;
  let hi = items.length - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (items[mid].start <= t) lo = mid + 1;
    else hi = mid - 1;
  }
  return hi >= 0 && t < items[hi].end ? hi : -1;
}

/** The key in force at t (the last change at or before t). */
export function keyAt(keys: readonly { start: number }[], t: number): number {
  let lo = 0;
  let hi = keys.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (keys[mid].start <= t + 1e-9) lo = mid + 1;
    else hi = mid;
  }
  return lo - 1;
}

/** Items sorted by start, with their longest length: the few that can overlap a time span are found by binary
 * search (sections, chords, key changes, motifs; the notes have their own, tighter index below). */
export interface Spans {
  start: Float64Array;
  maxLen: number;
}

export function makeSpans(items: readonly { start: number; end?: number }[]): Spans {
  let maxLen = 0;
  for (const it of items) maxLen = Math.max(maxLen, (it.end ?? it.start) - it.start);
  return { start: Float64Array.from(items, (it) => it.start), maxLen };
}

/** Indices [lo, hi) of the items that can overlap [a, b]. */
export function spanRange(sp: Spans, a: number, b: number): [number, number] {
  return [spanLo(sp, a), spanHi(sp, b)];
}

/** The first item that can still overlap a span starting at a (the two halves of spanRange, for code that runs
 * every frame and should not allocate). */
export function spanLo(sp: Spans, a: number): number {
  return lowerBound(sp.start, a - sp.maxLen);
}

/** One past the last item that starts by b. */
export function spanHi(sp: Spans, b: number): number {
  return upperBound(sp.start, b);
}

// ------------------------------------------------------------------------------------------ mixer
/** The game's stem fade: 0 below the range, 1 above it, linear in between. No range = always on. */
export function stemGain(intensity: number, fade: readonly [number, number] | null): number {
  if (!fade) return 1;
  const [lo, hi] = fade;
  return Math.min(1, Math.max(0, (intensity - lo) / (hi - lo)));
}

/** Audible gain of every track: mute and solo (any solo silences the tracks that are not soloed; mute always
 * wins), times its stem's intensity gain. */
export function trackGains(
  stemOfTrack: readonly number[],
  stemGains: readonly number[],
  mute: readonly boolean[],
  solo: readonly boolean[],
): number[] {
  const anySolo = solo.some(Boolean);
  return stemOfTrack.map((s, i) => (mute[i] || (anySolo && !solo[i]) ? 0 : stemGains[s] ?? 1));
}

// ------------------------------------------------------------------------------------------ notes
/** Piecewise-linear expression curve [[t_rel, level], ...], held before the first and after the last point. */
export function exprAt(expr: readonly (readonly [number, number])[] | null, tRel: number): number {
  if (!expr || expr.length === 0) return 1;
  if (tRel <= expr[0][0]) return expr[0][1];
  for (let i = 1; i < expr.length; i++) {
    const [t1, v1] = expr[i];
    if (tRel <= t1) {
      const [t0, v0] = expr[i - 1];
      return t1 > t0 ? v0 + ((v1 - v0) * (tRel - t0)) / (t1 - t0) : v1;
    }
  }
  return expr[expr.length - 1][1];
}

// What a track's visual kind (piece.v2.json: tracks[].visual) says about its sound: struck or plucked things ring
// and decay whatever the articulation is called; of those, some ring on after a hit, others are over at once.
const RINGS_WHEN_HIT = new Set(["kettles", "cymbals", "tower-bell", "chimes", "sparkle", "mallets"]);
const ALWAYS_RINGS = new Set(["piano", "harp", "mallets", "chimes", "sparkle", "tower-bell"]);

/** How an articulation looks, given the instrument's family, its name and its track's visual kind (CONTRACT
 * section 4 articulation names). */
export function visualKind(art: string, family: string, instrument: string, visual = ""): VisualKind {
  if (art === "tremolo" || art === "roll") return "shimmer";
  if (art === "swell") return "swell";
  if (art === "hit" || art === "choke") {
    return family === "bells" || instrument === "timpani" || instrument === "cymbals" || RINGS_WHEN_HIT.has(visual) ? "ring" : "flash";
  }
  if (art === "staccato" || art === "pizzicato" || art === "marcato") return "flash";
  if (instrument.startsWith("piano") || instrument === "harp" || ALWAYS_RINGS.has(visual)) return "ring";
  return "glow";
}

/** Ring time (s) of a struck note: how long its light decays. */
export function ringTime(family: string, instrument: string, visual = ""): number {
  if (instrument === "church_bell" || visual === "tower-bell") return 3.2;
  if (family === "bells" || visual === "chimes" || visual === "sparkle") return 1.6;
  if (instrument === "cymbals" || visual === "cymbals") return 1.4;
  if (visual === "harp" || instrument === "harp") return 1.3;
  if (visual === "mallets") return 1.2;
  if (instrument === "timpani" || visual === "kettles") return 0.7;
  if (instrument.startsWith("piano") || visual === "piano") return 1.1;
  return 0.5;
}

/** Velocity 1..127 -> 0.2..1 visual weight (a soft note still shows). */
export function velocityWeight(v: number): number {
  return 0.2 + 0.8 * Math.min(1, Math.max(0, v / 127));
}

/** The dynamic marking a velocity stands for (the score's velocities: pp ~ 30, mf ~ 70, fff ~ 120). */
export function dynamicMark(v: number): string {
  if (v < 36) return "pp";
  if (v < 50) return "p";
  if (v < 64) return "mp";
  if (v < 78) return "mf";
  if (v < 92) return "f";
  if (v < 108) return "ff";
  return "fff";
}

/** Visual intensity 0..1 of one note `rel` seconds after its start: the articulation's shape times the velocity
 * weight. flash: a sharp attack decaying in ~120 ms; glow: follows the expression curve while held, then a release;
 * shimmer: like glow (the flicker is added per player by the stage); ring: struck, decays over ringTime; swell:
 * rises to the end of the event and then fades quickly. */
export function noteIntensity(note: Note, rel: number, ring: number): number {
  const dur = note.duration;
  const vw = velocityWeight(note.velocity);
  if (rel < 0) return 0;
  switch (note.kind) {
    case "flash": {
      if (rel > Math.max(dur, 0.1) + 0.6) return 0;
      const attack = Math.exp(-rel / 0.12);
      const hold = rel < dur ? 0.35 : 0.35 * Math.exp(-(rel - dur) / 0.15);
      return vw * Math.max(attack, hold);
    }
    case "ring": {
      if (rel > ring * 5) return 0;
      return vw * Math.exp(-rel / ring);
    }
    case "swell": {
      if (rel > dur + 0.8) return 0;
      if (rel < dur) {
        const x = dur > 0 ? rel / dur : 1;
        return vw * (0.08 + 0.92 * x * x);
      }
      return vw * Math.exp(-(rel - dur) / 0.25);
    }
    default: {
      // glow and shimmer
      if (rel > dur + 0.9) return 0;
      const attack = Math.min(1, rel / 0.06);
      if (rel < dur) return vw * attack * exprAt(note.expr, rel);
      return vw * exprAt(note.expr, dur) * Math.exp(-(rel - dur) / 0.3);
    }
  }
}

/** Seconds after its start for which a note can still be seen: while it sounds, and until noteIntensity is 0. */
export function visualLength(kind: VisualKind, duration: number, ring: number): number {
  const tail = kind === "flash" ? Math.max(duration, 0.1) + 0.6 : kind === "ring" ? ring * 5 : kind === "swell" ? duration + 0.8 : duration + 0.9;
  return Math.max(duration, tail);
}

/** One track's notes, sorted by start, with what a frame needs to find the few that matter at a time t without
 * looking at the rest: `reach[i]` is the latest moment any of notes 0..i can still be seen (a running maximum of
 * start + visualLength). Notes before activeLo(t) are over; notes from startedHi(t) on have not begun. */
export interface TrackNotes {
  notes: Note[];
  start: Float64Array;
  reach: Float64Array;
  maxDur: number; // the longest note
}

export function makeTrackNotes(notes: Note[], ring: number): TrackNotes {
  const n = notes.length;
  const start = new Float64Array(n);
  const reach = new Float64Array(n);
  let m = -Infinity;
  let maxDur = 0;
  for (let i = 0; i < n; i++) {
    const nt = notes[i];
    if (i > 0 && nt.start < start[i - 1]) throw new Error("notes must be sorted by start");
    start[i] = nt.start;
    m = Math.max(m, nt.start + visualLength(nt.kind, nt.duration, ring));
    reach[i] = m;
    maxDur = Math.max(maxDur, nt.duration);
  }
  return { notes, start, reach, maxDur };
}

/** Index of the first note that may still be seen at t (every note before it is over). */
export function activeLo(tn: TrackNotes, t: number): number {
  return upperBound(tn.reach, t);
}

/** One past the last note that has started at t. */
export function startedHi(tn: TrackNotes, t: number): number {
  return upperBound(tn.start, t);
}

/** The notes whose start was crossed between two frames, as index ranges written to `out` ([lo0, hi0, lo1, hi1]);
 * returns the number of ranges. In a loop, a frame that went from the unit's end to its start crossed the seam: two
 * ranges. Any other step backwards crossed nothing. (A seek is not a crossing either: the caller skips onsets in a
 * frame flagged as a jump. Treating every backward step as the seam once fired nearly every note's onset after a
 * seek back.) */
export function onsetRanges(start: ArrayLike<number>, prevT: number, t: number, length: number, loop: boolean, out: Int32Array): number {
  if (t > prevT) {
    out[0] = upperBound(start, prevT);
    out[1] = upperBound(start, t);
    return 1;
  }
  if (!loop || prevT - t <= length / 2) return 0;
  out[0] = upperBound(start, prevT);
  out[1] = start.length;
  out[2] = 0;
  out[3] = upperBound(start, t);
  return 2;
}

// ------------------------------------------------------------------------------------------ envelopes
/** Envelope value in dBFS at time t, from the exporter's bytes (0 = floorDb, 255 = 0 dBFS; kept as bytes: 30 tracks
 * of 30 minutes as float32 would be 11 MB). Linear interpolation; a loop's envelope wraps around, another's holds
 * its ends. */
export function envelopeAt(env: Uint8Array, hz: number, t: number, floorDb: number, loop = true): number {
  const n = env.length;
  if (n === 0) return -120;
  let i: number;
  let j: number;
  let f: number;
  if (loop) {
    const x = wrap(t * hz - 0.5, n);
    i = Math.floor(x);
    f = x - i;
    j = (i + 1) % n;
  } else {
    const x = Math.min(n - 1, Math.max(0, t * hz - 0.5));
    i = Math.floor(x);
    f = x - i;
    j = Math.min(n - 1, i + 1);
  }
  return floorDb - (floorDb * (env[i] * (1 - f) + env[j] * f)) / 255;
}

/** dBFS -> 0..1 "how loud is this track now" (-54 dBFS and below = 0, -18 dBFS and above = 1). */
export function loudness01(db: number): number {
  return Math.min(1, Math.max(0, (db + 54) / 36));
}

// ------------------------------------------------------------------------------------------ the audio clock
/** Where the unit was at a known audio-context frame. The mixer (an AudioWorklet) reports one anchor whenever the
 * motion changes: play, pause, seek, a stall for lack of decoded audio and its end, the end of the piece. Between
 * anchors the position advances exactly one frame per context frame, or stands still. */
export interface Anchor {
  frame: number; // AudioContext frame at which this anchor takes effect
  pos: number; // unit frame at that moment
  playing: boolean; // the position advances from here on
  buffering?: boolean; // it stands still because the audio waits for data (the visuals freeze with it)
  jump?: number; // counts seeks: a new value marks a discontinuity
  req?: number; // the last play/seek request the mixer had seen
  ended?: boolean; // the last frame of a piece that does not loop has played
}

/** The anchor in force at context frame f: the latest at or before f (the first one before any). */
export function anchorAt<A extends Anchor>(anchors: readonly A[], f: number): A | undefined {
  for (let i = anchors.length - 1; i >= 0; i--) if (anchors[i].frame <= f) return anchors[i];
  return anchors[0];
}

/** Position (in frames) at context frame f, from the anchor in force there. A loop wraps at `frames`; a piece
 * that does not loop stays at its end. */
export function positionAt(anchors: readonly Anchor[], f: number, frames: number, loop = true): number {
  const a = anchorAt(anchors, f);
  if (!a) return 0;
  if (!a.playing) return a.pos;
  const p = a.pos + (f - a.frame);
  return loop ? wrap(p, frames) : Math.min(frames, Math.max(0, p));
}

/** The visual clock: follows the audio clock's estimate of what is audible now, but moves smoothly (one
 * vsync of jitter in the timestamps would otherwise shake the playhead). It slews towards the target (gently for
 * sub-millisecond jitter, faster for a real offset) and snaps when it is more than 8 ms off (a seek, a stall, a late
 * timestamp under load), so the drawn time is never further than 8 ms from the audio clock; at the default zoom an
 * 8 ms snap moves the playhead by less than a pixel. Returns the new smoothed time. */
export function slewClock(prev: number, predicted: number, target: number, length: number, loop = true, gain = 0.15, snap = 0.008): number {
  // predicted = prev advanced by the frame interval; target = what the audio clock says now
  const fit = (t: number) => (loop ? wrap(t, length) : Math.min(length, Math.max(0, t)));
  let err = target - predicted;
  if (loop) {
    if (err > length / 2) err -= length;
    else if (err < -length / 2) err += length;
  }
  if (Math.abs(err) > snap || !Number.isFinite(prev)) return fit(target);
  // sub-millisecond jitter is smoothed gently; a real offset (a stalled frame, a late timestamp) is caught up fast
  const g = Math.min(0.6, gain + Math.abs(err) * 60);
  return fit(predicted + err * g);
}

/** Did the drawn time jump between two frames, rather than advance by about the frame interval or wrap around a
 * loop's seam? The mixer's anchors flag every seek exactly (Anchor.jump); this catches whatever else moves the
 * clock by more than `tolerance`. */
export function isJump(prevT: number, t: number, dt: number, length: number, loop: boolean, tolerance = 0.25): boolean {
  let d = t - prevT;
  if (loop) {
    if (d < -length / 2) d += length;
    else if (d > length / 2) d -= length;
  }
  return d < -tolerance || d > dt + tolerance;
}

// ------------------------------------------------------------------------------------------ note names and keys
export const PC = ["C", "C♯", "D", "E♭", "E", "F", "F♯", "G", "A♭", "A", "B♭", "B"];
// for the notes a flat minor key does not own (E-flat, B-flat, A-flat minor): the black keys are flats, B is C-flat
export const PC_FLAT = ["C", "D♭", "D", "E♭", "E", "F", "G♭", "G", "A♭", "A", "B♭", "C♭"];
const LETTERS = "CDEFGAB";
const LETTER_PC = [0, 2, 4, 5, 7, 9, 11];
const ACCIDENTALS = ["𝄫", "♭", "", "♯", "𝄪"];

/** The key a label names: "E♭ minor", "G major"; of a way between two ("G minor -> A♭ minor") the one it leaves.
 * letter: 0 = C ... 6 = B; pc: the tonic's pitch class. Null for anything else. */
export function parseKey(label: string): { letter: number; pc: number; minor: boolean } | null {
  const m = /^([A-G])([♭♯b#]?) (major|minor)/.exec(label);
  if (!m) return null;
  const letter = LETTERS.indexOf(m[1]);
  const accidental = m[2] === "♭" || m[2] === "b" ? -1 : m[2] ? 1 : 0;
  return { letter, pc: (LETTER_PC[letter] + accidental + 12) % 12, minor: m[3] === "minor" };
}

const scaleNames = new Map<string, (string | undefined)[]>();

/** The names of a key's own notes, by pitch class: its scale, one letter to a degree, and in minor the raised sixth
 * and seventh as well (D minor owns B and C-sharp besides B-flat and C). */
function ownNotes(key: string): (string | undefined)[] {
  let names = scaleNames.get(key);
  if (names) return names;
  names = new Array<string | undefined>(12);
  const k = parseKey(key);
  if (k) {
    const put = (degree: number, semitones: number) => {
      const letter = (k.letter + degree) % 7;
      const pc = (k.pc + semitones) % 12;
      const accidental = ((pc - LETTER_PC[letter] + 18) % 12) - 6;
      if (accidental >= -2 && accidental <= 2) names![pc] = LETTERS[letter] + ACCIDENTALS[accidental + 2];
    };
    (k.minor ? [0, 2, 3, 5, 7, 8, 10] : [0, 2, 4, 5, 7, 9, 11]).forEach((semitones, degree) => put(degree, semitones));
    if (k.minor) {
      put(5, 9);
      put(6, 11);
    }
  }
  scaleNames.set(key, names);
  return names;
}

/** Note name of a pitch class, spelled for the key: a note the key owns by its degree (E major has G-sharp, E♭ minor
 * G-flat and C-flat, D minor its leading tone C-sharp), any other from a table (flats in the flat minor keys). */
export function spell(pitch: number, key: string): string {
  const pc = ((Math.round(pitch) % 12) + 12) % 12;
  return ownNotes(key)[pc] ?? (/^[A-G]♭ minor/.test(key) ? PC_FLAT : PC)[pc];
}

/** Which key changes are a lift: the music settles a semitone or a whole tone above the key it was in, in the same
 * mode (E-flat minor after D minor; a last chorus a tone up). A label that names the way between two
 * keys ("D minor → E♭ minor") is not a key to settle in and is passed over. */
export function liftKeys(labels: readonly string[]): boolean[] {
  let from: { pc: number; minor: boolean } | null = null;
  return labels.map((label) => {
    const k = /→|->/.test(label) ? null : parseKey(label);
    if (!k) return false;
    const up = from ? (k.pc - from.pc + 12) % 12 : 0;
    const lift = !!from && k.minor === from.minor && (up === 1 || up === 2);
    from = k;
    return lift;
  });
}

// ------------------------------------------------------------------------------------------ motifs in words
/** What a view needs of a motif to name it. */
export interface MotifWords {
  kind: string; // "statement": a whole statement of an idea; "head": its opening cell; any other kind goes by its label
  label: string;
  name: string; // the idea it states, if the piece names it
  key: string;
  bell: boolean;
}

/** The opening cell of a piece's motif in note names ("D–A–B♭–A"), from the motif's own names and the number of
 * notes the piece marks as that cell; empty for a piece that has neither. */
export function headCellNames(names: readonly unknown[] | undefined, cellNotes: number): string {
  if (!names || cellNotes < 1) return "";
  return names.slice(0, cellNotes).filter((n): n is string => typeof n === "string").join("–");
}

/** The banner's first line: which idea, which statement, in which key. A piece that does not name its idea has a
 * leitmotif. */
export function motifTitle(m: MotifWords, headCell: string): string {
  if (m.kind === "statement") return [m.name || "Leitmotif", m.label, m.key].filter(Boolean).join(" · ");
  if (m.kind !== "head") return [m.name, m.label].filter(Boolean).join(" · ");
  return m.bell ? "The head cell, tolled" : headCell ? `The head cell ${headCell}` : "The head cell";
}

/** The label on a motif's band in the note view. */
export function motifTag(m: MotifWords, headCell: string): string {
  if (m.kind === "statement") return `❖ ${[m.name, m.label, m.key].filter(Boolean).join(" · ")}`;
  if (m.kind !== "head") return [m.name, m.label].filter(Boolean).join(" · ");
  return m.bell ? ["\u{1F514}\u{FE0E} head cell", headCell].filter(Boolean).join(" ") : "head cell";
}
