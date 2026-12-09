"""Render the trumpet auditions. Run from the repo root:
    python music/instruments/trumpets/make_audition.py [tag]          the section `trumpets` (default tag: its version)
    python music/instruments/trumpets/make_audition.py trumpet_solo [tag]
    python music/instruments/trumpets/make_audition.py trumpet_muted [tag]     (both mutes, one after the other)

The section:

Sections: the standard ones from core.audition (scale, staccato run, 3-note chord, pp->ff crescendo on a
held note, the leitmotif legato) plus: soft vs heroic (the leitmotif head veiled at p, then ff), a fanfare
call (staccato triplets into marcato, a3) answered by marcato/staccato chords (divisi a3), repeated 16th
tonguing, and the leitmotif at the climax after a key lift (E minor, ff, a3 legato, top of the range).
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402

from core import SEC_PER_BEAT  # noqa: E402
from core.audition import default_audition, render_audition  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.theory import LEITMOTIF  # noqa: E402

from instrument import Trumpets  # noqa: E402

VERSION = "v5"
B = SEC_PER_BEAT


def extra_sections(t: float) -> tuple[list[NoteEvent], list[tuple[float, str]]]:
    ev: list[NoteEvent] = []
    marks: list[tuple[float, str]] = []
    # soft vs heroic: the head cell D A Bb A in the D5 octave, p then ff
    marks.append((t, "soft p"))
    head = [(74, 0.0, 2.0), (81, 2.0, 1.0), (82, 3.0, 0.5), (81, 3.5, 0.5)]
    for vel, lab in ((44, None), (120, "heroic ff")):
        if lab:
            marks.append((t, lab))
        for p, sb, lb in head:
            ev.append(NoteEvent(p, t + sb * B, lb * B, vel, "legato"))
        t += 4 * B + 1.5
    # fanfare call (a3): triplet staccatos into a marcato, twice, then a held marcato
    marks.append((t, "fanfare call"))
    trip = B / 3
    call = [(69, 0, trip), (69, trip, trip), (69, 2 * trip, trip), (74, B, 2 * B),
            (69, 3 * B, trip), (69, 3 * B + trip, trip), (69, 3 * B + 2 * trip, trip), (77, 4 * B, B), (76, 5 * B, B), (74, 6 * B, 2 * B)]
    for p, s, d in call:
        art = "staccato" if d < B * 0.5 else "marcato"
        ev.append(NoteEvent(p, t + s, d * (0.9 if art == "staccato" else 1.0), 112 if art == "marcato" else 104, art))
    t += 8 * B + 1.0
    # answer in chords (divisi): marcato Dm / Gm / A, repeated staccato chords, final Dm held
    marks.append((t, "chords"))
    chords = [((69, 74, 77), 0, B, "marcato"), ((70, 74, 79), B, B, "marcato"), ((69, 73, 76), 2 * B, B, "marcato")]
    for k in range(6):
        chords.append(((69, 73, 76), 3 * B + k * B / 2, B / 2 * 0.8, "staccato"))
    chords.append(((69, 74, 77), 6 * B, 3 * B, "marcato"))
    for ch, s, d, art in chords:
        for p in ch:
            ev.append(NoteEvent(p, t + s, d, 114, art))
    t += 9 * B + 1.5
    # repeated tonguing: 16ths on A4, two bars, accent every beat
    marks.append((t, "16ths"))
    for k in range(32):
        ev.append(NoteEvent(69 if k < 16 else 74, t + k * B / 4, B / 4, 108 if k % 4 == 0 else 92, "staccato"))
    t += 8 * B + 1.5
    # the leitmotif at the climax after a key lift (E minor), ff, a3, top octave
    marks.append((t, "climax leitmotif (E minor ff)"))
    for p, sb, lb in LEITMOTIF:
        q = p + 14                     # D4 -> E5 (key lift a whole tone, up an octave)
        ev.append(NoteEvent(q, t + sb * B, lb * B, 122 if sb < 8 else 116, "legato",
                            expr=[[0.0, 1.0], [lb * B * 0.6, 1.0], [lb * B, 0.92]] if lb >= 2 else None))
    t += 12 * B + 1.0
    return ev, marks


def main(tag: str = VERSION) -> dict:
    inst = Trumpets()
    events, marks = default_audition(inst, art_short="staccato")
    t_end = max(e.end for e in events) + 2.0
    ev2, mk2 = extra_sections(t_end)
    return render_audition(inst, events + ev2, marks + mk2, HERE / "audition", tag=tag)


# ------------------------------------------------------------------------------------------------ one player
ONE_VERSION = {"trumpet_solo": "v1", "trumpet_muted": "v1"}


def one_player_sections(t: float, lo: int, hi: int, params: dict, label: str = "", chords: bool = False,
                        vibrato: bool = False) -> tuple[list[NoteEvent], list[tuple[float, str]], float]:
    """A scale, a staccato run, a melody (the leitmotif, slurred), a fanfare, pp to ff on one note, velocity steps,
    repeated sixteenths; with `vibrato` a second melody with vibrato; with `chords` three players in chords."""
    from core.theory import D_HARMONIC_MINOR, scale_notes
    ev: list[NoteEvent] = []
    marks: list[tuple[float, str]] = []

    def add(p, s, d, vel, art="sustain", **kw):
        ev.append(NoteEvent(p, t + s, d, vel, art, params={**params, **kw.pop("params", {})}, **kw))

    def mark(name):
        marks.append((t, f"{label}{name}"))

    base = 62 if lo <= 62 else 62 + 12
    notes = [p for p in scale_notes(base, base + 12, D_HARMONIC_MINOR)]
    seq = notes + notes[-2::-1]
    step = B / 2
    mark("scale")
    for k, p in enumerate(seq):
        add(p, k * step, step * 0.95, 84 + 10 * np.sin(k / 3))
    t += len(seq) * step + 1.2
    mark("staccato")
    for k, p in enumerate(seq):
        add(p, k * step, step * 0.5, 96 if k % 4 == 0 else 80, "staccato")
    t += len(seq) * step + 1.2
    mark("melody (slurred)")
    for p, sb, lb in LEITMOTIF:
        add(p + (12 if base + 12 <= hi - 3 else 0), sb * B, lb * B, 92 if sb < 4 else 84, "legato")
    t += 12 * B + 1.0
    if vibrato:
        mark("melody with vibrato")
        for p, sb, lb in LEITMOTIF:
            add(p + 12, sb * B, lb * B, 80 if sb < 4 else 72, "legato", params={"vibrato": 0.8 if lb >= 1 else 0.3})
        t += 12 * B + 1.0
    mark("fanfare")
    trip = B / 3
    call = [(69, 0, trip), (69, trip, trip), (69, 2 * trip, trip), (74, B, 2 * B), (69, 3 * B, trip), (69, 3 * B + trip, trip),
            (69, 3 * B + 2 * trip, trip), (77, 4 * B, B), (76, 5 * B, B), (74, 6 * B, 2 * B)]
    for p, s0, d in call:
        art = "staccato" if d < B * 0.5 else "marcato"
        add(p, s0, d * (0.9 if art == "staccato" else 1.0), 112 if art == "marcato" else 104, art)
    t += 8 * B + 1.0
    mark("pp to ff on one note")
    add(69, 0.0, 5.0, 127, expr=[[0.0, 0.12], [4.5, 1.0], [5.0, 1.0]])
    t += 5.0 + 1.2
    mark("velocities 20..127")
    for k, v in enumerate((20, 36, 50, 64, 78, 92, 108, 127)):
        add(69, k * 0.7, 0.6, v)
    t += 8 * 0.7 + 1.0
    mark("sixteenths p, f, ff")
    for g, v in enumerate((50, 96, 120)):
        for k in range(8):
            add(69, g * 9 * B / 4 + k * B / 4, B / 4, v + (6 if k % 4 == 0 else 0) if v < 120 else v, "staccato")
    t += 27 * B / 4 + 1.0
    if chords:
        mark("three players")
        for ch, s0, d, art, v in (((62, 65, 69), 0, 2 * B, "sustain", 70), ((62, 67, 70), 2 * B, 2 * B, "sustain", 84),
                                  ((61, 64, 69), 4 * B, 2 * B, "marcato", 104), ((62, 65, 74), 6 * B, 3 * B, "sustain", 110)):
            for p in ch:
                add(p, s0, d, v, art)
        for k in range(6):
            for p in (62, 65, 69):
                add(p, 9.5 * B + k * B / 2, B / 2 * 0.8, 100, "staccato")
        t += 13 * B + 1.2
    return ev, marks, t


def main_one(inst_id: str, tag: str | None = None) -> dict:
    from trumpets_solo import MUTED_RANGE, MUTES, SOLO_RANGE, TrumpetMuted, TrumpetSolo
    tag = tag or ONE_VERSION[inst_id]
    if inst_id == "trumpet_solo":
        ev, marks, _ = one_player_sections(0.3, *SOLO_RANGE, {}, vibrato=True)
        return render_audition(TrumpetSolo(), ev, marks, HERE / "audition", tag=tag)
    ev, marks, t = [], [], 0.3
    for m in MUTES:
        e, k, t = one_player_sections(t, *MUTED_RANGE, {"mute": m}, label=f"{m}: ", chords=True)
        ev += e
        marks += k
        t += 1.0
    return render_audition(TrumpetMuted(), ev, marks, HERE / "audition", tag=tag)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] in ONE_VERSION:
        meas = main_one(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
    else:
        meas = main(sys.argv[1] if len(sys.argv) > 1 else VERSION)
    d = meas["dry"]
    print(f"{meas['tag']}: {meas['seconds']:.1f} s  LUFS-I {d['lufs_integrated']:.1f}  M-max {d['lufs_momentary_max']:.1f}  "
          f"peak {d['peak_dbfs']:.1f}  TP {d['true_peak_dbtp']:.1f}  centroid {d['centroid_hz']:.0f} Hz  clicks {len(d['clicks'])}")
