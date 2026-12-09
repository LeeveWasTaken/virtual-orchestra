// The library's logic: reading the index, the filters, what a card says, the address, the order of movements, and
// the hand-over from one movement to the next (simulated frame by frame on a fake audio clock).
import { describe, expect, it } from "vitest";
import {
  type HandoverAction, type HandoverState, HANDOVER, countByFilter, factsLabel, filterPieces, formatAddress, handover, lengthLabel, nextUnit,
  parseAddress, parseLibrary, resolveAddress, stepUnit, totalLength, unitsLabel,
} from "./library";

// what music/export writes to app/public/data/pieces.json (2026-12-06): a classic in movements and an original that
// loops (with its format-1 path), plus a piece of the user's own
const INDEX = [
  {
    id: "beethoven-5", title: "Symphony No. 5 in C minor", subtitle: "Op. 67", pathV2: "beethoven-5/piece.v2.json", composer: "Ludwig van Beethoven",
    kind: "classic", loop: false, units: [{ id: "mvt1", title: "I. Allegro con brio", length: 387.257 }, { id: "mvt2", title: "II. Andante con moto", length: 492.482 }],
  },
  {
    id: "the-loop", title: "The Loop", subtitle: "a game theme", path: "the-loop/piece.json", pathV2: "the-loop/piece.v2.json",
    composer: "Claude (virtual orchestra)", kind: "original", loop: true, units: [{ id: "the-loop", title: "The Loop", length: 110.0 }],
  },
  { id: "my-suite", title: "A Suite", kind: "user", loop: false, pathV2: "my-suite/piece.v2.json", units: [{ id: "a", title: "Prelude", length: 61 }, { id: "b", title: "Air", length: 3700 }] },
];
const lib = parseLibrary(INDEX);

describe("the library index", () => {
  it("reads what the exporter writes", () => {
    expect(lib.map((p) => p.id)).toEqual(["beethoven-5", "the-loop", "my-suite"]);
    expect(lib[0]).toMatchObject({ title: "Symphony No. 5 in C minor", subtitle: "Op. 67", composer: "Ludwig van Beethoven", kind: "classic", loop: false, pathV2: "beethoven-5/piece.v2.json" });
    expect(lib[0].units).toEqual([{ id: "mvt1", title: "I. Allegro con brio", length: 387.257 }, { id: "mvt2", title: "II. Andante con moto", length: 492.482 }]);
    expect(lib[2]).toMatchObject({ subtitle: "", composer: "" });
  });

  it("is tolerant: drops what has no id, fills in what is missing", () => {
    expect(parseLibrary(null)).toEqual([]);
    expect(parseLibrary({ pieces: [] })).toEqual([]);
    const odd = parseLibrary([{ title: "no id" }, null, { id: "old", units: [{ id: "u" }, { title: "no id either" }], kind: "remix", loop: "yes" }, { id: "bare" }]);
    expect(odd.map((p) => p.id)).toEqual(["old", "bare"]);
    expect(odd[0]).toEqual({ id: "old", title: "old", subtitle: "", composer: "", kind: "original", loop: false, units: [{ id: "u", title: "Part 1", length: 0 }], pathV2: null });
    expect(odd[1].units).toEqual([]);
  });

  it("filters by kind and sorts by title, ignoring a leading article", () => {
    expect(filterPieces(lib, "all").map((p) => p.id)).toEqual(["the-loop", "my-suite", "beethoven-5"]); // Loop, Suite, Symphony
    expect(filterPieces(lib, "original").map((p) => p.id)).toEqual(["the-loop"]);
    expect(filterPieces(lib, "classic").map((p) => p.id)).toEqual(["beethoven-5"]);
    expect(filterPieces(lib, "user").map((p) => p.id)).toEqual(["my-suite"]);
    expect(filterPieces(lib.slice(0, 2), "user")).toEqual([]);
    expect(countByFilter(lib)).toEqual({ all: 3, original: 1, classic: 1, user: 1 });
    expect(countByFilter([])).toEqual({ all: 0, original: 0, classic: 0, user: 0 });
    // the list itself is left as it was
    expect(lib.map((p) => p.id)).toEqual(["beethoven-5", "the-loop", "my-suite"]);
  });

  it("says how long a piece is and what it consists of", () => {
    expect(totalLength(lib[0])).toBeCloseTo(879.739, 3);
    expect(lengthLabel(110)).toBe("1:50");
    expect(lengthLabel(387.257)).toBe("6:27");
    expect(lengthLabel(879.739)).toBe("14:40");
    expect(lengthLabel(3761)).toBe("1:02:41");
    expect(lengthLabel(59.6)).toBe("1:00");
    expect(lengthLabel(-3)).toBe("0:00");
    expect(unitsLabel(lib[0])).toBe("2 movements"); // numbered like movements
    expect(unitsLabel(lib[1])).toBe(""); // one unit
    expect(unitsLabel(lib[2])).toBe("2 parts");
    expect(factsLabel(lib[0])).toBe("2 movements · 14:40");
    expect(factsLabel(lib[1])).toBe("loop · 1:50");
    expect(factsLabel(lib[2])).toBe("2 parts · 1:02:41");
  });
});

