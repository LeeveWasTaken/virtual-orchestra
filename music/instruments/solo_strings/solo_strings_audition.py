"""Solo strings: what the auditions play (make_audition.py renders them).

One audition per instrument: a scale (up detached, down slurred), a slow melody with long notes (the leitmotif,
with swells), a fast passage (slurred and short strokes), pizzicato, one phrase at pp, mf and ff, a tremolo and
double stops. And a duet of the two.
"""
from __future__ import annotations

from core.events import NoteEvent as N
from core.theory import D_HARMONIC_MINOR, LEITMOTIF, scale_notes


def solo(base: int) -> tuple[list[N], list[tuple[float, str]]]:
    """base: the D in the middle of the instrument's lower register (cello D3 = 50, viola D4 = 62)."""
    ev: list[N] = []
    marks: list[tuple[float, str]] = []
    t = 0.3
    # 1. scale: two octaves of D harmonic minor from the D below, up detached, down under one slur per bar
    marks.append((t, "scale"))
    up = scale_notes(base - 12, base + 12, D_HARMONIC_MINOR)
    step = 0.3
    for k, p in enumerate(up):
        ev.append(N(p, t + k * step, step * 0.92, 84 + 8 * (k % 4 == 0), "sustain"))
    t += len(up) * step
    down = up[-2::-1]
    for k, p in enumerate(down):
        ev.append(N(p, t + k * step, step, 80, "legato" if k % 8 else "sustain"))
    t += len(down) * step + 1.2
    # 2. slow melody: the leitmotif at 60 bpm, slurred, long notes with swells
    marks.append((t, "slow melody"))
    for i, (p, sb, lb) in enumerate(LEITMOTIF):
        q = p - 62 + base
        expr = [[0.0, 0.75], [lb * 0.6, 1.0], [lb, 0.8]] if lb >= 1.5 else None
        ev.append(N(q, t + sb, lb, 88, "legato" if i else "sustain", expr=expr))
    t += 12.0 + 1.5
    # 3. fast passage: sixteenths at 132 bpm; four slurred, four short strokes, then a run of strokes
    marks.append((t, "fast"))
    s16 = 60.0 / 132 / 4
    run = [0, 2, 3, 5, 7, 5, 3, 2, 0, 3, 7, 10, 12, 10, 7, 3] * 2
    for k, iv in enumerate(run):
        slurred = (k // 4) % 2 == 0
        art = ("legato" if k % 4 else "sustain") if slurred else "staccato"
        ev.append(N(base + iv, t + k * s16, s16 if slurred else s16 * 0.6, 96, art))
    t += len(run) * s16 + 0.3
    for k in range(16):
        ev.append(N(base + [0, 7, 12, 7][k % 4] + (k // 8) * 2, t + k * s16, s16 * 0.6, 70 + 3 * k, "staccato"))
    t += 16 * s16 + 1.2
    # 4. pizzicato: a broken chord, a walking line, repeated notes
    marks.append((t, "pizzicato"))
    line = [-12, -5, 0, 3, 7, 12, 7, 3, 0, 0, 0, 2, 3, 5, 7, 12]
    for k, iv in enumerate(line):
        ev.append(N(min(base + iv, base + 12), t + k * 0.3, 0.3, 70 + 30 * (k % 4 == 0), "pizzicato"))
    t += len(line) * 0.3 + 2.0
    # 5. the same phrase at pp, mf and ff
    phrase = [(0, 0.6), (3, 0.6), (7, 0.9), (5, 0.3), (3, 0.6), (2, 0.6), (0, 1.2)]
    for name, vel in (("pp", 36), ("mf", 80), ("ff", 120)):
        marks.append((t, name))
        u = t
        for i, (iv, ln) in enumerate(phrase):
            ev.append(N(base + iv, u, ln, vel, "legato" if i else "sustain"))
            u += ln
        t = u + 1.3
    # 6. tremolo with a crescendo, then a held note from nothing to ff and back
    marks.append((t, "tremolo"))
    ev.append(N(base + 7, t, 3.0, 118, "tremolo", expr=[[0.0, 0.25], [2.6, 1.0], [3.0, 1.0]]))
    t += 3.0 + 1.2
    marks.append((t, "swell"))
    ev.append(N(base + 3, t, 6.0, 124, "sustain", expr=[[0.0, 0.1], [3.2, 1.0], [6.0, 0.15]]))
    t += 6.0 + 1.2
    # 7. double stops: sixths and a fifth, slurred
    marks.append((t, "double stops"))
    for i, (lo, hi) in enumerate(((0, 9), (2, 10), (3, 12), (-2, 7), (0, 7))):
        ln = 1.6 if i == 4 else 0.8
        ev.append(N(base + lo, t, ln, 84, "legato" if i else "sustain"))
        ev.append(N(base + hi, t, ln, 84, "legato" if i else "sustain"))
        t += ln
    return ev, marks


def duet() -> tuple[list[N], list[N], list[tuple[float, str]]]:
    """(cello events, viola events, marks): the viola sings the leitmotif over a plucked cello, then the cello
    takes it under the viola's short strokes, and both end on a slurred cadence in sixths."""
    vc: list[N] = []
    va: list[N] = []
    marks = [(0.3, "viola sings")]
    t = 0.3
    beat = 0.75
    for i, (p, sb, lb) in enumerate(LEITMOTIF):
        expr = [[0.0, 0.8], [lb * beat * 0.6, 1.0], [lb * beat, 0.85]] if lb >= 1.5 else None
        va.append(N(p + 12, t + sb * beat, lb * beat, 86, "legato" if i else "sustain", expr=expr))
    bass = [38, 45, 50, 45, 43, 50, 45, 37, 38, 45, 50, 53]
    for k, p in enumerate(bass):
        vc.append(N(p, t + k * beat, beat, 84 if k % 4 == 0 else 70, "pizzicato"))
    t += 12 * beat + 0.6
    marks.append((t, "cello sings"))
    for i, (p, sb, lb) in enumerate(LEITMOTIF):
        expr = [[0.0, 0.8], [lb * beat * 0.6, 1.0], [lb * beat, 0.85]] if lb >= 1.5 else None
        vc.append(N(p - 12, t + sb * beat, lb * beat, 92, "legato" if i else "sustain", expr=expr))
    fig = [62, 65, 69, 65, 62, 65, 70, 65, 62, 67, 70, 67, 64, 67, 69, 61]
    for k in range(32):
        va.append(N(fig[(k // 2) % 16] + (12 if k % 2 else 0), t + k * beat / 4, beat / 4 * 0.6, 62 + 10 * (k % 8 == 0), "staccato"))
    for k, p in enumerate((62, 65, 69, 74)):
        va.append(N(p, t + 8 * beat + k * beat, beat, 70, "legato" if k else "sustain"))
    t += 12 * beat + 0.6
    marks.append((t, "cadence"))
    for i, (lo, hi, ln) in enumerate(((50, 65, 1.5), (52, 67, 1.5), (49, 64, 1.5), (50, 62, 3.5))):
        vc.append(N(lo, t, ln, 80, "legato" if i else "sustain", expr=[[0.0, 0.85], [ln * 0.5, 1.0], [ln, 0.7]]))
        va.append(N(hi + 12 if i < 3 else 65, t, ln, 78, "legato" if i else "sustain",
                    expr=[[0.0, 0.85], [ln * 0.5, 1.0], [ln, 0.7]]))
        t += ln
    return vc, va, marks
