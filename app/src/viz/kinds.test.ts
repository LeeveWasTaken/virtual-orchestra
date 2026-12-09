// From a track's visual kind to what the stage draws. The first half pins an orchestra for the nave (organ and pedal,
// a tower bell and chimes, choir, a synth sub): its 26 tracks must get exactly what the stage drew for them when it
// still chose by track id (the old rules are written out below).
import { describe, expect, it } from "vitest";
import { ringTime, visualKind } from "../core/timeline";
import { type Burst, type SeatPlan, type TrackLook, type Visual, emptyBurst, onsetBurst, seatPlan, structures } from "./kinds";

type Row = [id: string, instrument: string, family: string, players: number, pitched: boolean, lo: number, hi: number, visual: Visual];
const look = (rows: Row[]): TrackLook[] => rows.map(([id, instrument, family, players, pitched, lo, hi, visual]) => ({ id, instrument, family, players, pitched, pitchRange: [lo, hi], visual }));

// the nave orchestra's 26 tracks, as music/export writes them into piece.v2.json
const NAVE = look([
  ["church_bell", "church_bell", "bells", 1, true, 38, 58, "tower-bell"], ["tubular_bells", "tubular_bells", "bells", 1, true, 62, 70, "chimes"],
  ["music_box", "music_box", "bells", 1, true, 74, 82, "sparkle"], ["coins", "coins", "bells", 1, false, 62, 62, "sparkle"],
  ["clarinet", "clarinet", "woodwinds", 2, true, 50, 78, "section"], ["bassoon", "bassoon", "woodwinds", 2, true, 39, 59, "section"],
  ["horns", "horns", "brass", 4, true, 49, 71, "section"], ["trumpets", "trumpets", "brass", 3, true, 57, 71, "section"],
  ["trombones", "trombones", "brass", 3, true, 34, 59, "section"], ["tuba", "tuba", "brass", 1, true, 26, 47, "section"],
  ["timpani", "timpani", "percussion", 4, true, 38, 48, "kettles"], ["taiko", "taiko", "percussion", 3, false, 36, 43, "drums"],
  ["bass_drum", "bass_drum", "percussion", 1, false, 35, 35, "drums"], ["cymbals", "cymbals", "percussion", 3, false, 49, 54, "cymbals"],
  ["fx", "fx", "percussion", 1, false, 36, 61, "fx"], ["organ", "organ", "keys", 1, true, 50, 71, "organ"],
  ["organ_pedal", "organ_pedal", "keys", 1, true, 26, 41, "organ"], ["piano", "piano_concert", "keys", 1, true, 24, 50, "piano"],
  ["piano_felt", "piano_felt", "keys", 1, true, 21, 58, "piano"], ["choir", "choir", "choir", 24, true, 41, 83, "choir"],
  ["violins1", "violins", "strings", 14, true, 61, 83, "section"], ["violins2", "violins", "strings", 12, true, 55, 71, "section"],
  ["violas", "violas", "strings", 10, true, 52, 71, "section"], ["cellos", "cellos", "strings", 8, true, 36, 65, "section"],
  ["basses", "basses", "strings", 6, true, 28, 41, "section"], ["sub", "synth_sub", "synth", 1, true, 27, 41, "glow"],
]);

/** What the stage drew for a track of the nave orchestra when it went by track ids (stage.ts before this change). */
function byId(t: TrackLook): SeatPlan {
  const figure = t.id === "timpani" ? "kettles" : t.id === "taiko" || t.id === "bass_drum" ? "drums" : t.id === "cymbals" ? "cymbals" : t.id === "choir" ? "risers"
    : t.id === "piano" || t.id === "piano_felt" ? "piano" : null;
  return {
    lights: ["organ", "organ_pedal", "church_bell", "sub"].includes(t.id) ? "none" : t.id === "choir" ? "risers" : "rows",
    figure,
    count: t.id === "timpani" ? 4 : t.id === "taiko" ? 3 : t.id === "bass_drum" ? 1 : 0,
    onset: t.id === "church_bell" ? "toll" : t.family === "bells" ? "struck" : t.id === "cymbals" || t.id === "fx" ? "crash" : t.family === "percussion" ? "drum" : "accent",
    sparks: t.id === "coins",
    hover: t.family === "bells" ? 0 : 0.025,
    labelUnder: t.id === "sub",
  };
}

