import { describe, expect, it } from "vitest";
import type { Note } from "../data/types";
import {
  activeLo,
  anchorAt,
  barBeatAt,
  barStart,
  barStep,
  dynamicMark,
  headCellNames,
  liftKeys,
  motifTag,
  motifTitle,
  PC,
  PC_FLAT,
  envelopeAt,
  exprAt,
  formatTime,
  indexAt,
  isJump,
  keyAt,
  lowerBound,
  makeSpans,
  makeTimeMap,
  makeTrackNotes,
  noteIntensity,
  onsetRanges,
  positionAt,
  slewClock,
  spanRange,
  spell,
  startedHi,
  stemGain,
  tempoLabel,
  trackGains,
  upperBound,
  visualKind,
  visualLength,
  wrap,
} from "./timeline";

const L = 110; // a loop of 44 bars of 4/4 at 96 BPM

function note(p: Partial<Note>): Note {
  const start = p.start ?? 0;
  const duration = p.duration ?? 1;
  return {
    i: 0, id: 0, track: 0, pitch: 62, start, duration, end: start + duration, velocity: 127, art: "sustain", kind: "glow",
    expr: null, motif: -1, cell: -1, ...p,
  } as Note;
}

/** A constant-tempo table as the exporter writes it: `bars` bars of `bpb` beats at `bpm`. */
function table(bars: number, bpb: number, bpm: number, t0 = 0, n0 = 1) {
  const beat = 60 / bpm;
  const tl = { bars: { n: [] as number[], t: [] as number[], qpm: [] as number[], sig: [] as string[] }, beats: { t: [] as number[], bar: [] as number[] }, end: 0 };
  for (let b = 0; b < bars; b++) {
    tl.bars.n.push(n0 + b);
    tl.bars.t.push(t0 + b * bpb * beat);
    tl.bars.qpm.push(bpm);
    tl.bars.sig.push(`${bpb}/4`);
    for (let k = 0; k < bpb; k++) {
      tl.beats.t.push(t0 + (b * bpb + k) * beat);
      tl.beats.bar.push(b);
    }
  }
  tl.end = t0 + bars * bpb * beat;
  return tl;
}

