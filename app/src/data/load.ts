// Load the library index (pieces.json) and a piece in format 2 (piece.v2.json), and build from one of its units
// what the views and the audio engine use. The document is fetched, parsed and packed in a worker (load.worker.ts, packed.ts); here everything a frame
// needs later is indexed once (bar and beat tables, notes per track sorted by start, spans of sections, chords and
// motifs), so no frame has to walk the piece.
import { type LibraryEntry, parseAddress, parseLibrary } from "../core/library";
import { makeSpans, makeTimeMap, makeTrackNotes, ringTime, visualKind } from "../core/timeline";
import { type PackedPiece, pack } from "./packed";
import type { PieceV2 } from "./piece-v2";
import type { Note, Piece } from "./types";

export type { Piece } from "./types";

/** The views' objects from a packed unit. */
export function build(p: PackedPiece): Piece {
  const tracks = p.tracks;
  const ring = tracks.map((t) => ringTime(t.family, t.instrument, t.visual));
  const c = p.notes;
  const n = c.start.length;
  const notes: Note[] = new Array(n);
  const perTrack: Note[][] = tracks.map(() => []);
  for (let i = 0; i < n; i++) {
    const t = tracks[c.track[i]];
    const art = p.articulations[c.articulation[i]] ?? "sustain";
    const nt: Note = {
      i, id: c.id[i], track: c.track[i], pitch: c.pitch[i], start: c.start[i], duration: c.duration[i], end: c.start[i] + c.duration[i],
      velocity: c.velocity[i], art, kind: visualKind(art, t.family, t.instrument, t.visual),
      expr: c.expr[i] >= 0 ? p.exprCurves[c.expr[i]] : null, motif: c.motif[i], cell: c.cell[i],
    };
    notes[i] = nt;
    perTrack[nt.track].push(nt);
  }
  const stemIds = p.stems.map((s) => s.id);
  return {
    unitIndex: p.unitIndex, units: p.units, unitList: p.unitList, unitTitle: p.unitTitle, baseUrl: p.baseUrl, id: p.id, title: p.title,
    subtitle: p.subtitle, composer: p.composer, kind: p.kind, scene: p.scene, key: p.key,
    loop: p.loop, sampleRate: p.sampleRate, frames: p.frames, length: p.length,
    tracks, stems: p.stems, families: p.families,
    time: makeTimeMap(p.timeline), sections: p.sections, keys: p.keys, harmony: p.harmony, motifs: p.motifs, headCell: p.headCell,
    spans: { sections: makeSpans(p.sections), keys: makeSpans(p.keys), harmony: makeSpans(p.harmony), motifs: makeSpans(p.motifs) },
    notes, noteStart: c.start,
    byTrack: perTrack.map((list, i) => makeTrackNotes(list, ring[i])),
    envelopes: p.envelopes, envelopeHz: p.envelopeHz, envelopeFloorDb: p.envelopeFloorDb, overview: p.overview,
    ring, stemIndex: tracks.map((t) => stemIds.indexOf(t.stem)), trackIndex: new Map(tracks.map((t, i) => [t.id, i])), stream: p.stream,
  };
}

/** A parsed document straight to the views' objects (tests; the app goes through the worker). */
export function unpack(source: PieceV2, baseUrl: string, unitIndex = 0): Piece {
  return build(pack(source, baseUrl, unitIndex));
}

function loadPacked(url: string, unit: number): Promise<PackedPiece> {
  return new Promise((resolve, reject) => {
    const worker = new Worker(new URL("./load.worker.ts", import.meta.url), { type: "module" });
    const done = (fn: () => void) => {
      worker.terminate(); // and with it the parsed document
      fn();
    };
    worker.onmessage = (e) => {
      const m = e.data as { piece?: PackedPiece; error?: string };
      done(() => (m.piece ? resolve(m.piece) : reject(new Error(m.error ?? "the piece could not be loaded"))));
    };
    worker.onerror = (e) => done(() => reject(new Error(e.message)));
    worker.postMessage({ url, unit });
  });
}

/** The folder the data is served from, as a URL. Everything that is loaded goes through here. */
function dataBase(root: string): URL {
  return new URL(root, window.location.href);
}

/** The library index (data/pieces.json): every piece that was exported for the app. */
export async function loadLibrary(root = "data/"): Promise<LibraryEntry[]> {
  const res = await fetch(new URL("pieces.json", dataBase(root)));
  if (!res.ok) throw new Error(`data/pieces.json: HTTP ${res.status}`);
  return parseLibrary(await res.json());
}

/** One unit of a piece of the library, ready for the views and the audio engine. */
export async function loadUnit(entry: LibraryEntry, unit = 0, root = "data/"): Promise<Piece> {
  if (!entry.pathV2) throw new Error(`${entry.id} has no format-2 data (export it again: python music/vo.py export ${entry.id} --app)`);
  return build(await loadPacked(new URL(entry.pathV2, dataBase(root)).href, unit));
}

/** The piece the address asks for (?piece=<id>&unit=<n>), or the library's first piece when it names none. (The app
 * itself shows the library then: main.ts uses loadLibrary and loadUnit.) */
export async function loadPiece(root = "data/"): Promise<Piece> {
  const list = await loadLibrary(root);
  if (!list.length) throw new Error("no pieces in data/pieces.json");
  const want = parseAddress(window.location.search);
  const entry = list.find((p) => p.id === want.piece) ?? list[0];
  if (want.piece && entry.id !== want.piece) console.warn(`piece "${want.piece}" is not in the library; playing ${entry.id}`);
  return loadUnit(entry, want.unit, root);
}