describe("the address", () => {
  it("names a piece and a unit", () => {
    expect(parseAddress("?piece=beethoven-5&unit=1")).toEqual({ piece: "beethoven-5", unit: 1 });
    expect(parseAddress("?piece=the-loop")).toEqual({ piece: "the-loop", unit: 0 });
    expect(parseAddress("")).toEqual({ piece: null, unit: 0 });
    expect(parseAddress("?unit=1")).toEqual({ piece: null, unit: 1 });
    expect(parseAddress("?piece=x&unit=-2")).toEqual({ piece: "x", unit: 0 });
    expect(parseAddress("?piece=x&unit=1.5")).toEqual({ piece: "x", unit: 0 });
    expect(parseAddress("?piece=x&unit=two")).toEqual({ piece: "x", unit: 0 });
    expect(parseAddress("?piece=")).toEqual({ piece: null, unit: 0 });
  });

  it("is written the way it is read, keeping what else the address holds", () => {
    expect(formatAddress({ piece: "beethoven-5", unit: 1 })).toBe("?piece=beethoven-5&unit=1");
    expect(formatAddress({ piece: "the-loop", unit: 0 })).toBe("?piece=the-loop");
    expect(formatAddress({ piece: null, unit: 0 })).toBe("");
    expect(formatAddress({ piece: null, unit: 3 })).toBe("");
    expect(formatAddress({ piece: "beethoven-5", unit: 1 }, "?piece=the-loop&debug&scene=hall")).toBe("?piece=beethoven-5&unit=1&debug&scene=hall");
    expect(formatAddress({ piece: null, unit: 0 }, "?piece=the-loop&unit=2&debug")).toBe("?debug");
    for (const a of [{ piece: "a-b", unit: 0 }, { piece: "x", unit: 7 }, { piece: null, unit: 0 }]) expect(parseAddress(formatAddress(a))).toEqual(a);
  });

  it("resolves to a piece of the library, the library itself, or a piece that is missing", () => {
    expect(resolveAddress(lib, { piece: "beethoven-5", unit: 1 })).toEqual({ open: { entry: lib[0], unit: 1 }, missing: null });
    expect(resolveAddress(lib, { piece: "beethoven-5", unit: 9 }).open).toEqual({ entry: lib[0], unit: 1 }); // past the last: the last
    expect(resolveAddress(lib, { piece: null, unit: 0 })).toEqual({ open: null, missing: null });
    expect(resolveAddress(lib, { piece: "mahler-2", unit: 0 })).toEqual({ open: null, missing: "mahler-2" });
    expect(resolveAddress([], { piece: "the-loop", unit: 0 })).toEqual({ open: null, missing: "the-loop" });
  });
});