describe("time and bars", () => {
  it("wraps into the loop", () => {
    expect(wrap(0, L)).toBe(0);
    expect(wrap(110, L)).toBe(0);
    expect(wrap(112.5, L)).toBeCloseTo(2.5, 12);
    expect(wrap(-0.5, L)).toBeCloseTo(109.5, 12);
  });

  it("searches sorted tables", () => {
    const a = [0, 2.5, 5, 5, 7.5];
    expect(upperBound(a, -1)).toBe(0);
    expect(upperBound(a, 0)).toBe(1);
    expect(upperBound(a, 5)).toBe(4);
    expect(upperBound(a, 99)).toBe(5);
    expect(lowerBound(a, 5)).toBe(2);
    expect(lowerBound(a, 5.1)).toBe(4);
    expect(lowerBound(a, 99)).toBe(5);
  });

  it("reads bar:beat from the exported tables (96 BPM, 1 beat = 0.625 s, 1 bar = 2.5 s)", () => {
    const tm = makeTimeMap(table(44, 4, 96));
    expect(barBeatAt(tm, 0)).toMatchObject({ bar: 1, beat: 1, beats: 4 });
    expect(barBeatAt(tm, 0.625)).toMatchObject({ bar: 1, beat: 2 });
    expect(barBeatAt(tm, 2.5)).toMatchObject({ bar: 2, beat: 1 }); // exactly on the bar line
    expect(barBeatAt(tm, 70)).toMatchObject({ bar: 29, beat: 1 }); // the lift to E-flat minor
    expect(barBeatAt(tm, 109.99)).toMatchObject({ bar: 44, beat: 4 });
    const bb = barBeatAt(tm, 1.25 + 0.3125);
    expect(bb.beat).toBe(3);
    expect(bb.beatFrac).toBeCloseTo(0.5, 9);
    expect(bb.barFrac).toBeCloseTo(0.625, 9);
    expect(barStart(tm, 29)).toBe(70);
    expect(tempoLabel(tm)).toBe("96 BPM");
    // at and past the end it stays in the last bar
    expect(barBeatAt(tm, 110)).toMatchObject({ bar: 44, beat: 4, beatFrac: 1 });
  });

  it("follows tempo and metre changes without computing a tempo", () => {
    // 2 bars of 4/4 at 120 (2 s each), then 3 bars of 3/4 at 90 (2 s each), numbered from an upbeat bar 0
    const a = table(2, 4, 120, 0, 0);
    const b = table(3, 3, 90, 4, 2);
    const tm = makeTimeMap({
      bars: { n: [...a.bars.n, ...b.bars.n], t: [...a.bars.t, ...b.bars.t], qpm: [...a.bars.qpm, ...b.bars.qpm], sig: [...a.bars.sig, ...b.bars.sig] },
      beats: { t: [...a.beats.t, ...b.beats.t], bar: [...a.beats.bar, ...b.beats.bar.map((x) => x + 2)] }, end: 10,
    });
    expect(barBeatAt(tm, 3.6)).toMatchObject({ bar: 1, barIndex: 1, beat: 4, beats: 4 });
    expect(barBeatAt(tm, 4)).toMatchObject({ bar: 2, barIndex: 2, beat: 1, beats: 3 });
    const bb = barBeatAt(tm, 4 + 2 / 3 + 1 / 3);
    expect(bb).toMatchObject({ bar: 2, beat: 2, beats: 3 });
    expect(bb.beatFrac).toBeCloseTo(0.5, 9);
    expect(barBeatAt(tm, 9.9)).toMatchObject({ bar: 4, beat: 3 });
    expect(barStart(tm, 3)).toBe(6);
    expect(tempoLabel(tm)).toBe("90–120 BPM");
  });

  it("steps by bars (the arrow keys)", () => {
    const tm = makeTimeMap(table(44, 4, 96));
    expect(barStep(tm, 3, 1, true)).toBe(5);
    expect(barStep(tm, 5, 1, true)).toBe(7.5); // on a bar line: the next one
    expect(barStep(tm, 3, -1, true)).toBe(2.5);
    expect(barStep(tm, 5, -1, true)).toBe(2.5);
    expect(barStep(tm, 5.2, -1, true, 2)).toBe(2.5); // playing: skip the line just passed
    expect(barStep(tm, 108, 1, true)).toBe(0); // a loop goes round
    expect(barStep(tm, 1, -1, true, 2)).toBe(107.5);
    expect(barStep(tm, 108, 1, false)).toBe(107.5); // a piece that ends stays in its last bar
    expect(barStep(tm, 1, -1, false, 2)).toBe(0);
  });

  it("formats times", () => {
    expect(formatTime(70)).toBe("1:10.0");
    expect(formatTime(9.96)).toBe("0:09.9");
    expect(formatTime(110, false)).toBe("1:50");
  });

  it("finds sections, chords and keys", () => {
    const sections = [
      { start: 0, end: 20 },
      { start: 20, end: 50 },
      { start: 50, end: 90 },
      { start: 90, end: 110 },
    ];
    expect(indexAt(sections, 0)).toBe(0);
    expect(indexAt(sections, 19.999)).toBe(0);
    expect(indexAt(sections, 20)).toBe(1);
    expect(indexAt(sections, 109.9)).toBe(3);
    expect(indexAt(sections, 110)).toBe(-1);
    const harmony = [
      { start: 0, end: 2.5, label: "Dm" },
      { start: 3.75, end: 5, label: "Gm" }, // a gap: no chord in 2.5-3.75
    ];
    expect(indexAt(harmony, 1)).toBe(0);
    expect(indexAt(harmony, 3)).toBe(-1);
    expect(indexAt(harmony, 4)).toBe(1);
    const keys = [
      { start: 0, bar: 1, label: "D minor", detail: "" },
      { start: 60, bar: 25, label: "D minor → E♭ minor", detail: "" },
      { start: 70, bar: 29, label: "E♭ minor", detail: "" },
      { start: 80, bar: 33, label: "D minor", detail: "lament bass" },
    ];
    expect(keyAt(keys, -1)).toBe(-1);
    expect(keyAt(keys, 0)).toBe(0);
    expect(keyAt(keys, 69.99)).toBe(1);
    expect(keyAt(keys, 70)).toBe(2);
    expect(keyAt(keys, 100)).toBe(3);
  });

  it("finds what overlaps a time span by binary search", () => {
    // motifs sorted by start; the longest lasts 7.5 s
    const motifs = [{ start: 2.5, end: 6.9 }, { start: 10, end: 17.5 }, { start: 30, end: 31 }, { start: 30.5, end: 33 }, { start: 90, end: 95 }];
    const sp = makeSpans(motifs);
    expect(sp.maxLen).toBeCloseTo(7.5, 9);
    const overlapping = (a: number, b: number) => {
      const [lo, hi] = spanRange(sp, a, b);
      const out: number[] = [];
      for (let i = lo; i < hi; i++) if (motifs[i].end > a && motifs[i].start <= b) out.push(i);
      return out;
    };
    expect(overlapping(0, 2)).toEqual([]);
    expect(overlapping(17, 30.2)).toEqual([1, 2]);
    expect(overlapping(31.5, 60)).toEqual([3]);
    expect(overlapping(0, 110)).toEqual([0, 1, 2, 3, 4]);
    // the search looks at a few neighbours, not at the list
    expect(spanRange(sp, 31.5, 32)).toEqual([2, 4]);
  });
});

