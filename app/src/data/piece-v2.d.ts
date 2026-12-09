/* Generated from docs/formats/piece-v2.schema.json by pnpm schema. Do not edit. */

/**
 * A piece of the library as the app reads it (piece.v2.json, written by music/export/app_export.py). Times are seconds from the start of a unit (a movement); Python resolves tempo and metre into the bar/beat tables, the app only binary-searches them. Columns of equal length store the notes compactly.
 */
export interface PieceV2 {
  format: 2;
  /**
   * folder name in music/pieces/ and app data
   */
  id: string;
  title: string;
  subtitle?: string;
  composer?: string;
  /**
   * original: composed here; classic: a public-domain work; user: imported or made by the user
   */
  kind: "original" | "classic" | "user";
  version?: string;
  /**
   * where the notes come from (score code path or the edition)
   */
  source?: string;
  credits?: Credit[];
  /**
   * true: each unit loops seamlessly (game music); false: plays once and stops
   */
  loop: boolean;
  sampleRate: number;
  /**
   * the stage the visualizer draws: the Drowned Nave, the Concert Hall, a neutral studio
   */
  scene: "nave" | "hall" | "studio";
  key?: string;
  families: Family[];
  /**
   * the same orchestra for every unit; notes refer to tracks by index
   */
  tracks: Track[];
  stems: Stem[];
  articulations: string[];
  exprCurves: [number, number][][];
  /**
   * @minItems 1
   */
  units: [Unit, ...Unit[]];
}
export interface Credit {
  what: string;
  source: string;
  licence: string;
}
export interface Family {
  id: string;
  label: string;
  colour: string;
  order: number;
}
export interface Track {
  id: string;
  name: string;
  short: string;
  instrument: string;
  family: string;
  colour: string;
  stem: string;
  players: number;
  pitched: boolean;
  /**
   * @minItems 2
   * @maxItems 2
   */
  pitchRange: [number, number];
  keymap?: null | {
    [k: string]: string;
  };
  seat: Seat;
  /**
   * how the stage draws it: section = players as lights, kettles = timpani, organ = pipe façade, tower-bell = a swinging bell, ...
   */
  visual:
    | "section"
    | "kettles"
    | "drums"
    | "cymbals"
    | "fx"
    | "organ"
    | "piano"
    | "harp"
    | "choir"
    | "tower-bell"
    | "chimes"
    | "sparkle"
    | "mallets"
    | "glow";
  lufs?: number;
  peakDb?: number;
}
export interface Seat {
  x: number;
  y: number;
  z: number;
  pan?: number;
  depth?: number;
  width?: number | null;
  send?: number | null;
  [k: string]: unknown;
}
export interface Stem {
  id: string;
  label: string;
  fade: null | [number, number];
  tracks: string[];
}
export interface Unit {
  id: string;
  title: string;
  /**
   * audio length in frames at sampleRate (the loop length for a loop)
   */
  frames: number;
  /**
   * seconds
   */
  length: number;
  /**
   * the next unit follows without a break (Beethoven 5: III -> IV)
   */
  attaccaNext?: boolean;
  timeline: Timeline;
  sections: Section[];
  keys: KeyChange[];
  harmony: Chord[];
  motifs: Motif[];
  /**
   * the motif itself (pitches, names, rhythm) for the banner
   */
  motifShape?: {
    [k: string]: unknown;
  };
  notes: Notes;
  audio: {
    codec: "opus";
    /**
     * frames per silence-bitmap block (4800 = 0.1 s = 5 packets)
     */
    blockFrames?: number;
    /**
     * packets to decode before a seek target (S1: 50 = 1 s gives the linear decode to float rounding)
     */
    prerollPackets?: number;
    tracks: {
      [k: string]: TrackAudio;
    };
  };
  envelopes: {
    hz: number;
    floorDb: number;
    tracks: {
      [k: string]: string;
    };
  };
  overview?: {
    hz: number;
    db: number[];
  };
}
/**
 * bar and beat start times (seconds), resolved from the tempo and metre maps
 */
export interface Timeline {
  bars: {
    n: number[];
    t: number[];
    /**
     * written tempo at the bar start, quarter notes per minute
     */
    qpm: number[];
    sig: string[];
  };
  beats: {
    t: number[];
    /**
     * index into bars
     */
    bar: number[];
  };
  end: number;
}
export interface Section {
  name: string;
  letter?: string;
  title?: string;
  role?: string | null;
  start: number;
  end: number;
  startBar?: number;
  endBar?: number;
}
export interface KeyChange {
  start: number;
  bar?: number;
  label: string;
  detail?: string;
}
export interface Chord {
  start: number;
  end: number;
  bar?: number;
  beat?: number;
  chord?: string;
  label: string;
  bass?: string;
  slash?: string;
}
/**
 * a recurring idea the visualizer calls out (a leitmotif statement, a head cell, a fate motif). kind 'statement' is a whole statement of an idea (drawn boldest), 'head' its opening cell; any other kind is shown by its label
 */
export interface Motif {
  kind: string;
  label: string;
  form?: string;
  key?: string;
  /**
   * the idea this states, when the piece names it (The tune, Fate motif); a piece may have several. Without it the app says Leitmotif
   */
  name?: string;
  bar?: number;
  bell?: boolean;
  start: number;
  end: number;
  tracks: string[];
  matchedTracks?: string[];
  matched?: boolean;
  /**
   * note ids
   */
  notes: number[];
}
/**
 * columns of equal length, sorted by start; id is stable across re-exports of the same source (edits refer to it)
 */
export interface Notes {
  id: number[];
  track: number[];
  pitch: number[];
  start: number[];
  duration: number[];
  velocity: number[];
  articulation: number[];
  expr: number[];
  motif: number[];
  cell: number[];
}
/**
 * one track's audio in a unit, as the app streams it (spike S1). `file`, the whole Ogg Opus file, is optional: a looping piece keeps it beside the stream, a piece from the streaming mixer keeps its Ogg files outside the app's data (music/out/<id>/app_export/ogg, the reference for the decode check). The stream is `packets` (the Opus packets back to back) + `index` (one little-endian u16 size per packet; every packet is packetSamples = 960 frames, so packet i starts at stream frame 960 i). Configure the decoder with opusHead with its pre-skip field (bytes 10-11) zeroed, drop preSkip frames at the start yourself, trim at finalGranule, and pre-roll prerollPackets before a seek target.
 */
export interface TrackAudio {
  /**
   * Ogg Opus, relative to the piece folder (optional)
   */
  file?: string;
  /**
   * raw Opus packets, relative to the piece folder
   */
  packets: string;
  /**
   * u16 LE packet sizes, relative to the piece folder
   */
  index: string;
  packetCount: number;
  packetSamples?: 960;
  preSkip: number;
  /**
   * finalGranule - preSkip = the unit's frames
   */
  finalGranule: number;
  /**
   * base64 of the OpusHead packet as encoded (zero its pre-skip before configure)
   */
  opusHead: string;
  /**
   * base64 bitmap, little-endian bit order, one bit per blockFrames block: 1 = silent (peak below -100 dBFS)
   */
  silence: string;
  silentBlocks?: number;
  /**
   * size of the packets file
   */
  bytes?: number;
}
