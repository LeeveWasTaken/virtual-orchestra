// What the views work with: one unit of a piece, unpacked from format 2 (piece.v2.json, written by
// music/export/app_export.py; its schema's types are generated into piece-v2.d.ts). Times are seconds from the
// unit's start. load.ts builds these.
import type { Family, Stem, Track as TrackV2 } from "./piece-v2";
import type { Spans, TimeMap, TrackNotes } from "../core/timeline";
import type { StreamTrackInit } from "../audio/decoder";

export type { Family, Stem };
export type Track = TrackV2;

/** One unit (a movement) of a piece, as the chapter list shows it. */
export interface UnitInfo {
  id: string;
  title: string;
  length: number; // seconds
  attaccaNext: boolean; // the next unit follows without a break
}

export interface Section {
  name: string;
  letter: string;
  title: string;
  role: string | null;
  start: number;
  end: number;
}

export interface KeyChange {
  start: number;
  label: string;
  detail: string;
  lift: boolean; // the music settles a step above the key it was in (core/timeline.ts: liftKeys)
}

export interface Chord {
  start: number;
  end: number;
  label: string;
  slash: string;
}

/** A recurring idea the views call out: a statement of a piece's motif (its leitmotif, its tune, a fate motif), a
 * head cell. */
export interface Motif {
  kind: string; // "statement": a whole statement of an idea; "head": its opening cell; any other kind goes by its label
  label: string;
  name: string; // the idea it states, if the piece names it ("The tune"); "" otherwise
  bell: boolean;
  key: string;
  form: string;
  start: number;
  end: number;
  lanes: number[]; // the tracks that play it (indices)
  notes: number[]; // its notes (indices into Piece.notes)
}

/** How a note looks: a short flash, a sustained glow that follows the expression, a shimmer, a struck ring. */
export type VisualKind = "flash" | "glow" | "shimmer" | "ring" | "swell";

/** One note, unpacked from the columns, with derived fields the views need every frame. */
export interface Note {
  i: number; // index into Piece.notes
  id: number; // stable across re-exports of the same source
  track: number;
  pitch: number;
  start: number;
  duration: number;
  end: number;
  velocity: number;
  art: string;
  kind: VisualKind;
  expr: [number, number][] | null;
  motif: number;
  cell: number;
}

/** The streamed audio of the unit: what the decode worker and the mixer need. */
export interface StreamInfo {
  blockFrames: number;
  preroll: number; // packets decoded before a seek target
  tracks: StreamTrackInit[];
  bytes: number; // all packet files together
}

/** One unit of a piece, ready to play. It holds no reference to the parsed piece.v2.json: a symphony's document is
 * megabytes of note columns and base64 that nothing needs once this is built. */
export interface Piece {
  unitIndex: number;
  units: number; // how many units the piece has
  unitList: UnitInfo[]; // all of them (the same orchestra plays every one)
  unitTitle: string; // this unit's title ("I. Allegro con brio")
  baseUrl: string; // the piece's folder (audio paths are relative to it)
  id: string;
  title: string;
  subtitle: string;
  composer: string;
  kind: "original" | "classic" | "user";
  scene: "nave" | "hall" | "studio"; // the room the stage draws
  key: string;
  loop: boolean; // the unit loops seamlessly; otherwise it plays once and stops
  sampleRate: number;
  frames: number; // the unit's length in frames
  length: number; // and in seconds
  tracks: Track[];
  stems: Stem[];
  families: Family[];
  time: TimeMap; // bars and beats
  sections: Section[];
  keys: KeyChange[];
  harmony: Chord[];
  motifs: Motif[]; // sorted by start
  headCell: string; // the opening cell of the piece's motif in note names ("D–A–B♭–A"), or ""
  spans: { sections: Spans; keys: Spans; harmony: Spans; motifs: Spans };
  notes: Note[]; // sorted by start
  noteStart: Float64Array;
  byTrack: TrackNotes[]; // per track, sorted by start, with the index a frame searches
  envelopes: Uint8Array[]; // loudness per envelope frame, per track: 0 = envelopeFloorDb, 255 = 0 dBFS
  envelopeHz: number;
  envelopeFloorDb: number;
  overview: { hz: number; db: number[] };
  ring: number[]; // ring time (s) per track for struck notes
  stemIndex: number[]; // track -> index into stems
  trackIndex: Map<string, number>;
  stream: StreamInfo;
}