describe("the stage's plan for the nave orchestra", () => {
  it("is what the stage drew by track id, for every track", () => {
    for (let i = 0; i < NAVE.length; i++) expect(seatPlan(NAVE, i), NAVE[i].id).toEqual(byId(NAVE[i]));
  });

  it("finds the organ's manual and pedal and the bell tower with its chimes", () => {
    const ix = (id: string) => NAVE.findIndex((t) => t.id === id);
    expect(structures(NAVE)).toEqual({
      organ: { manuals: [ix("organ")], pedal: ix("organ_pedal"), anchor: ix("organ") },
      tower: { bell: ix("church_bell"), chimes: ix("tubular_bells") },
    });
  });

  it("gives every note the look and the ring time it had (the track's visual kind agrees with its instrument)", () => {
    // the articulations each track plays
    const played: Record<string, string> = {
      church_bell: "hit", tubular_bells: "hit", music_box: "hit", coins: "hit", clarinet: "sustain legato", bassoon: "sustain legato staccato",
      horns: "sustain legato marcato", trumpets: "marcato legato sustain", trombones: "sustain legato staccato marcato", tuba: "sustain marcato legato",
      timpani: "roll hit swell", taiko: "hit roll", bass_drum: "hit roll", cymbals: "hit swell", fx: "hit swell", organ: "sustain legato",
      organ_pedal: "sustain legato", piano: "sustain", piano_felt: "sustain", choir: "ooh legato aah mmm", violins1: "tremolo sustain legato marcato",
      violins2: "tremolo sustain legato", violas: "sustain legato staccato tremolo marcato", cellos: "sustain legato staccato",
      basses: "tremolo pizzicato staccato sustain legato", sub: "sub legato",
    };
    for (const t of NAVE) {
      expect(ringTime(t.family, t.instrument, t.visual), t.id).toBe(ringTime(t.family, t.instrument));
      for (const a of played[t.id].split(" ")) expect(visualKind(a, t.family, t.instrument, t.visual), `${t.id} ${a}`).toBe(visualKind(a, t.family, t.instrument));
    }
  });
});

