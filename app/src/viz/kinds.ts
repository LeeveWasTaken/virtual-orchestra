// From a track's visual kind (piece.v2.json: tracks[].visual) and family to what the stage draws for it. Pure: no
// Pixi, no DOM; stage.ts draws what this decides, and kinds.test.ts checks it (among others: every track of a
// 26-track nave orchestra gets exactly what the stage drew for it when it still went by track ids).
import type { Note, Track } from "../data/types";

export type Visual = Track["visual"];

/** What a plan needs to know of a track (a Track has all of it). */
export type TrackLook = Pick<Track, "id" | "instrument" | "family" | "players" | "pitched" | "pitchRange" | "visual">;

/** An object drawn once at the seat. */
export type Figure = "kettles" | "drums" | "cymbals" | "piano" | "harp" | "mallets" | "risers" | "chimes" | "bell";

/** What happens when a note starts. */
export type OnsetStyle =
  | "toll" // a hanging bell swings and sends out wide rings
  | "struck" // a ring and a flash at the seat (chimes, music box, mallets)
  | "crash" // a flood of light and a wide ring (cymbals, gong, effects)
  | "drum" // a flash on a loud stroke or a roll
  | "accent"; // embers on an accent (every sustaining instrument)

export interface SeatPlan {
  lights: "rows" | "risers" | "none"; // the players' lights: in rows on the floor, a choir on risers, or none
  figure: Figure | null;
  count: number; // how many kettles, drums or bars the figure has
  onset: OnsetStyle;
  sparks: boolean; // a struck onset also scatters sparks (coins, a mark tree: unpitched glitter)
  hover: number; // the lights float this far above the seat (world units); bells hang where they are
  labelUnder: boolean; // the label sits right under the light, not on the floor (a glow has no floor)
}

/** The parts of the scenery that tracks light: one organ façade, one bell tower. */
export interface Structures {
  organ: { manuals: number[]; pedal: number | null; anchor: number } | null; // track indices; anchor: seat and colour
  tower: { bell: number; chimes: number | null } | null;
}

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

/** The organ façade and the bell tower a piece needs, and which tracks they belong to.
 * Organ: the track played with the feet (its id or instrument says "pedal"; failing that, of several the one that
 * reaches lowest) lights the pedal towers, every other one the flat of manual pipes.
 * Tower: the first tower bell hangs in the belfry; the first set of chimes hangs behind the windows below it. */
export function structures(tracks: readonly TrackLook[]): Structures {
  const organs = tracks.map((t, i) => (t.visual === "organ" ? i : -1)).filter((i) => i >= 0);
  let organ: Structures["organ"] = null;
  if (organs.length) {
    let pedal = organs.find((i) => /pedal/i.test(tracks[i].id) || /pedal/i.test(tracks[i].instrument)) ?? null;
    if (pedal === null && organs.length > 1) pedal = organs.reduce((a, b) => (tracks[b].pitchRange[0] < tracks[a].pitchRange[0] ? b : a));
    const manuals = organs.filter((i) => i !== pedal);
    organ = { manuals, pedal, anchor: manuals[0] ?? pedal! };
  }
  const bell = tracks.findIndex((t) => t.visual === "tower-bell");
  const chimes = tracks.findIndex((t) => t.visual === "chimes");
  return { organ, tower: bell >= 0 ? { bell, chimes: chimes >= 0 ? chimes : null } : null };
}

/** What the stage draws for track `index`. */
export function seatPlan(tracks: readonly TrackLook[], index: number, st: Structures = structures(tracks)): SeatPlan {
  const t = tracks[index];
  const plan: SeatPlan = {
    lights: "rows", figure: null, count: 0, onset: "accent", sparks: false,
    hover: t.family === "bells" ? 0 : 0.025, labelUnder: false,
  };
  switch (t.visual) {
    case "kettles":
      plan.figure = "kettles";
      plan.count = clamp(t.players, 2, 5);
      plan.onset = "drum";
      break;
    case "drums":
      plan.figure = "drums";
      plan.count = clamp(t.players, 1, 5);
      plan.onset = "drum";
      break;
    case "cymbals":
      plan.figure = "cymbals";
      plan.onset = "crash";
      break;
    case "fx":
      plan.onset = "crash";
      break;
    case "organ":
      plan.lights = "none"; // the pipes are its light
      break;
    case "piano":
      plan.figure = "piano";
      break;
    case "harp":
      plan.figure = "harp";
      break;
    case "choir":
      plan.lights = "risers";
      plan.figure = "risers";
      break;
    case "tower-bell":
      if (st.tower?.bell === index) {
        plan.lights = "none"; // the bell in the tower
        plan.onset = "toll";
      } else {
        plan.figure = "bell"; // a second bell stands at its seat
        plan.onset = "struck";
      }
      break;
    case "chimes":
      if (st.tower?.chimes !== index) plan.figure = "chimes"; // no tower to hang in: a frame at the seat
      plan.onset = "struck";
      break;
    case "sparkle":
      plan.onset = "struck";
      plan.sparks = !t.pitched;
      break;
    case "mallets":
      plan.figure = "mallets";
      plan.count = 9;
      plan.onset = "struck";
      break;
    case "glow":
      plan.lights = "none";
      plan.labelUnder = true;
      break;
    default:
      // a section: sustaining instruments throw embers on accents; struck ones follow their family
      if (t.family === "percussion") plan.onset = "drum";
      else if (t.family === "bells") plan.onset = "struck";
  }
  return plan;
}