describe("mixer", () => {
  it("fades stems like the game", () => {
    expect(stemGain(0.1, [0.12, 0.3])).toBe(0);
    expect(stemGain(0.21, [0.12, 0.3])).toBeCloseTo(0.5, 9);
    expect(stemGain(0.3, [0.12, 0.3])).toBe(1);
    expect(stemGain(0.75, [0.62, 0.88])).toBeCloseTo(0.5, 9);
    expect(stemGain(0, null)).toBe(1);
  });

  it("applies mute and solo", () => {
    const stems = [0, 0, 1];
    const g = [1, 0.5]; // gain per stem
    expect(trackGains(stems, g, [false, false, false], [false, false, false])).toEqual([1, 1, 0.5]);
    expect(trackGains(stems, g, [true, false, false], [false, false, false])).toEqual([0, 1, 0.5]);
    expect(trackGains(stems, g, [false, false, false], [false, false, true])).toEqual([0, 0, 0.5]);
    expect(trackGains(stems, g, [false, false, true], [false, false, true])).toEqual([0, 0, 0]); // mute wins
  });
});

describe("notes", () => {
  it("interpolates expression curves", () => {
    const e: [number, number][] = [[0, 0.8], [1.375, 1.0], [2.5, 0.85]];
    expect(exprAt(e, -1)).toBe(0.8);
    expect(exprAt(e, 0.6875)).toBeCloseTo(0.9, 9);
    expect(exprAt(e, 2.5)).toBe(0.85);
    expect(exprAt(e, 9)).toBe(0.85);
    expect(exprAt(null, 1)).toBe(1);
  });

  it("classifies articulations", () => {
    expect(visualKind("staccato", "strings", "cellos")).toBe("flash");
    expect(visualKind("pizzicato", "strings", "basses")).toBe("flash");
    expect(visualKind("hit", "percussion", "taiko")).toBe("flash");
    expect(visualKind("hit", "bells", "church_bell")).toBe("ring");
    expect(visualKind("hit", "percussion", "timpani")).toBe("ring");
    expect(visualKind("legato", "strings", "violins")).toBe("glow");
    expect(visualKind("aah", "choir", "choir")).toBe("glow");
    expect(visualKind("tremolo", "strings", "violins")).toBe("shimmer");
    expect(visualKind("roll", "percussion", "timpani")).toBe("shimmer");
    expect(visualKind("swell", "percussion", "fx")).toBe("swell");
    expect(visualKind("sustain", "keys", "piano_felt")).toBe("ring");
  });

  it("shapes intensity by articulation and velocity", () => {
    const glow = note({ start: 10, duration: 2, expr: [[0, 0.5], [2, 1]] });
    expect(noteIntensity(glow, -0.1, 1)).toBe(0);
    expect(noteIntensity(glow, 1, 1)).toBeCloseTo(0.75, 9);
    expect(noteIntensity(glow, 2.3, 1)).toBeCloseTo(Math.exp(-1), 9);
    expect(noteIntensity(glow, 4, 1)).toBe(0);
    const soft = note({ start: 10, duration: 2, velocity: 0 });
    expect(noteIntensity(soft, 1, 1)).toBeCloseTo(0.2, 9);
    const flash = note({ start: 10, duration: 0.1, kind: "flash" });
    expect(noteIntensity(flash, 0, 1)).toBeCloseTo(1, 9);
    expect(noteIntensity(flash, 0.3, 1)).toBeLessThan(0.1);
    const ring = note({ start: 10, duration: 0.6, kind: "ring" });
    expect(noteIntensity(ring, 3.2, 3.2)).toBeCloseTo(Math.exp(-1), 9);
    const swell = note({ start: 10, duration: 2, kind: "swell" });
    expect(noteIntensity(swell, 0.5, 1)).toBeLessThan(noteIntensity(swell, 1.9, 1));
    expect(noteIntensity(swell, 1.999, 1)).toBeCloseTo(1, 2);
  });

  it("knows how long a note can be seen: exactly as long as its intensity is not zero", () => {
    for (const kind of ["flash", "glow", "shimmer", "ring", "swell"] as const) {
      for (const duration of [0.05, 0.6, 4, 17.8]) {
        const n = note({ start: 0, duration, kind });
        const len = visualLength(kind, duration, 1.6);
        expect(len).toBeGreaterThanOrEqual(duration);
        expect(noteIntensity(n, len + 1e-6, 1.6)).toBe(0);
        if (len > duration) expect(noteIntensity(n, len - 1e-3, 1.6)).toBeGreaterThan(0);
      }
    }
  });

  it("finds the notes that matter at a time without looking at the rest", () => {
    // a track of 2000 eighth notes (0.25 s apart, 0.2 s long) under one long pedal note at 100 s for 17.8 s
    const list: Note[] = [];
    for (let k = 0; k < 2000; k++) list.push(note({ start: k * 0.25, duration: 0.2 }));
    list.push(note({ start: 100, duration: 17.8 }));
    list.sort((a, b) => a.start - b.start);
    const tn = makeTrackNotes(list, 0.5);
    expect(tn.maxDur).toBe(17.8);
    const seen = (t: number) => {
      const out: number[] = [];
      for (let k = activeLo(tn, t); k < startedHi(tn, t); k++) if (noteIntensity(tn.notes[k], t - tn.start[k], 0.5) > 0) out.push(tn.notes[k].start);
      return out;
    };
    const brute = (t: number) => list.filter((n) => noteIntensity(n, t - n.start, 0.5) > 0).map((n) => n.start);
    for (const t of [0, 0.1, 37.33, 99.99, 100, 104.2, 117.7, 118.6, 119, 400, 499.9, 600]) expect(seen(t)).toEqual(brute(t));
    // away from the pedal a frame touches the handful of notes around now ...
    expect(startedHi(tn, 50) - activeLo(tn, 50)).toBeLessThan(8);
    // ... under it, the notes since it began (it is still sounding), and afterwards a handful again
    expect(startedHi(tn, 110) - activeLo(tn, 110)).toBe(41);
    expect(startedHi(tn, 300) - activeLo(tn, 300)).toBeLessThan(8);
    expect(() => makeTrackNotes([note({ start: 2 }), note({ start: 1 })], 1)).toThrow();
  });

  it("finds notes that ring across the loop seam", () => {
    // the organ pedal: written at 109.689 s for 17.8 s; in a loop of 110 s it still sounds until 17.5 s
    const tn = makeTrackNotes([note({ start: 50, duration: 2 }), note({ start: 109.689, duration: 17.812 })], 0.5);
    const wrapped = (t: number) => {
      const out: number[] = [];
      for (let k = Math.max(startedHi(tn, t), activeLo(tn, t + L)); k < tn.notes.length; k++) out.push(t + L - tn.start[k]);
      return out;
    };
    expect(wrapped(5)).toHaveLength(1);
    expect(wrapped(5)[0]).toBeCloseTo(5.311, 9);
    expect(wrapped(17.4)).toHaveLength(1);
    expect(wrapped(19)).toEqual([]); // 0.9 s after its end the glow is gone
    expect(wrapped(60)).toEqual([]);
  });

  it("marks dynamics", () => {
    expect([26, 45, 55, 70, 85, 100, 119].map(dynamicMark)).toEqual(["pp", "p", "mp", "mf", "f", "ff", "fff"]);
  });

  it("detects onsets crossed between frames, also across the seam", () => {
    const start = [0, 5, 10, 50, 109.995];
    const out = new Int32Array(4);
    const crossed = (prevT: number, t: number, loop = true) => {
      const n = onsetRanges(start, prevT, t, L, loop, out);
      const hit: number[] = [];
      for (let r = 0; r < n; r++) for (let k = out[2 * r]; k < out[2 * r + 1]; k++) hit.push(start[k]);
      return hit;
    };
    expect(crossed(9.99, 10.01)).toEqual([10]);
    expect(crossed(10.01, 10.02)).toEqual([]);
    expect(crossed(109.99, 0.01)).toEqual([109.995, 0]); // the seam: the end of the loop and its start
    expect(crossed(5, 5)).toEqual([]);
    expect(crossed(109.99, 0.01, false)).toEqual([]); // a piece that does not loop has no seam
  });

  it("a step backwards is not the seam: no burst of onsets after a seek back", () => {
    // before the fix, any frame with t < prevT counted as the seam and fired every note outside (t, prevT]
    const start = Float64Array.from({ length: 1815 }, (_, k) => (k * 110) / 1815);
    const out = new Int32Array(4);
    const count = (prevT: number, t: number) => {
      const n = onsetRanges(start, prevT, t, L, true, out);
      let c = 0;
      for (let r = 0; r < n; r++) c += out[2 * r + 1] - out[2 * r];
      return c;
    };
    expect(count(60, 20)).toBe(0); // a seek back by 40 s
    expect(count(60, 58)).toBe(0); // a bar back
    expect(count(60, 59.999)).toBe(0); // the clock settling by a millisecond
    expect(count(109.99, 0.01)).toBeLessThan(3); // the real seam
    // and the frame loop flags the seek, whichever way it goes
    expect(isJump(60, 20, 1 / 60, L, true)).toBe(true);
    expect(isJump(20, 60, 1 / 60, L, true)).toBe(true);
    expect(isJump(60, 60.0167, 1 / 60, L, true)).toBe(false);
    expect(isJump(109.99, 0.006, 1 / 60, L, true)).toBe(false); // the seam is not a jump
    expect(isJump(109.99, 0.006, 1 / 60, L, false)).toBe(true); // unless the piece does not loop
    expect(isJump(60, 60.1, 0.1, L, true)).toBe(false); // a slow frame
  });
});

