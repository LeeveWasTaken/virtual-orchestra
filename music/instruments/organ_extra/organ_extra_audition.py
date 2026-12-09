"""Audition content of the organ_extra folder (CONTRACT section 7: scale, chord, crescendo, the leitmotif) plus
what each organ has of its own.

organ_drawbar: scale; the same phrase on every named registration; a chord with the rotary speaker going from slow
to fast and back; a fast right-hand line with percussion (detached, so every note is struck, then one slurred group);
a swell on the pedal; the leitmotif, legato.
organ_chamber: scale on the 8'; a four-part chorale (our own six chords: i V6 i iv6 V i in D minor) on 8+4; the same
phrase on each stop; a chord; a crescendo (the level only: a pipe has no swell); the leitmotif, legato.
"""
from __future__ import annotations

import numpy as np

from core import SEC_PER_BEAT
from core.events import NoteEvent
from core.theory import D_HARMONIC_MINOR, LEITMOTIF, scale_notes

N = NoteEvent
STEP = SEC_PER_BEAT / 2           # eighths at 96 bpm
# soprano, alto, tenor, bass of the chorale (MIDI), one chord per half note
CHORALE = [(74, 69, 65, 50), (76, 69, 64, 49), (77, 69, 65, 50), (74, 70, 67, 46), (73, 69, 64, 45), (74, 69, 65, 50)]
PHRASE = [(62, 0.0, 1.0), (65, 1.0, 0.5), (69, 1.5, 0.5), (74, 2.0, 1.0), (72, 3.0, 0.5), (70, 3.5, 0.5), (69, 4.0, 2.0)]


def _scale(ev, marks, t, base, label, params=None):
    marks.append((t, label))
    notes = scale_notes(base, base + 12, D_HARMONIC_MINOR)
    seq = notes + notes[-2::-1]
    for k, p in enumerate(seq):
        ev.append(N(p, t + k * STEP, STEP * 0.95, 84 + 10 * np.sin(k / 3), "sustain", params=dict(params or {})))
    return t + len(seq) * STEP + 1.0


def _leitmotif(ev, marks, t, label, params=None, shift=0):
    marks.append((t, label))
    for i, (p, sb, lb) in enumerate(LEITMOTIF):
        ev.append(N(p + shift, t + sb * SEC_PER_BEAT, lb * SEC_PER_BEAT, 92 if sb < 4 else 84,
                    "legato" if i else "sustain", params=dict(params or {})))
    return t + 12 * SEC_PER_BEAT + 1.0


def _phrase(ev, t, params, vel=90, left=(50, 57)):
    for p, sb, lb in PHRASE:
        ev.append(N(p, t + sb * SEC_PER_BEAT, lb * SEC_PER_BEAT * 0.97, vel, "sustain", params=dict(params)))
    for p in left:
        ev.append(N(p, t, 6 * SEC_PER_BEAT * 0.98, vel - 10, "sustain", params=dict(params)))
    return t + 6 * SEC_PER_BEAT + 0.8


def drawbar_audition(inst, registrations):
    ev, marks = [], []
    t = _scale(ev, marks, 0.3, 62, "scale (default)")
    for reg in registrations:
        marks.append((t, f"registration {reg}"))
        t = _phrase(ev, t, {"registration": reg})
    marks.append((t, "chord: rotary slow -> fast -> slow"))
    sw = [[0.0, "slow"], [3.0, "fast"], [9.0, "slow"]]
    for k, p in enumerate((38, 50, 57, 62, 65, 69)):
        prm = {"registration": "full"}
        if k == 0:
            prm["rotary"] = sw
        ev.append(N(p, t, 15.0, 84, "sustain", params=prm))
    t += 16.0
    marks.append((t, "fast line with percussion (jazz)"))
    s16 = 60.0 / 132 / 4                                    # sixteenths at 132 bpm
    line = [62, 65, 69, 72, 74, 72, 69, 65, 67, 70, 74, 77, 79, 77, 74, 70, 69, 72, 76, 79, 81, 79, 76, 72, 74, 69, 65, 62, 64, 61, 57, 62]
    for k, p in enumerate(line):
        ev.append(N(p, t + k * s16, s16 * 0.7, 96 if k % 4 == 0 else 88, "sustain", params={"registration": "jazz"}))
    t += len(line) * s16 + 0.3
    marks.append((t, "the same, slurred: one strike"))
    for k, p in enumerate(line[:16]):
        ev.append(N(p, t + k * s16, s16, 90, "legato" if k else "sustain", params={"registration": "jazz"}))
    t += 16 * s16 + 1.0
    marks.append((t, "swell (expr)"))
    for p in (50, 57, 62, 65, 69):
        ev.append(N(p, t, 7.0, 127, "sustain", expr=[[0.0, 0.15], [4.0, 1.0], [7.0, 0.3]], params={"registration": "gospel"}))
    t += 8.0
    t = _leitmotif(ev, marks, t, "leitmotif (legato, default)")
    return ev, marks


def chamber_audition(inst):
    ev, marks = [], []
    t = _scale(ev, marks, 0.3, 62, "scale (8')")
    marks.append((t, "chorale (8+4)"))
    for k, ch in enumerate(CHORALE):
        dur = 2.5 if k == len(CHORALE) - 1 else 1.25
        for p in ch:
            ev.append(N(p, t, dur * 0.98, 88, "legato" if k else "sustain", params={"registration": "8+4"}))
        t += dur
    t += 1.2
    for reg, shift in (("8", 0), ("4", 12), ("8+4", 0), ("full", 0)):
        marks.append((t, f"stop {reg}"))
        for p, sb, lb in PHRASE:
            ev.append(N(p + shift, t + sb * SEC_PER_BEAT, lb * SEC_PER_BEAT * 0.97, 90, "sustain", params={"registration": reg}))
        t += 6 * SEC_PER_BEAT + 1.0
    marks.append((t, "chord (full)"))
    for p in (38, 50, 57, 62, 65, 69, 74):
        ev.append(N(p, t, 3.0, 88, "sustain", params={"registration": "full"}))
    t += 4.2
    marks.append((t, "crescendo (level)"))
    ev.append(N(69, t, 5.0, 127, "sustain", expr=[[0.0, 0.12], [4.5, 1.0], [5.0, 1.0]]))
    t += 6.2
    t = _leitmotif(ev, marks, t, "leitmotif (legato, 8')")
    return ev, marks
