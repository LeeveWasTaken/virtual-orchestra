// The library: the index of pieces (data/pieces.json), its filters, the address of a piece (?piece=<id>&unit=<n>),
// the order of a piece's units (movements) and the hand-over from one unit to the next. Pure: no DOM, no fetch, no
// audio; everything here is unit-tested (library.test.ts).

export type PieceKind = "original" | "classic" | "user";

export interface LibraryUnit {
  id: string;
  title: string;
  length: number; // seconds
}

/** One piece as the index lists it. */
export interface LibraryEntry {
  id: string;
  title: string;
  subtitle: string;
  composer: string;
  kind: PieceKind;
  loop: boolean;
  units: LibraryUnit[];
  pathV2: string | null; // its piece.v2.json, relative to the data root; null: not exported for this app
}

const KINDS: readonly PieceKind[] = ["original", "classic", "user"];

/** The index as the exporter writes it, read tolerantly: an entry without an id is dropped, anything else that is
 * missing gets a plain default (an older exporter wrote fewer fields). */
export function parseLibrary(json: unknown): LibraryEntry[] {
  if (!Array.isArray(json)) return [];
  const out: LibraryEntry[] = [];
  for (const raw of json as Record<string, unknown>[]) {
    if (!raw || typeof raw.id !== "string" || !raw.id) continue;
    const units = Array.isArray(raw.units) ? (raw.units as Record<string, unknown>[]) : [];
    out.push({
      id: raw.id,
      title: typeof raw.title === "string" && raw.title ? raw.title : raw.id,
      subtitle: typeof raw.subtitle === "string" ? raw.subtitle : "",
      composer: typeof raw.composer === "string" ? raw.composer : "",
      kind: KINDS.includes(raw.kind as PieceKind) ? (raw.kind as PieceKind) : "original",
      loop: raw.loop === true,
      units: units.filter((u) => u && typeof u.id === "string").map((u, i) => ({
        id: u.id as string,
        title: typeof u.title === "string" && u.title ? u.title : `Part ${i + 1}`,
        length: Number.isFinite(u.length) ? Math.max(0, u.length as number) : 0,
      })),
      pathV2: typeof raw.pathV2 === "string" && raw.pathV2 ? raw.pathV2 : null,
    });
  }
  return out;
}

// ------------------------------------------------------------------------------------------ filters
export type LibraryFilter = "all" | PieceKind;

export const FILTERS: readonly { id: LibraryFilter; label: string; empty: string }[] = [
  { id: "all", label: "All", empty: "The library is empty. Build a piece and export it for the app." },
  { id: "original", label: "Originals", empty: "No originals yet." },
  { id: "classic", label: "Classics", empty: "No classics yet." },
  { id: "user", label: "Mine", empty: "Nothing of your own yet. Pieces you import or write will appear here." },
];

/** What a card calls its kind. */
export const KIND_LABEL: Record<PieceKind, string> = { original: "Original", classic: "Classic", user: "Mine" };

/** A title's sort key: lower case, without a leading article ("The Far Shore" files under F). */
function sortKey(title: string): string {
  return title.toLowerCase().replace(/^(the|a|an)\s+/, "");
}

/** The pieces a filter shows, by title. */
export function filterPieces(list: readonly LibraryEntry[], filter: LibraryFilter): LibraryEntry[] {
  return list.filter((p) => filter === "all" || p.kind === filter)
    .sort((a, b) => sortKey(a.title).localeCompare(sortKey(b.title)) || a.id.localeCompare(b.id));
}

/** How many pieces each filter holds. */
export function countByFilter(list: readonly LibraryEntry[]): Record<LibraryFilter, number> {
  const n: Record<LibraryFilter, number> = { all: list.length, original: 0, classic: 0, user: 0 };
  for (const p of list) n[p.kind]++;
  return n;
}

// ------------------------------------------------------------------------------------------ what a card says
/** All units together, in seconds. */
export function totalLength(p: LibraryEntry): number {
  return p.units.reduce((s, u) => s + u.length, 0);
}

