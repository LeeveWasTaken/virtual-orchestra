"""What the recorder auditions play (make_audition.py renders them).

solo_audition(inst)      one recorder alone: a tongued and a slurred scale, a tune, fast tonguing (staccato and tongued
                         sixteenths, a repeated note), three dynamics, a swell and a fade to nothing on one note, the
                         optional vibrato, the lowest and the highest note.
consort_audition()       all four: imitative entries, a four-part chorale phrase, a staccato dance, a final chord.
Consort                  the four instruments as one object for core.audition.render_audition (seats from the README).
The tunes are our own (nothing quoted).
"""
from __future__ import annotations

import numpy as np

from core.dsp import pan_stereo
from core.events import NoteEvent as NE
from core.registry import create

IDS = ["recorder_soprano", "recorder_alto", "recorder_tenor", "recorder_bass"]
# seats suggested to the lead (README "For the lead"): pan -1 .. +1, width, hall send dB
SEATS = {"recorder_soprano": (-0.30, 0.0, -11.0), "recorder_alto": (-0.10, 0.0, -11.0),
         "recorder_tenor": (0.10, 0.0, -11.0), "recorder_bass": (0.30, 0.0, -11.0)}
MAJOR = [0, 2, 4, 5, 7, 9, 11, 12]
# (scale degree offset in semitones from the tonic, beats, slurred to the previous note)
TUNE = [(0, 1, 0), (2, 1, 1), (4, 1, 1), (5, 1.5, 0), (4, 0.5, 1), (2, 1, 1), (4, 1, 0), (7, 2, 1),
        (9, 1, 0), (7, 0.5, 1), (5, 0.5, 1), (4, 1, 1), (5, 1, 0), (2, 1, 1), (-1, 1, 1), (0, 3, 0)]


def solo_audition(inst) -> tuple[list[NE], list[tuple[float, str]]]:
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    ev: list[NE] = []
    marks: list[tuple[float, str]] = []
    t = 0.3
    scale = [lo + s for s in MAJOR] + [lo + 12 + s for s in MAJOR[1:] if lo + 12 + s <= hi]
    updown = scale + scale[-2::-1]

    marks.append((t, "scale tongued"))
    for k, p in enumerate(updown):
        ev.append(NE(p, t + k * 0.3, 0.28, 84, "sustain"))
    t += len(updown) * 0.3 + 1.0
    marks.append((t, "scale slurred"))
    for k, p in enumerate(updown):
        ev.append(NE(p, t + k * 0.3, 0.3, 84, "legato"))
    t += len(updown) * 0.3 + 1.2

    marks.append((t, "tune"))
    tonic, beat, b = lo + 12, 0.6, 0.0
    for off, beats, slur in TUNE:
        ev.append(NE(tonic + off, t + b * beat, beats * beat * (1.0 if slur or beats < 1 else 0.96), 80,
                     "legato" if slur else "sustain"))
        b += beats
    # the slurred notes must touch the note before them: lengthen every note that a slurred one follows
    for i in range(len(ev) - len(TUNE), len(ev) - 1):
        if ev[i + 1].articulation == "legato":
            ev[i].duration = ev[i + 1].start - ev[i].start
    t += b * beat + 1.2

    marks.append((t, "fast: staccato"))
    run = [tonic + s for s in (0, 2, 4, 5, 7, 5, 4, 2, 0, 4, 7, 12, 7, 4, 2, 0)]
    for k, p in enumerate(run):
        ev.append(NE(p, t + k * 0.125, 0.06, 92, "staccato"))
    t += len(run) * 0.125 + 0.8
    marks.append((t, "fast: tongued"))
    for k, p in enumerate(run):
        ev.append(NE(p, t + k * 0.125, 0.115, 92, "sustain"))
    t += len(run) * 0.125 + 0.8
    marks.append((t, "repeated note"))
    for k in range(12):
        ev.append(NE(tonic + 7, t + k * 0.15, 0.07, 96 if k % 4 == 0 else 80, "staccato"))
    t += 12 * 0.15 + 1.0

    for name, vel in (("p", 45), ("mf", 80), ("f", 115)):
        marks.append((t, name))
        for k, off in enumerate((0, 4, 7, 4)):
            ev.append(NE(tonic + off, t + k * 0.45, 0.45 if k < 3 else 0.9, vel, "legato" if k else "sustain"))
        t += 3 * 0.45 + 0.9 + 0.7
    marks.append((t, "swell and fade"))
    ev.append(NE(tonic + 4, t, 5.0, 120, "sustain", expr=[[0.0, 0.2], [2.5, 1.0], [5.0, 0.0]]))
    t += 5.0 + 0.9
    marks.append((t, "vib = 1"))
    ev.append(NE(tonic + 7, t, 3.0, 88, "sustain", params={"vib": 1.0}))
    t += 3.0 + 0.9
    marks.append((t, "lowest, highest"))
    ev.append(NE(lo, t, 1.6, 84, "sustain"))
    ev.append(NE(hi, t + 1.9, 1.6, 84, "sustain"))
    return ev, marks


