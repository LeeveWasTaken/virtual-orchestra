// From the document (piece.v2.json, parsed) to what the app keeps of one unit, in a form that can cross from a
// worker to the page: plain objects for the few hundred labelled things, typed arrays for the notes and envelopes.
// A symphony's document is megabytes of JSON; parsed, it is tens of megabytes of arrays and strings that nothing
// needs afterwards. load.worker.ts runs this in a worker that is thrown away, heap and all, as soon as it has
// answered; the page never holds the document (load.ts builds the views' objects from the packed form).
import { headCellNames, liftKeys } from "../core/timeline";
import type { PieceV2 } from "./piece-v2";
import type { Chord, Family, KeyChange, Motif, Section, Stem, StreamInfo, Track, UnitInfo } from "./types";

/** The notes as columns, sorted by start. */
export interface PackedNotes {
  id: Int32Array;
  track: Int32Array;
  pitch: Float64Array;
  start: Float64Array;
  duration: Float64Array;
  velocity: Float64Array;
  articulation: Int32Array;
  expr: Int32Array;
  motif: Int32Array;
  cell: Int32Array;
}

export interface PackedPiece {
  unitIndex: number;
  units: number;
  unitList: UnitInfo[];
  unitTitle: string;
  baseUrl: string;
  id: string;
  title: string;
  subtitle: string;
  composer: string;
  kind: "original" | "classic" | "user";
  scene: "nave" | "hall" | "studio";
  key: string;
  loop: boolean;
  sampleRate: number;
  frames: number;
  length: number;
  tracks: Track[];
  stems: Stem[];
  families: Family[];
  articulations: string[];
  exprCurves: [number, number][][];
  timeline: { bars: { n: number[]; t: number[]; qpm: number[]; sig: string[] }; beats: { t: number[]; bar: number[] }; end: number };
  sections: Section[];
  keys: KeyChange[];
  harmony: Chord[];
  motifs: Motif[]; // sorted by start; their notes are indices into the sorted columns
  headCell: string;
  notes: PackedNotes;
  envelopes: Uint8Array[]; // per track: 0 = envelopeFloorDb, 255 = 0 dBFS
  envelopeHz: number;
  envelopeFloorDb: number;
  overview: { hz: number; db: number[] };
  stream: StreamInfo;
}