describe("envelopes", () => {
  it("decodes and interpolates", () => {
    const env = Uint8Array.of(0, 255, 255, 0);
    // frame k covers [k, k+1)/hz; its value sits at the frame centre; 0 = the floor (-80 dBFS), 255 = 0 dBFS
    expect(envelopeAt(env, 50, 0.5 / 50, -80)).toBeCloseTo(-80, 6);
    expect(envelopeAt(env, 50, 1 / 50, -80)).toBeCloseTo(-40, 6);
    expect(envelopeAt(env, 50, 1.5 / 50, -80)).toBeCloseTo(0, 6);
    expect(envelopeAt(env, 50, 4 / 50, -80)).toBeCloseTo(-80, 6); // wraps
    // a piece that does not loop holds its first and last values instead
    expect(envelopeAt(env, 50, 0, -80, false)).toBeCloseTo(-80, 6);
    expect(envelopeAt(env, 50, 1 / 50, -80, false)).toBeCloseTo(-40, 6);
    expect(envelopeAt(env, 50, 99, -80, false)).toBeCloseTo(-80, 6);
    expect(envelopeAt(new Uint8Array(0), 50, 1, -80)).toBe(-120);
  });
});

describe("audio clock", () => {
  const F = 5_280_000; // loop frames at 48 kHz
  it("maps context frames to loop frames through play, pause and seek anchors", () => {
    const anchors = [
      { frame: 1000, pos: 0, playing: true },
      { frame: 49000, pos: 48000, playing: false }, // paused after 1 s
      { frame: 100000, pos: 3_360_000, playing: true }, // seek to 1:10 and play
    ];
    expect(positionAt(anchors, 1000, F)).toBe(0);
    expect(positionAt(anchors, 25000, F)).toBe(24000);
    expect(positionAt(anchors, 80000, F)).toBe(48000); // held while paused
    expect(positionAt(anchors, 148000, F)).toBe(3_408_000);
  });

  it("wraps seamlessly at the loop end", () => {
    const anchors = [{ frame: 0, pos: F - 100, playing: true }];
    expect(positionAt(anchors, 99, F)).toBe(F - 1);
    expect(positionAt(anchors, 100, F)).toBe(0);
    expect(positionAt(anchors, 100 + F, F)).toBe(0);
  });

  it("holds the position through a stall and stops at the end of a piece that does not loop", () => {
    const anchors = [
      { frame: 0, pos: 0, playing: true, jump: 0 },
      { frame: 48000, pos: 48000, playing: false, buffering: true, jump: 0 }, // the ring ran dry after 1 s
      { frame: 60000, pos: 48000, playing: true, jump: 0 }, // 0.25 s later it goes on from the same frame
      { frame: 70000, pos: 58000, playing: false, buffering: true, jump: 1 }, // a seek that has to decode
      { frame: 70000, pos: 2_000_000, playing: false, buffering: true, jump: 1 },
      { frame: 74800, pos: 2_000_000, playing: true, jump: 1 },
    ];
    expect(positionAt(anchors, 47999, F, false)).toBe(47999);
    for (const f of [48000, 50000, 59999]) expect(positionAt(anchors, f, F, false)).toBe(48000); // frozen
    expect(positionAt(anchors, 60001, F, false)).toBe(48001);
    expect(anchorAt(anchors, 59999)).toMatchObject({ buffering: true });
    // two anchors on one frame: the later one counts
    expect(positionAt(anchors, 70000, F, false)).toBe(2_000_000);
    expect(anchorAt(anchors, 72000)?.jump).toBe(1);
    expect(positionAt(anchors, 74800 + 123, F, false)).toBe(2_000_123);
    // the end: a playing anchor never runs past the last frame; the mixer then reports the stop
    const end = [{ frame: 0, pos: F - 100, playing: true }];
    expect(positionAt(end, 99, F, false)).toBe(F - 1);
    expect(positionAt(end, 100, F, false)).toBe(F);
    expect(positionAt(end, 5000, F, false)).toBe(F);
  });

  it("smooths the visual clock without drifting, and snaps on jumps", () => {
    // jittery target (+-2 ms) around a perfect clock: the smoothed clock stays within 2 ms of the truth
    let vis = NaN;
    let truth = 10;
    let worst = 0;
    const dt = 1 / 60;
    for (let k = 0; k < 600; k++) {
      truth += dt;
      const jitter = (k % 2 ? 1 : -1) * 0.002;
      vis = slewClock(vis, Number.isFinite(vis) ? vis + dt : truth, truth + jitter, L);
      if (k > 30) worst = Math.max(worst, Math.abs(vis - truth));
    }
    expect(worst).toBeLessThan(0.002);
    expect(slewClock(10, 10.016, 70, L)).toBe(70); // a seek snaps
    expect(slewClock(109.99, 110.006, 0.005, L)).toBeCloseTo(0.006 - (0.15 + 0.06) * 0.001, 9); // the seam is not a jump
    // a 6 ms offset (a late timestamp under load) is mostly caught up within a few frames
    let v = 10;
    for (let k = 0; k < 4; k++) v = slewClock(v, v, 10.006, L);
    expect(10.006 - v).toBeLessThan(0.0015);
    expect(slewClock(10, 10, 10.009, L)).toBe(10.009); // above 8 ms it snaps: never further off than that
    // a piece that does not loop: the end is the end, not the start
    expect(slewClock(109.99, 110.006, 110, L, false)).toBeCloseTo(110, 9);
    expect(slewClock(110, 110, 110, L, false)).toBe(110);
    expect(slewClock(109.99, 110.006, 0.005, L, false)).toBe(0.005); // back at the start: a jump
  });

  it("freezes with the audio: while it stalls the drawn time does not move", () => {
    // the frame loop predicts prev + dt only while the anchor in force is playing
    let vis = 20;
    for (let k = 0; k < 30; k++) vis = slewClock(vis, vis, 20, L); // stalled at 20 s for 30 frames
    expect(vis).toBe(20);
  });
});