describe("movements", () => {
  it("follow each other to the last one; a loop goes round by itself", () => {
    expect(nextUnit(2, 0, false)).toBe(1);
    expect(nextUnit(2, 1, false)).toBe(null);
    expect(nextUnit(4, 2, false)).toBe(3);
    expect(nextUnit(1, 0, false)).toBe(null);
    expect(nextUnit(3, 0, true)).toBe(null);
    expect(stepUnit(2, 0, 1)).toBe(1);
    expect(stepUnit(2, 0, -1)).toBe(null);
    expect(stepUnit(2, 1, 1)).toBe(null);
    expect(stepUnit(2, 1, -1)).toBe(0);
  });
});

// ------------------------------------------------------------------------------------------ the hand-over
const SR = 48000;
const base: HandoverState = { next: "absent", attacca: false, playing: true, ended: false, remaining: 300, endFrame: null, armed: null, sampleRate: SR };

/** Play a unit of `length` seconds to its end on a fake audio clock, 60 frames a second, doing what the planner
 * says as the app would; `events` may interfere at given times. Returns what happened. */
function run(length: number, opts: { attacca?: boolean; hasNext?: boolean; loadSeconds?: number; decodedFrom?: number; events?: Record<number, "pause" | "play"> } = {}) {
  const loadFrames = Math.round((opts.loadSeconds ?? 1) * 60);
  const end = Math.round(length * SR); // the unit started at context frame 0
  const log: { at: number; action: HandoverAction }[] = [];
  let next: HandoverState["next"] = opts.hasNext === false ? "none" : "absent";
  let armed: number | null = null;
  let loadedAt = -1;
  let playing = true;
  let pos = 0; // unit frames played
  let offset = 0; // context frame = pos + offset while playing
  let switched: { at: number; start: boolean } | null = null;
  for (let i = 0; i < (length + 30) * 60 && !switched; i++) {
    const ctx = Math.round((i * SR) / 60);
    const ev = opts.events?.[i];
    if (ev === "pause") playing = false;
    if (ev === "play") {
      playing = true;
      offset = ctx - pos;
    }
    if (playing) pos = Math.min(end, ctx - offset);
    const ended = pos >= end;
    if (loadedAt >= 0 && i >= loadedAt) next = "ready";
    const remaining = (end - pos) / SR;
    const decoded = remaining <= (opts.decodedFrom ?? 12); // every block to the end is in the ring in the last seconds
    const action = handover({
      next, attacca: !!opts.attacca, playing: playing && !ended, ended, remaining, endFrame: playing && !ended && decoded ? end + offset : null, armed, sampleRate: SR,
    });
    if (action.do !== "wait") log.push({ at: i, action });
    if (action.do === "preload") {
      next = "loading";
      loadedAt = i + loadFrames;
    } else if (action.do === "arm") armed = action.frame;
    else if (action.do === "disarm") armed = null;
    else if (action.do === "switch") switched = { at: i, start: action.start };
  }
  return { log, armed, switched, end, endCtx: end + offset };
}

