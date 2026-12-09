"""Audition content of the rhythm_bass folder: what a bass is asked to do in a rhythm section.

  scale                      two octaves up and down (eighths)
  eighths                    a steady eighth-note line on one chord tone and its fifth (the repeated-note test)
  walking                    a walking line in quarters over a ii-V-I-VI, with a chromatic approach and a hammer-on
  syncopated                 sixteenth-note funk figure with ghost notes, staccato notes and rests
  long notes                 whole notes left to ring, the last one longer than its recording, and a double stop
  three dynamics             one two-bar phrase at p, f and ff
bass_upright adds            a bowed phrase (detached, then slurred) and a bowed swell
"""
from __future__ import annotations

import numpy as np

from core.events import NoteEvent

N = NoteEvent


def _phrase(ev, t, base, sus, beat, vel, has_ghost=True):
    """Two bars: root, ghost, fifth, octave, a staccato pair, a walk back down."""
    s = beat / 4.0
    pat = [(0, 0, 3, sus), (3, 0, 1, "ghost"), (4, 7, 2, sus), (6, 12, 2, sus), (8, 10, 1, "staccato"), (10, 7, 1, "staccato"),
           (12, 5, 2, sus), (14, 3, 2, sus), (16, 0, 6, sus), (22, 0, 1, "ghost"), (23, 0, 1, "ghost"), (24, -2, 2, sus), (26, -5, 2, sus),
           (28, -2, 2, sus), (30, -1, 2, sus)]
    for (k, semis, ln, art) in pat:
        if art == "staccato" and "staccato" not in has_ghost:
            art = sus
        ev.append(N(base + semis, t + k * s, ln * s, vel + (4 if k % 8 == 0 else 0), art))
    return t + 32 * s


def bass_audition(inst, sus: str, bowed: bool = False):
    arts = set(inst.ranges)
    lo, hi = (int(v) for v in inst.ranges[sus])
    ev, marks = [], []
    t = 0.3
    beat = 0.5                       # 120 bpm
    root = 28 if lo <= 28 else lo    # E1
    # 1) scale: E major, two octaves up and down, eighths
    marks.append((t, "scale"))
    steps = [0, 2, 4, 5, 7, 9, 11]
    up = [root + 12 * o + s for o in (0, 1) for s in steps] + [root + 24]
    seq = [p for p in up + up[-2::-1] if lo <= p <= hi]
    for k, p in enumerate(seq):
        ev.append(N(p, t + k * beat / 2, beat / 2, 86 + 8 * np.sin(k / 3), sus))
    t += len(seq) * beat / 2 + 1.0
    # 2) steady eighths: two bars on A1, two on its fifth, accents on the beat
    marks.append((t, "eighths"))
    for k in range(32):
        p = 33 if k < 16 else 40
        ev.append(N(p, t + k * beat / 2, beat / 2, 98 if k % 2 == 0 else 88, sus))
    t += 32 * beat / 2 + 1.0
    # 3) walking line: Bm7 - E7 - Amaj7 - F#7, quarters, with approach notes; one hammer-on
    marks.append((t, "walking"))
    walk = [35, 38, 42, 39, 40, 44, 47, 46, 45, 49, 52, 49, 42, 46, 49, 36,
            35, 33, 30, 29, 28, 32, 35, 34, 33, 37, 40, 37, 30, 34, 37, 34]
    for k, p in enumerate(walk):
        prm = {"legato": True} if k in (7, 23) else {}
        ev.append(N(p, t + k * beat, beat, 92 + (5 if k % 4 == 0 else 0) - (4 if k % 4 == 3 else 0), sus, params=prm))
    t += len(walk) * beat + 1.0
    # 4) syncopated: sixteenths at 100 bpm with ghost notes, staccato and rests
    marks.append((t, "syncopated"))
    s = 0.15
    pat = [(0, 0, 2, sus, 100), (2, 0, 1, "ghost", 84), (3, 0, 1, sus, 90), (5, 7, 1, "staccato", 96), (6, 0, 1, "ghost", 80),
           (7, 5, 2, sus, 94), (10, 3, 1, "staccato", 98), (11, 0, 1, "ghost", 84), (12, 0, 2, sus, 102), (14, 0, 1, "ghost", 78),
           (15, -2, 1, sus, 92)]
    for bar in range(4):
        for (k, semis, ln, art, v) in pat:
            if art not in arts:
                art = sus
            ev.append(N(33 + semis + (5 if bar == 2 else 0), t + (bar * 16 + k) * s, ln * s, v, art))
    t += 64 * s + 1.0
    # 5) long notes: three whole notes left to ring into rests, a long one (7 s), a double stop
    marks.append((t, "long notes"))
    for k, p in enumerate((root, 33, 45)):
        ev.append(N(p, t + k * 2.5, 2.0, 96, sus))
    t += 7.5
    ev.append(N(root, t, 7.0, 100, sus))
    t += 8.0
    ev.append(N(33, t, 2.5, 92, sus))
    ev.append(N(40, t, 2.5, 92, sus))
    t += 3.5
    # 6) one phrase at p, f, ff
    for name, vel in (("p", 40), ("f", 100), ("ff", 122)):
        marks.append((t, f"phrase {name}"))
        t = _phrase(ev, t, 33, sus, beat, vel, arts) + 0.8
    if bowed:
        marks.append((t, "bowed detached"))
        line = [45, 47, 49, 52, 50, 49, 47, 45]
        for k, p in enumerate(line):
            ev.append(N(p, t + k * 0.6, 0.6, 88, "sustain"))
        t += len(line) * 0.6 + 0.8
        marks.append((t, "bowed slurred"))
        for k, p in enumerate(line):
            ev.append(N(p, t + k * 0.6, 0.6, 88, "sustain" if k % 4 == 0 else "legato"))
        t += len(line) * 0.6 + 0.8
        marks.append((t, "bowed swell"))
        ev.append(N(33, t, 6.0, 118, "sustain", expr=[[0.0, 0.15], [4.0, 1.0], [6.0, 0.3]]))
        t += 7.0
    for e in ev:
        if e.articulation not in arts:
            e.articulation = sus
    return ev, marks