describe("the stage's plan for any piece", () => {
  const one = (visual: Visual, over: Partial<TrackLook> = {}) => {
    const tracks = look([["x", "x", "strings", 2, true, 48, 72, visual]]).map((t) => ({ ...t, ...over }));
    return seatPlan(tracks, 0);
  };

  it("has something for every visual kind of the format", () => {
    const kinds: Visual[] = ["section", "kettles", "drums", "cymbals", "fx", "organ", "piano", "harp", "choir", "tower-bell", "chimes", "sparkle", "mallets", "glow"];
    const plans = Object.fromEntries(kinds.map((k) => [k, one(k)]));
    expect(Object.fromEntries(kinds.map((k) => [k, [plans[k].lights, plans[k].figure, plans[k].onset]]))).toEqual({
      section: ["rows", null, "accent"], kettles: ["rows", "kettles", "drum"], drums: ["rows", "drums", "drum"], cymbals: ["rows", "cymbals", "crash"],
      fx: ["rows", null, "crash"], organ: ["none", null, "accent"], piano: ["rows", "piano", "accent"], harp: ["rows", "harp", "accent"],
      choir: ["risers", "risers", "accent"], "tower-bell": ["none", null, "toll"], chimes: ["rows", "chimes", "struck"], sparkle: ["rows", null, "struck"],
      mallets: ["rows", "mallets", "struck"], glow: ["none", null, "accent"],
    });
    expect(plans.glow.labelUnder).toBe(true);
  });

  it("draws as many kettles and drums as there are players (Beethoven writes for two timpani)", () => {
    expect(one("kettles", { players: 2 })).toMatchObject({ figure: "kettles", count: 2 });
    expect(one("kettles", { players: 1 }).count).toBe(2); // a single kettle would read as a drum
    expect(one("kettles", { players: 9 }).count).toBe(5);
    expect(one("drums", { players: 1 }).count).toBe(1);
    expect(one("drums", { players: 3 }).count).toBe(3);
  });

  it("lets a section follow its family: percussion strikes, bells ring, everything else throws embers on accents", () => {
    expect(one("section", { family: "percussion" }).onset).toBe("drum");
    expect(one("section", { family: "bells" })).toMatchObject({ onset: "struck", hover: 0 });
    expect(one("section", { family: "brass" })).toMatchObject({ onset: "accent", hover: 0.025 });
  });

  it("scatters sparks only for unpitched glitter", () => {
    expect(one("sparkle", { pitched: true }).sparks).toBe(false);
    expect(one("sparkle", { pitched: false }).sparks).toBe(true);
  });

  it("hangs one bell in the tower; a second one, and chimes without a tower, stand at their seats", () => {
    const two = look([["b1", "bell", "bells", 1, true, 40, 50, "tower-bell"], ["b2", "bell", "bells", 1, true, 40, 50, "tower-bell"], ["c", "chimes", "bells", 1, true, 60, 70, "chimes"]]);
    expect(structures(two).tower).toEqual({ bell: 0, chimes: 2 });
    expect(seatPlan(two, 0)).toMatchObject({ lights: "none", onset: "toll", figure: null });
    expect(seatPlan(two, 1)).toMatchObject({ lights: "rows", onset: "struck", figure: "bell" });
    expect(seatPlan(two, 2).figure).toBe(null); // behind the tower's windows
    const alone = look([["c", "chimes", "bells", 1, true, 60, 70, "chimes"]]);
    expect(structures(alone).tower).toBe(null);
    expect(seatPlan(alone, 0).figure).toBe("chimes");
    // a room without a tower (the stage clears the tower's chimes there): the chimes get their frame
    const st = structures(two);
    st.tower!.chimes = null;
    expect(seatPlan(two, 2, st).figure).toBe("chimes");
  });

  it("tells an organ's pedal from its manuals by name, or by which reaches lowest", () => {
    const named = look([["great", "organ", "keys", 1, true, 36, 96, "organ"], ["swell", "organ", "keys", 1, true, 48, 96, "organ"], ["feet", "organ_pedal", "keys", 1, true, 24, 55, "organ"]]);
    expect(structures(named).organ).toEqual({ manuals: [0, 1], pedal: 2, anchor: 0 });
    const unnamed = look([["upper", "organ", "keys", 1, true, 48, 96, "organ"], ["lower", "organ", "keys", 1, true, 24, 60, "organ"]]);
    expect(structures(unnamed).organ).toEqual({ manuals: [0], pedal: 1, anchor: 0 });
    const single = look([["org", "organ", "keys", 1, true, 36, 96, "organ"]]);
    expect(structures(single).organ).toEqual({ manuals: [0], pedal: null, anchor: 0 });
    expect(structures(look([["v", "violins", "strings", 14, true, 55, 90, "section"]]))).toEqual({ organ: null, tower: null });
  });

  it("makes struck and plucked instruments ring, whatever the articulation is called", () => {
    expect(visualKind("sustain", "percussion", "marimba", "mallets")).toBe("ring");
    expect(visualKind("sustain", "strings", "harp_concert", "harp")).toBe("ring");
    expect(visualKind("hit", "percussion", "xylophone", "mallets")).toBe("ring");
    expect(visualKind("hit", "percussion", "snare", "drums")).toBe("flash");
    expect(visualKind("sustain", "woodwinds", "flute", "section")).toBe("glow");
    expect(ringTime("percussion", "marimba", "mallets")).toBe(1.2);
    expect(ringTime("strings", "harp_concert", "harp")).toBe(1.3);
    expect(ringTime("percussion", "big_bell", "tower-bell")).toBe(3.2);
  });
});