describe("the hand-over between movements", () => {
  it("does nothing while the end is far, in a last movement, or when nothing follows", () => {
    expect(handover(base)).toEqual({ do: "wait" });
    expect(handover({ ...base, next: "none", remaining: 0, ended: true })).toEqual({ do: "wait" });
    expect(handover({ ...base, remaining: HANDOVER.preload + 0.1 })).toEqual({ do: "wait" });
    expect(run(60, { hasNext: false }).log).toEqual([]);
  });

  it("loads the next movement ahead, schedules it after a pause, and changes the views when the last frame has played", () => {
    const r = run(60);
    expect(r.log.map((l) => l.action.do)).toEqual(["preload", "arm", "switch"]);
    const [pre, arm, sw] = r.log;
    expect(60 - pre.at / 60).toBeCloseTo(HANDOVER.preload, 1); // 20 s before the end
    expect(60 - arm.at / 60).toBeCloseTo(HANDOVER.arm, 1); // 1.5 s before the end
    expect(arm.action).toEqual({ do: "arm", frame: r.end + Math.round(HANDOVER.gap * SR), fade: true });
    expect(sw.action).toEqual({ do: "switch", start: false }); // it is scheduled: nothing to start by hand
    expect(sw.at).toBe(60 * 60); // the frame in which the last sample has been heard
  });

  it("joins an attacca movement at exactly the frame after the last one, without a fade", () => {
    const r = run(47.3, { attacca: true });
    const arm = r.log.find((l) => l.action.do === "arm")!;
    expect(arm.action).toEqual({ do: "arm", frame: r.end, fade: false });
    expect(r.armed).toBe(Math.round(47.3 * SR));
    expect(r.switched).toMatchObject({ start: false });
  });

  it("schedules once, not every frame", () => {
    expect(run(60, { attacca: true }).log.filter((l) => l.action.do === "arm").length).toBe(1);
    expect(handover({ ...base, next: "ready", remaining: 1, endFrame: 1000, armed: 1000, attacca: true })).toEqual({ do: "wait" });
  });

  it("takes the schedule back at a pause and sets it again, later, when the music goes on", () => {
    // paused 1 s before the end for 3 s
    const r = run(60, { attacca: true, events: { [59 * 60]: "pause", [62 * 60]: "play" } });
    expect(r.log.map((l) => l.action.do)).toEqual(["preload", "arm", "disarm", "arm", "switch"]);
    const arms = r.log.filter((l) => l.action.do === "arm").map((l) => (l.action as { frame: number }).frame);
    expect(arms[0]).toBe(60 * SR);
    expect(arms[1]).toBe(r.endCtx); // the end moved by the pause
    expect(r.endCtx / SR).toBeCloseTo(63, 1);
    expect(r.switched).toMatchObject({ start: false });
  });

  it("takes it back after a seek away from the end", () => {
    expect(handover({ ...base, next: "ready", remaining: 200, endFrame: null, armed: 5000 })).toEqual({ do: "disarm" });
    expect(handover({ ...base, next: "ready", remaining: 1, endFrame: null, armed: 5000 })).toEqual({ do: "disarm" }); // a seek that has to be decoded
    expect(handover({ ...base, next: "ready", remaining: 1, endFrame: 7000, armed: 5000, attacca: true })).toEqual({ do: "arm", frame: 7000, fade: false });
  });

  it("does not schedule before every block to the end is decoded", () => {
    const r = run(60, { attacca: true, decodedFrom: 0.5 });
    const arm = r.log.find((l) => l.action.do === "arm")!;
    expect(60 - arm.at / 60).toBeCloseTo(0.5, 1);
  });

  it("falls back to a late start when the unit ended before its successor was ready", () => {
    // a short unit: its successor takes 4 s to load, the unit is over after 2
    const late = run(2, { loadSeconds: 4 });
    expect(late.log.map((l) => l.action.do)).toEqual(["preload", "switch"]);
    expect(late.switched).toEqual({ at: 4 * 60, start: true });
    // ended and nothing was ever asked for (the tab was in the background): load now, then start
    expect(handover({ ...base, playing: false, ended: true, remaining: 0 })).toEqual({ do: "preload" });
    expect(handover({ ...base, playing: false, ended: true, remaining: 0, next: "loading" })).toEqual({ do: "wait" });
    expect(handover({ ...base, playing: false, ended: true, remaining: 0, next: "ready" })).toEqual({ do: "switch", start: true });
  });

  it("leaves a paused unit alone", () => {
    expect(handover({ ...base, playing: false, remaining: 5 })).toEqual({ do: "wait" });
    expect(handover({ ...base, playing: false, remaining: 5, next: "ready" })).toEqual({ do: "wait" });
  });
});
