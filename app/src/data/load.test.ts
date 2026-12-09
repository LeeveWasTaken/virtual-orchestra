// From the document (piece.v2.json) to the views' objects: packing in the worker's half, building in the page's.
import { describe, expect, it } from "vitest";
import { activeLo, barBeatAt, startedHi } from "../core/timeline";
import { build, unpack } from "./load";
import { pack, transferables } from "./packed";
import type { PieceV2 } from "./piece-v2";

function document(): PieceV2 {
  const audio = (id: string) => ({
    file: `audio/${id}.ogg`, packets: `audio/${id}.packets`, index: `audio/${id}.idx`, packetCount: 501, packetSamples: 960 as const,
    preSkip: 312, finalGranule: 480_312, opusHead: "T3B1c0hlYWQBAjgBgLsAAAAAAA==", silence: "AAAA", silentBlocks: 0, bytes: 1000,
  });
  const track = (id: string, family: string, instrument: string) => ({
    id, name: id.toUpperCase(), short: id, instrument, family, colour: "#E9C46A", stem: "high", players: 2, pitched: true,
    pitchRange: [48, 84] as [number, number], keymap: null, seat: { x: 0, y: 0, z: 0.3 }, visual: "section" as const,
  });
  return {
    format: 2, id: "tiny", title: "Tiny", subtitle: "a test", kind: "user", loop: false, sampleRate: 48000, scene: "nave", key: "C minor",
    families: [{ id: "strings", label: "Strings", colour: "#E9C46A", order: 1 }],
    tracks: [track("violins", "strings", "violins"), track("bell", "bells", "church_bell")],
    stems: [{ id: "high", label: "High", fade: [0.3, 0.5], tracks: ["violins", "bell"] }],
    articulations: ["legato", "hit", "staccato"],
    exprCurves: [[[0, 0.5], [2, 1]]],
    units: [{
      id: "tiny", title: "Tiny", frames: 480_000, length: 10,
      timeline: { bars: { n: [1, 2, 3], t: [0, 4, 8], qpm: [60, 60, 120], sig: ["4/4", "4/4", "4/4"] }, beats: { t: [0, 1, 2, 3, 4, 5, 6, 7, 8, 8.5, 9, 9.5], bar: [0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2] }, end: 10 },
      sections: [{ name: "A", start: 0, end: 10 }],
      keys: [{ start: 0, label: "C minor" }],
      harmony: [{ start: 0, end: 4, label: "Cm" }, { start: 4, end: 10, label: "G", slash: "/B" }],
      // out of order on purpose (a file not written by the exporter): ids are not positions
      motifs: [{ kind: "statement", label: "Statement 1", start: 4, end: 6, tracks: ["violins"], matchedTracks: ["violins"], matched: true, notes: [70, 50] }],
      notes: {
        id: [10, 70, 50, 20], track: [0, 0, 0, 1], pitch: [60, 67, 63, 43], start: [0, 5, 4, 2], duration: [2, 1, 1, 0.5],
        velocity: [80, 100, 90, 127], articulation: [0, 2, 0, 1], expr: [0, -1, -1, -1], motif: [-1, 0, 0, -1], cell: [-1, -1, -1, -1],
      },
      audio: { codec: "opus", blockFrames: 4800, prerollPackets: 50, tracks: { violins: audio("violins"), bell: audio("bell") } },
      envelopes: { hz: 50, floorDb: -80, tracks: { violins: btoa(String.fromCharCode(0, 128, 255)), bell: btoa(String.fromCharCode(255)) } },
      overview: { hz: 4, db: [-30, -20, -10] },
    }],
  };
}