describe("note names", () => {
  it("spells by key", () => {
    // statement 4 in E-flat minor: Eb Bb Cb Bb Ab Gb F D Eb
    expect([63, 70, 71, 70, 68, 66, 65, 62, 63].map((p) => spell(p, "E♭ minor"))).toEqual(
      ["E♭", "B♭", "C♭", "B♭", "A♭", "G♭", "F", "D", "E♭"]);
    // D minor keeps its leading tone C-sharp
    expect([62, 69, 70, 69, 67, 65, 64, 61, 62].map((p) => spell(p, "D minor"))).toEqual(
      ["D", "A", "B♭", "A", "G", "F", "E", "C♯", "D"]);
  });

  it("spells every note of the minor keys it began with as it always did", () => {
    // the rule the app had while it played only one piece: flats in the flat minor keys, one table otherwise
    const was = (pc: number, key: string) => (/^[A-G]♭ minor/.test(key) ? PC_FLAT : PC)[pc];
    for (const key of ["D minor", "E♭ minor", "B♭ minor", "G minor", "G minor -> A♭ minor"]) {
      for (let pc = 0; pc < 12; pc++) expect(`${key}: ${spell(60 + pc, key)}`).toBe(`${key}: ${was(pc, key)}`);
    }
  });

  it("spells a key's own notes by their degree, in any key", () => {
    const scale = (key: string, pitches: number[]) => pitches.map((p) => spell(p, key)).join(" ");
    expect(scale("F major", [65, 67, 69, 70, 72, 74, 76])).toBe("F G A B♭ C D E");
    expect(scale("G major", [67, 69, 71, 72, 74, 76, 78])).toBe("G A B C D E F♯");
    expect(scale("E major", [64, 66, 68, 69, 71, 73, 75])).toBe("E F♯ G♯ A B C♯ D♯");
    expect(scale("A♭ major", [68, 70, 72, 73, 75, 77, 79])).toBe("A♭ B♭ C D♭ E♭ F G");
    expect(scale("F♯ minor", [66, 68, 69, 71, 73, 74, 76, 75, 77])).toBe("F♯ G♯ A B C♯ D E D♯ E♯");
    expect(scale("C minor", [60, 62, 63, 65, 67, 68, 70, 69, 71])).toBe("C D E♭ F G A♭ B♭ A B");
    // the lemon motif in both of its keys
    expect(scale("F major", [60, 69, 67, 64, 62])).toBe("C A G E D");
    expect(scale("G major", [62, 71, 69, 66, 64])).toBe("D B A F♯ E");
    // a note the key does not own, and a key the label does not name: the table
    expect(spell(63, "G major")).toBe("E♭");
    expect(spell(61, "")).toBe("C♯");
  });
});