def consort_audition() -> tuple[list[NE], list[tuple[float, str]]]:
    """Four parts in F major / D minor, 76 beats a minute."""
    beat = 60.0 / 76.0
    ev: list[NE] = []
    marks: list[tuple[float, str]] = []
    S, A, T, B = IDS

    def part(iid: str, t0: float, notes: list[tuple], vel: float = 80) -> None:
        """notes: (pitch or None for a rest, beats, 's' slurred | 't' tongued | '.' staccato)."""
        b = 0.0
        first = len(ev)
        for p, beats, how in notes:
            if p is not None:
                art = {"s": "legato", "t": "sustain", ".": "staccato"}[how]
                ev.append(NE(p, t0 + b * beat, beats * beat * (0.5 if how == "." else 0.97), vel, art, instrument=iid))
            b += beats
        for i in range(first, len(ev) - 1):
            if ev[i + 1].articulation == "legato" and ev[i].articulation != "staccato":
                ev[i].duration = ev[i + 1].start - ev[i].start

    t = 0.4
    marks.append((t, "entries"))
    motif = [(0, 1, "t"), (7, 1, "s"), (5, 0.5, "t"), (4, 0.5, "s"), (2, 1, "s"), (4, 2, "t")]      # from the entry note

    def entry(base: int) -> list[tuple]:
        return [(base + o, d, h) for o, d, h in motif]
    part(B, t, entry(53) + [(57, 2, "t"), (58, 2, "s"), (60, 2, "t"), (53, 2, "s"), (48 + 12, 2, "t"), (53, 4, "t")])
    part(T, t + 2 * beat, entry(60) + [(65, 2, "t"), (62, 2, "s"), (64, 2, "t"), (67, 2, "s"), (65, 4, "t")])
    part(A, t + 4 * beat, entry(65) + [(69, 2, "t"), (70, 2, "s"), (69, 2, "t"), (69, 4, "t")])
    part(S, t + 6 * beat, entry(72) + [(77, 2, "t"), (76, 1, "s"), (74, 1, "s"), (72, 4, "t")])
    t += 20 * beat + 1.0

    marks.append((t, "chorale"))
    part(S, t, [(77, 2, "t"), (76, 1, "s"), (74, 1, "s"), (72, 2, "t"), (74, 2, "s"), (77, 1, "t"), (79, 1, "s"), (81, 2, "s"),
                (79, 2, "t"), (77, 4, "s")], 76)
    part(A, t, [(72, 2, "t"), (72, 2, "t"), (69, 2, "t"), (70, 2, "s"), (72, 2, "t"), (72, 2, "t"), (72, 1, "t"), (70, 1, "s"),
                (69, 4, "s")], 72)
    part(T, t, [(69, 2, "t"), (67, 2, "s"), (65, 2, "t"), (65, 2, "t"), (65, 1, "t"), (67, 1, "s"), (69, 2, "s"), (67, 2, "t"),
                (65, 4, "s")], 72)
    part(B, t, [(53, 2, "t"), (60, 2, "t"), (53, 2, "t"), (58, 2, "t"), (57, 2, "t"), (53, 2, "s"), (60, 2, "t"), (53, 4, "t")], 76)
    t += 18 * beat + 1.0

    marks.append((t, "dance (staccato)"))
    for rep_ in range(2):
        t0 = t + rep_ * 4 * beat
        part(S, t0, [(77, 0.5, "."), (79, 0.5, "."), (81, 0.5, "."), (79, 0.5, "."), (77, 0.5, "."), (76, 0.5, "."), (74, 1, "t")], 92)
        part(A, t0, [(72, 1, "."), (72, 1, "."), (69, 1, "."), (70, 1, "t")], 84)
        part(T, t0, [(65, 1, "."), (67, 1, "."), (65, 1, "."), (65, 1, "t")], 84)
        part(B, t0, [(53, 0.5, "."), (60, 0.5, "."), (53, 0.5, "."), (60, 0.5, "."), (57, 0.5, "."), (53, 0.5, "."), (58, 1, "t")], 92)
    t += 8 * beat + 0.6

    marks.append((t, "final chord p < f"))
    for iid, p in ((S, 81), (A, 77), (T, 72), (B, 53)):
        ev.append(NE(p, t, 5.0, 118, "sustain", expr=[[0.0, 0.3], [3.5, 1.0], [5.0, 0.85]], instrument=iid))
    return ev, marks


class Consort:
    """The four recorders as one "instrument" for render_audition: every event goes to the instrument it names, each
    part is seated (SEATS) and the parts are summed."""
    id = "recorder_consort"

    def __init__(self, **options):
        self.insts = {i: create(i, **options) for i in IDS}

    def render(self, events: list[NE], seed: int = 0) -> np.ndarray:
        parts = []
        for k, (iid, inst) in enumerate(self.insts.items()):
            y = inst.render([e for e in events if e.instrument == iid], seed=seed + k)
            parts.append(pan_stereo(y, SEATS[iid][0], SEATS[iid][1]))
        n = max(len(p) for p in parts)
        out = np.zeros((n, 2))
        for p in parts:
            out[: len(p)] += p
        return out.astype(np.float32)