/** "1:50", "14:40", "1:02:07" (rounded to the second). */
export function lengthLabel(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rest = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${rest}` : `${m}:${rest}`;
}

const NUMBERED = /^(?:[IVXLC]+|\d+)\.\s/;

/** "2 movements" when every unit is numbered like one ("I. Allegro con brio"), "3 parts" otherwise; nothing for
 * a piece of one unit. */
export function unitsLabel(p: LibraryEntry): string {
  const n = p.units.length;
  if (n < 2) return "";
  return `${n} ${p.units.every((u) => NUMBERED.test(u.title)) ? "movements" : "parts"}`;
}

/** The line of facts on a card: "loop · 1:50", "2 movements · 14:40". */
export function factsLabel(p: LibraryEntry): string {
  return [p.loop ? "loop" : "", unitsLabel(p), lengthLabel(totalLength(p))].filter(Boolean).join(" · ");
}

// ------------------------------------------------------------------------------------------ the address
/** What the address asks for. `piece` null is the library itself. */
export interface Address {
  piece: string | null;
  unit: number;
}

/** "?piece=beethoven-5&unit=1" -> {piece: "beethoven-5", unit: 1}. A unit that is not a whole number from 0 is 0. */
export function parseAddress(search: string): Address {
  const q = new URLSearchParams(search);
  const piece = q.get("piece");
  const unit = Number(q.get("unit") ?? 0);
  return { piece: piece ? piece : null, unit: Number.isInteger(unit) && unit >= 0 ? unit : 0 };
}

/** The query string for an address. Other parameters of `current` (debug, scene) are kept; the first unit needs no
 * `unit`, the library no `piece`. */
export function formatAddress(a: Address, current = ""): string {
  const q = new URLSearchParams(current);
  q.delete("piece");
  q.delete("unit");
  const out = new URLSearchParams();
  if (a.piece) {
    out.set("piece", a.piece);
    if (a.unit > 0) out.set("unit", String(a.unit));
  }
  for (const [k, v] of q) out.append(k, v);
  const s = out.toString().replace(/=(?=&|$)/g, ""); // "?debug" stays "?debug", not "?debug="
  return s ? `?${s}` : "";
}

export interface Resolved {
  entry: LibraryEntry;
  unit: number;
}

/** The piece and unit an address means: null for the library, or for a piece the library does not have (`missing`
 * then names it). A unit past the last one is the last one. */
export function resolveAddress(list: readonly LibraryEntry[], a: Address): { open: Resolved | null; missing: string | null } {
  if (!a.piece) return { open: null, missing: null };
  const entry = list.find((p) => p.id === a.piece);
  if (!entry) return { open: null, missing: a.piece };
  return { open: { entry, unit: Math.min(Math.max(0, entry.units.length - 1), a.unit) }, missing: null };
}

// ------------------------------------------------------------------------------------------ units (movements)
/** The unit that follows `index` by itself when it has played to its end: none after the last one, and none in a
 * piece that loops (a loop goes round until the listener moves on). */
export function nextUnit(count: number, index: number, loop: boolean): number | null {
  return !loop && index + 1 < count ? index + 1 : null;
}

/** The unit one step before or after `index`, or null at either end. */
export function stepUnit(count: number, index: number, dir: 1 | -1): number | null {
  const i = index + dir;
  return i >= 0 && i < count ? i : null;
}

// ------------------------------------------------------------------------------------------ the hand-over
/** Timing of the hand-over, in seconds. */
export const HANDOVER = {
  preload: 20, // the next unit is loaded (its first blocks decoded) when this much of the current one is left
  arm: 1.5, // and scheduled on the audio clock when this much is left
  gap: 2.5, // the silence between two units that do not follow attacca
};

/** What the app knows in one frame about the end of the unit that plays. */
export interface HandoverState {
  next: "none" | "absent" | "loading" | "ready"; // the unit after this one: there is none, not asked for yet, ...
  attacca: boolean; // it follows without a break
  playing: boolean; // the position advances (not paused, not waiting for data)
  ended: boolean; // the last frame of the unit is the one audible now
  remaining: number; // seconds of the unit left
  endFrame: number | null; // the audio-context frame after the unit's last one, if it plays on undisturbed and every
  // block to its end is decoded; null while that cannot be said
  armed: number | null; // the context frame the next unit is scheduled to start at
  sampleRate: number;
}

export type HandoverAction =
  | { do: "wait" }
  | { do: "preload" } // start loading the next unit
  | { do: "arm"; frame: number; fade: boolean } // schedule its first frame at this context frame
  | { do: "disarm" } // take the schedule back (a pause or a seek came in between)
  | { do: "switch"; start: boolean }; // the views change to the next unit; `start`: it was not scheduled, play it now

/** What to do this frame. The next unit is loaded while the current one still plays and is scheduled on the audio
 * clock a moment before the end: at exactly the frame after the last one when it follows attacca (no gap, no
 * overlap, to the sample), or after a short silence otherwise. The views change when the last frame has been heard.
 * Everything else is a fallback: a unit that ended before its successor was loaded or scheduled (a seek into the
 * last second, a tab that was in the background) switches as soon as that one is ready, and starts it then. */
export function handover(s: HandoverState, timing = HANDOVER): HandoverAction {
  if (s.next === "none") return { do: "wait" };
  if (s.ended) {
    if (s.next === "ready") return { do: "switch", start: s.armed === null };
    return s.next === "absent" ? { do: "preload" } : { do: "wait" };
  }
  if (!s.playing) return s.armed !== null ? { do: "disarm" } : { do: "wait" };
  if (s.next === "absent") return s.remaining <= timing.preload ? { do: "preload" } : { do: "wait" };
  if (s.next === "ready" && s.endFrame !== null && s.remaining <= timing.arm) {
    const frame = s.endFrame + (s.attacca ? 0 : Math.round(timing.gap * s.sampleRate));
    return s.armed === frame ? { do: "wait" } : { do: "arm", frame, fade: !s.attacca };
  }
  return s.armed !== null ? { do: "disarm" } : { do: "wait" };
}