// ------------------------------------------------------------------------------------------ onsets
/** Whose colour a particle takes. */
export type Tone = "track" | "gold" | "ember" | "mood";

/** The particles of one onset. Lengths are in units of the seat's scale on screen (of the bell's size for a toll);
 * alphas are for a track at full gain. A count or size of 0 means none. */
export interface Burst {
  swing: number; // impulse on a hanging bell
  rings: number; // 0..2
  ringR0: [number, number];
  ringR1: [number, number];
  ringLife: [number, number];
  ringAlpha: [number, number];
  ringSquash: [number, number];
  ringTone: [Tone, Tone];
  flash: number; // its size
  flashRise: number; // how far above the seat it sits
  flashLife: number;
  flashAlpha: number;
  flashTone: Tone;
  embers: number; // how many
  emberPower: number;
  emberSpread: number;
  emberTone: Tone;
}

export function emptyBurst(): Burst {
  return {
    swing: 0, rings: 0, ringR0: [0, 0], ringR1: [0, 0], ringLife: [0, 0], ringAlpha: [0, 0], ringSquash: [0.42, 0.42], ringTone: ["track", "track"],
    flash: 0, flashRise: 0, flashLife: 0, flashAlpha: 0, flashTone: "track", embers: 0, emberPower: 0, emberSpread: 0, emberTone: "track",
  };
}

function ring(b: Burst, r0: number, r1: number, life: number, alpha: number, squash: number, tone: Tone): void {
  const k = b.rings++;
  b.ringR0[k] = r0;
  b.ringR1[k] = r1;
  b.ringLife[k] = life;
  b.ringAlpha[k] = alpha;
  b.ringSquash[k] = squash;
  b.ringTone[k] = tone;
}

/** What a note's start throws, written into `out` (the stage keeps one and reuses it). Returns false if nothing. */
export function onsetBurst(plan: SeatPlan, note: Pick<Note, "velocity" | "art" | "kind">, players: number, out: Burst): boolean {
  const v = note.velocity / 127;
  out.swing = 0;
  out.rings = 0;
  out.flash = 0;
  out.embers = 0;
  switch (plan.onset) {
    case "toll":
      out.swing = 1.2 + 2.2 * v;
      ring(out, 1, 3 + 4 * v, 2.4, 0.35, 0.85, "gold");
      ring(out, 1, 5 + 6 * v, 3.6, 0.18, 0.85, "mood");
      out.flash = 6;
      out.flashRise = 0;
      out.flashLife = 0.8;
      out.flashAlpha = 0.45;
      out.flashTone = "gold";
      return true;
    case "struck":
      ring(out, 4, 30 + 50 * v, 1.8, 0.6, 0.9, "track");
      out.flash = 50;
      out.flashRise = 0;
      out.flashLife = 0.4;
      out.flashAlpha = 0.5;
      out.flashTone = "track";
      if (plan.sparks) {
        out.embers = 6;
        out.emberPower = 0.6;
        out.emberSpread = 20;
        out.emberTone = "gold";
      }
      return true;
    case "crash": {
      if (note.kind === "swell") return false; // a swell builds light, it has no attack
      const big = v > 0.6;
      out.flash = big ? 380 : 180;
      out.flashRise = 10;
      out.flashLife = big ? 0.7 : 0.4;
      out.flashAlpha = 0.55;
      out.flashTone = "track";
      ring(out, 10, big ? 260 : 120, big ? 1.6 : 1.0, 0.45, 0.42, "track");
      if (big) {
        out.embers = Math.round(10 + 14 * v);
        out.emberPower = 1.4;
        out.emberSpread = 40;
        out.emberTone = "ember";
      }
      return true;
    }
    case "drum":
      if (!(v > 0.55 || note.art === "roll")) return false;
      out.flash = 60 + 140 * v;
      out.flashRise = 0;
      out.flashLife = 0.3;
      out.flashAlpha = 0.45;
      out.flashTone = "track";
      if (v > 0.7) {
        out.embers = Math.round(3 + 8 * v);
        out.emberPower = 1.0;
        out.emberSpread = 24;
        out.emberTone = "track";
      }
      return true;
    default:
      // accents throw embers
      if (!(note.art === "marcato" || (note.kind === "flash" && v > 0.62) || v > 0.82)) return false;
      out.embers = Math.round(2 + 7 * v);
      out.emberPower = 0.6 + v * 0.6;
      out.emberSpread = 18 + 4 * Math.sqrt(players);
      out.emberTone = "track";
      return true;
  }
}