describe("keys", () => {
  it("finds the lift: a key a step above the one before, in the same mode", () => {
    // a lift in minor: the way to E-flat minor is not a key; E-flat minor is the lift; the way back down is not one
    expect(liftKeys(["D minor", "D minor → E♭ minor", "E♭ minor", "D minor"])).toEqual([false, false, true, false]);
    // Lemon Street: the last head a tone up
    expect(liftKeys(["F major", "G major"])).toEqual([false, true]);
    // Beethoven's finale: major and minor of one tonic are no lift; nor a third up, nor a step up into another mode
    expect(liftKeys(["C minor", "C major", "C minor", "C major"])).toEqual([false, false, false, false]);
    expect(liftKeys(["A♭ major", "C major", "D minor", "E♭ minor", "F minor", "nowhere", "G minor"])).toEqual([false, false, false, true, true, false, true]);
    expect(liftKeys([])).toEqual([]);
  });
});

describe("motifs in words", () => {
  const m = (kind: string, label: string, key: string, bell = false, name = "") => ({ kind, label, key, bell, name });

  it("names a leitmotif the piece gives no name, and its head cell, as before", () => {
    const cell = headCellNames(["D", "A", "B♭", "A", "G", "F", "E", "C♯", "D"], 4);
    expect(cell).toBe("D–A–B♭–A");
    expect(motifTitle(m("statement", "Statement 4", "E♭ minor"), cell)).toBe("Leitmotif · Statement 4 · E♭ minor");
    expect(motifTitle(m("head", "Head cell", "D minor"), cell)).toBe("The head cell D–A–B♭–A");
    expect(motifTitle(m("head", "Head cell, tolled", "D minor", true), cell)).toBe("The head cell, tolled");
    expect(motifTag(m("statement", "Statement 4", "E♭ minor"), cell)).toBe("❖ Statement 4 · E♭ minor");
    expect(motifTag(m("head", "Head cell", "D minor"), cell)).toBe("head cell");
    expect(motifTag(m("head", "Head cell, tolled", "D minor", true), cell)).toBe("\u{1F514}\u{FE0E} head cell D–A–B♭–A");
  });

  it("names another piece's idea by the name the piece gives it", () => {
    expect(motifTitle(m("statement", "Statement 1", "F major", false, "The tune"), "")).toBe("The tune · Statement 1 · F major");
    expect(motifTag(m("statement", "Statement 1", "F major", false, "The tune"), "")).toBe("❖ The tune · Statement 1 · F major");
    // no key, no name, no cell: nothing is left dangling
    expect(motifTitle(m("statement", "Statement 2", ""), "")).toBe("Leitmotif · Statement 2");
    expect(motifTitle(m("head", "Head cell", ""), "")).toBe("The head cell");
    expect(motifTag(m("head", "Head cell", "", true), "")).toBe("\u{1F514}\u{FE0E} head cell");
    // any other kind goes by its label
    expect(motifTitle(m("answer", "The answer", "C minor", false, "Fate motif"), "")).toBe("Fate motif · The answer");
    expect(motifTag(m("answer", "The answer", "C minor"), "")).toBe("The answer");
  });

  it("takes the head cell from the motif's own names, as many as the piece marks", () => {
    expect(headCellNames(["C", "E", "G"], 2)).toBe("C–E");
    expect(headCellNames(["C", "E", "G"], 0)).toBe("");
    expect(headCellNames(undefined, 4)).toBe("");
  });
});