function bytes(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

export function pack(source: PieceV2, baseUrl: string, unitIndex = 0): PackedPiece {
  if (source.format !== 2) throw new Error(`unsupported data format ${source.format}`);
  const ui = Math.min(source.units.length - 1, Math.max(0, unitIndex));
  const unit = source.units[ui];
  const tracks = source.tracks;
  const trackIndex = new Map(tracks.map((t, i) => [t.id, i]));
  // ---- notes: sorted by start (the exporter writes them so; an order is kept among equal starts)
  const c = unit.notes;
  const n = c.start.length;
  const order = new Int32Array(n);
  let sorted = true;
  for (let i = 0; i < n; i++) {
    order[i] = i;
    if (i > 0 && c.start[i] < c.start[i - 1]) sorted = false;
    if (!tracks[c.track[i]]) throw new Error(`note ${i} refers to track ${c.track[i]}, which the piece does not have`);
  }
  if (!sorted) order.sort((a, b) => c.start[a] - c.start[b] || a - b);
  const notes: PackedNotes = {
    id: Int32Array.from(order, (i) => c.id[i]), track: Int32Array.from(order, (i) => c.track[i]), pitch: Float64Array.from(order, (i) => c.pitch[i]),
    start: Float64Array.from(order, (i) => c.start[i]), duration: Float64Array.from(order, (i) => c.duration[i]),
    velocity: Float64Array.from(order, (i) => c.velocity[i]), articulation: Int32Array.from(order, (i) => c.articulation[i]),
    expr: Int32Array.from(order, (i) => c.expr[i]), motif: Int32Array.from(order, (i) => c.motif[i]), cell: Int32Array.from(order, (i) => c.cell[i]),
  };
  // motifs refer to notes by id
  const byId = new Map<number, number>();
  for (let i = 0; i < n; i++) byId.set(notes.id[i], i);
  const motifs: Motif[] = unit.motifs.map((m) => ({
    kind: m.kind, label: m.label, name: m.name ?? "", bell: !!m.bell, key: m.key ?? "", form: m.form ?? "", start: m.start, end: m.end,
    lanes: ((m.matched ? m.matchedTracks : undefined) ?? m.tracks).map((id) => trackIndex.get(id)).filter((i): i is number => i !== undefined),
    notes: m.notes.map((id) => byId.get(id)).filter((i): i is number => i !== undefined),
  })).sort((a, b) => a.start - b.start);
  // the motif's opening cell in note names: as many of the motif's own names as the notes marked as that cell count
  let cellNotes = 0;
  for (let i = 0; i < n; i++) if (c.cell[i] >= cellNotes) cellNotes = c.cell[i] + 1;
  const shapeNames = unit.motifShape?.names;
  const headCell = headCellNames(Array.isArray(shapeNames) ? shapeNames : undefined, cellNotes);
  const lifts = liftKeys(unit.keys.map((k) => k.label));
  // ---- the streamed audio
  const a = unit.audio;
  const stream: StreamInfo = {
    blockFrames: a.blockFrames ?? 4800, preroll: a.prerollPackets ?? 50, bytes: 0,
    tracks: tracks.map((t) => {
      const ta = a.tracks[t.id];
      if (!ta?.packets || !ta.index || !ta.opusHead || ta.packetCount === undefined || ta.preSkip === undefined || ta.finalGranule === undefined || ta.silence === undefined) {
        throw new Error(`${t.id}: the piece has no packet stream for this track (export it again: python music/vo.py export ${source.id} --app)`);
      }
      return {
        id: t.id, packetsUrl: new URL(ta.packets, baseUrl).href, indexUrl: new URL(ta.index, baseUrl).href, packetCount: ta.packetCount,
        preSkip: ta.preSkip, finalGranule: ta.finalGranule, opusHead: ta.opusHead, silence: ta.silence,
      };
    }),
  };
  stream.bytes = tracks.reduce((s, t) => s + (a.tracks[t.id].bytes ?? 0), 0);
  return {
    unitIndex: ui, units: source.units.length,
    unitList: source.units.map((u) => ({ id: u.id, title: u.title, length: u.length, attaccaNext: !!u.attaccaNext })), unitTitle: unit.title,
    baseUrl, id: source.id, title: source.title, subtitle: source.subtitle ?? "", composer: source.composer ?? "",
    kind: source.kind ?? "original", scene: source.scene ?? "nave", key: source.key ?? "",
    loop: source.loop, sampleRate: source.sampleRate, frames: unit.frames, length: unit.length,
    tracks, stems: source.stems, families: source.families, articulations: source.articulations, exprCurves: source.exprCurves,
    timeline: unit.timeline,
    sections: unit.sections.map((s) => ({ name: s.name, letter: s.letter ?? "", title: s.title ?? s.name, role: s.role ?? null, start: s.start, end: s.end })),
    keys: unit.keys.map((k, i) => ({ start: k.start, label: k.label, detail: k.detail ?? "", lift: lifts[i] })),
    harmony: unit.harmony.map((h) => ({ start: h.start, end: h.end, label: h.label, slash: h.slash ?? "" })),
    motifs, headCell, notes,
    envelopes: tracks.map((t) => bytes(unit.envelopes.tracks[t.id] ?? "")),
    envelopeHz: unit.envelopes.hz, envelopeFloorDb: unit.envelopes.floorDb, overview: unit.overview ?? { hz: 1, db: [] }, stream,
  };
}

/** The buffers to hand over with a packed piece (moved, not copied). */
export function transferables(p: PackedPiece): ArrayBuffer[] {
  return [...Object.values(p.notes), ...p.envelopes].map((a) => a.buffer as ArrayBuffer);
}