// ------------------------------------------------------------------------------------------ onsets
describe("what a note's start throws", () => {
  const note = (velocity: number, art = "hit", kind: "flash" | "glow" | "shimmer" | "ring" | "swell" = "ring") => ({ velocity, art, kind });
  const plan = (id: string) => seatPlan(NAVE, NAVE.findIndex((t) => t.id === id));
  const throwIt = (id: string, n: ReturnType<typeof note>): Burst | null => {
    const b = emptyBurst();
    return onsetBurst(plan(id), n, NAVE.find((t) => t.id === id)!.players, b) ? b : null;
  };

  it("a toll: the bell swings, two wide rings (gold, and the room's light) and a flash, measured in bells", () => {
    const b = throwIt("church_bell", note(127))!;
    expect(b.swing).toBeCloseTo(3.4);
    expect(b.rings).toBe(2);
    expect([b.ringR0[0], b.ringR1[0], b.ringLife[0], b.ringAlpha[0], b.ringSquash[0], b.ringTone[0]]).toEqual([1, 7, 2.4, 0.35, 0.85, "gold"]);
    expect([b.ringR0[1], b.ringR1[1], b.ringLife[1], b.ringAlpha[1], b.ringSquash[1], b.ringTone[1]]).toEqual([1, 11, 3.6, 0.18, 0.85, "mood"]);
    expect([b.flash, b.flashLife, b.flashAlpha, b.flashTone]).toEqual([6, 0.8, 0.45, "gold"]);
    expect(b.embers).toBe(0);
    expect(throwIt("church_bell", note(64))!.swing).toBeCloseTo(1.2 + (2.2 * 64) / 127);
  });

  it("struck bells: a ring and a flash in the track's colour; coins scatter gold sparks", () => {
    const b = throwIt("tubular_bells", note(127))!;
    expect([b.rings, b.ringR0[0], b.ringR1[0], b.ringLife[0], b.ringAlpha[0], b.ringSquash[0], b.ringTone[0]]).toEqual([1, 4, 80, 1.8, 0.6, 0.9, "track"]);
    expect([b.flash, b.flashLife, b.flashAlpha, b.embers]).toEqual([50, 0.4, 0.5, 0]);
    expect(throwIt("music_box", note(90))!.embers).toBe(0);
    const c = throwIt("coins", note(90))!;
    expect([c.embers, c.emberPower, c.emberSpread, c.emberTone]).toEqual([6, 0.6, 20, "gold"]);
  });

  it("cymbals and effects: a flood of light, bigger above velocity 0.6, embers with it; a swell has no attack", () => {
    const big = throwIt("cymbals", note(100))!;
    expect([big.flash, big.flashRise, big.flashLife, big.flashAlpha]).toEqual([380, 10, 0.7, 0.55]);
    expect([big.rings, big.ringR0[0], big.ringR1[0], big.ringLife[0], big.ringAlpha[0], big.ringSquash[0]]).toEqual([1, 10, 260, 1.6, 0.45, 0.42]);
    expect([big.embers, big.emberPower, big.emberSpread, big.emberTone]).toEqual([Math.round(10 + (14 * 100) / 127), 1.4, 40, "ember"]);
    const small = throwIt("fx", note(60))!;
    expect([small.flash, small.flashLife, small.ringR1[0], small.ringLife[0], small.embers]).toEqual([180, 0.4, 120, 1.0, 0]);
    expect(throwIt("cymbals", note(120, "swell", "swell"))).toBe(null);
  });

  it("drums: a flash from velocity 0.55 or on a roll, embers from 0.7", () => {
    expect(throwIt("taiko", note(60, "hit", "flash"))).toBe(null);
    const mid = throwIt("taiko", note(80, "hit", "flash"))!;
    expect([mid.flash, mid.flashLife, mid.flashAlpha, mid.embers]).toEqual([60 + (140 * 80) / 127, 0.3, 0.45, 0]);
    const loud = throwIt("timpani", note(110))!;
    expect([loud.embers, loud.emberPower, loud.emberSpread, loud.emberTone]).toEqual([Math.round(3 + (8 * 110) / 127), 1.0, 24, "track"]);
    expect(throwIt("bass_drum", note(40, "roll", "shimmer"))!.flash).toBeCloseTo(60 + (140 * 40) / 127);
  });

  it("sections: embers on a marcato, a loud short note, or anything above velocity 0.82", () => {
    expect(throwIt("violins1", note(80, "legato", "glow"))).toBe(null);
    expect(throwIt("violins1", note(78, "staccato", "flash"))).toBe(null); // 0.61
    const acc = throwIt("violins1", note(80, "staccato", "flash"))!; // 0.63
    expect([acc.embers, acc.emberPower, acc.emberSpread, acc.emberTone]).toEqual([Math.round(2 + (7 * 80) / 127), 0.6 + (80 / 127) * 0.6, 18 + 4 * Math.sqrt(14), "track"]);
    expect([acc.rings, acc.flash]).toEqual([0, 0]);
    expect(throwIt("horns", note(40, "marcato", "flash"))!.embers).toBe(Math.round(2 + (7 * 40) / 127));
    expect(throwIt("organ", note(110, "legato", "glow"))!.embers).toBe(8);
    expect(throwIt("sub", note(60, "sub", "glow"))).toBe(null);
  });

  it("reuses the burst it is given", () => {
    const b = emptyBurst();
    onsetBurst(plan("cymbals"), note(120), 3, b);
    expect(b.embers).toBeGreaterThan(0);
    onsetBurst(plan("tubular_bells"), note(120), 1, b);
    expect([b.rings, b.embers, b.swing]).toEqual([1, 0, 0]);
  });
});