describe("loading a piece", () => {
  it("packs the notes into columns sorted by start, and the envelopes into bytes", () => {
    const p = pack(document(), "http://host/data/tiny/");
    expect([...p.notes.start]).toEqual([0, 2, 4, 5]);
    expect([...p.notes.id]).toEqual([10, 20, 50, 70]);
    expect([...p.notes.track]).toEqual([0, 1, 0, 0]);
    expect([...p.envelopes[0]]).toEqual([0, 128, 255]);
    expect(p.envelopeFloorDb).toBe(-80);
    // motifs name their notes by id: here they become positions in the sorted columns
    expect(p.motifs[0].notes).toEqual([3, 2]);
    expect(p.motifs[0].lanes).toEqual([0]);
    // everything large crosses to the page without a copy
    expect(transferables(p).length).toBe(10 + 2);
    expect(p.stream.tracks[1]).toMatchObject({ id: "bell", packetsUrl: "http://host/data/tiny/audio/bell.packets", indexUrl: "http://host/data/tiny/audio/bell.idx", preSkip: 312, packetCount: 501 });
    expect(p.stream.bytes).toBe(2000);
    expect(p.stream.preroll).toBe(50);
  });

  it("builds what the views use: notes with their look, per-track indexes, bar and beat tables", () => {
    const piece = build(pack(document(), "http://host/data/tiny/"));
    expect(piece.loop).toBe(false);
    expect(piece.length).toBe(10);
    expect(piece.notes.map((n) => [n.i, n.id, n.kind])).toEqual([[0, 10, "glow"], [1, 20, "ring"], [2, 50, "glow"], [3, 70, "flash"]]);
    expect(piece.notes[0].expr).toEqual([[0, 0.5], [2, 1]]);
    expect(piece.byTrack.map((t) => t.notes.length)).toEqual([3, 1]);
    // the bell rings 16 s (5 x 3.2 s): its note is still to be seen at 9 s; the violins' first note is long over
    expect(startedHi(piece.byTrack[1], 9) - activeLo(piece.byTrack[1], 9)).toBe(1);
    expect(activeLo(piece.byTrack[0], 9)).toBe(3);
    expect(barBeatAt(piece.time, 8.6)).toMatchObject({ bar: 3, beat: 2, beats: 4 });
    expect(piece.harmony[1]).toEqual({ start: 4, end: 10, label: "G", slash: "/B" });
    expect(piece.keys).toEqual([{ start: 0, label: "C minor", detail: "", lift: false }]);
    expect(piece.motifs[0]).toMatchObject({ kind: "statement", label: "Statement 1", name: "", bell: false });
    expect(piece.headCell).toBe("");
    expect(piece.sections[0]).toMatchObject({ letter: "", title: "A", role: null });
    expect(piece.stemIndex).toEqual([0, 0]);
    expect(piece.trackIndex.get("bell")).toBe(1);
    expect(unpack(document(), "http://host/data/tiny/").notes.length).toBe(4);
  });

  it("carries what the library and the stage need: composer, kind, the room, the movements", () => {
    const doc = document();
    const plain = build(pack(doc, "http://host/data/tiny/"));
    expect(plain).toMatchObject({ composer: "", kind: "user", scene: "nave", units: 1, unitIndex: 0, unitTitle: "Tiny" });
    expect(plain.unitList).toEqual([{ id: "tiny", title: "Tiny", length: 10, attaccaNext: false }]);
    doc.composer = "A. Composer";
    doc.scene = "hall";
    doc.units = [{ ...doc.units[0], id: "m3", title: "III. Allegro", attaccaNext: true }, { ...doc.units[0], id: "m4", title: "IV. Allegro", length: 12 }];
    const second = build(pack(doc, "http://host/data/tiny/", 1));
    expect(second).toMatchObject({ composer: "A. Composer", scene: "hall", units: 2, unitIndex: 1, unitTitle: "IV. Allegro" });
    expect(second.unitList).toEqual([{ id: "m3", title: "III. Allegro", length: 10, attaccaNext: true }, { id: "m4", title: "IV. Allegro", length: 12, attaccaNext: false }]);
    // a unit past the last one is the last one
    expect(pack(doc, "http://host/data/tiny/", 9).unitIndex).toBe(1);
  });

  it("carries a piece's own words: the name of its motif, its head cell, the key that is a lift", () => {
    const doc = document();
    const u = doc.units[0];
    u.keys = [{ start: 0, label: "F major" }, { start: 4, bar: 2, label: "G major", detail: "a tone up" }];
    u.motifs = [{ ...u.motifs[0], name: "The tune", key: "F major", form: "the head" }, { kind: "head", label: "Head cell", start: 0, end: 2, tracks: ["bell"], notes: [20] }];
    u.motifShape = { pitches: [60, 64, 67], names: ["C", "E", "G"] };
    u.notes.cell = [0, -1, -1, 1];
    const piece = build(pack(doc, "http://host/data/tiny/"));
    expect(piece.keys.map((k) => [k.label, k.detail, k.lift])).toEqual([["F major", "", false], ["G major", "a tone up", true]]);
    expect(piece.motifs.map((m) => [m.kind, m.name, m.key, m.form])).toEqual([["head", "", "", ""], ["statement", "The tune", "F major", "the head"]]);
    expect(piece.headCell).toBe("C–E"); // two notes are marked as the cell (0 and 1): two of the motif's names
    // a piece that marks four, with a motif that begins D A B-flat A
    u.motifShape = { names: ["D", "A", "B♭", "A", "G", "F", "E", "C♯", "D"] };
    u.notes.cell = [0, 1, 2, 3];
    expect(pack(doc, "http://host/data/tiny/").headCell).toBe("D–A–B♭–A");
  });

  it("says what is wrong with a piece it cannot play", () => {
    const old = document();
    delete (old.units[0].audio.tracks.bell as { packets?: string }).packets;
    expect(() => pack(old, "http://host/")).toThrow(/bell: the piece has no packet stream/);
    const bad = document();
    bad.units[0].notes.track[1] = 7;
    expect(() => pack(bad, "http://host/")).toThrow(/track 7/);
    expect(() => pack({ ...document(), format: 1 } as unknown as PieceV2, "http://host/")).toThrow(/format 1/);
  });
});
