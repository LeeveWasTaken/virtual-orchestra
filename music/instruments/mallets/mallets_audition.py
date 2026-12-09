"""Audition content of the mallets folder (CONTRACT section 7): scale, chord, crescendo (rising strokes and a
crescendo roll), the leitmotif; plus what each instrument has of its own (mallets, motor, bowing).
steel_pan, hand_chimes and wine_glasses: a scale, three dynamics, chords, a crescendo and the tune (the leitmotif)."""
from __future__ import annotations

import numpy as np

from core import SEC_PER_BEAT
from core.events import NoteEvent
from core.theory import D_HARMONIC_MINOR, LEITMOTIF, leitmotif_in_range, scale_notes

N = NoteEvent
STEP = SEC_PER_BEAT / 2           # eighths at 96 bpm


def _scale(ev, marks, t, base, art, label, params=None, vel=(84, 10)):
    marks.append((t, label))
    notes = scale_notes(base, base + 12, D_HARMONIC_MINOR)
    seq = notes + notes[-2::-1]
    for k, p in enumerate(seq):
        ev.append(N(p, t + k * STEP, STEP * 0.95, vel[0] + vel[1] * np.sin(k / 3), art, params=dict(params or {})))
    return t + len(seq) * STEP + 1.2


def _leitmotif(ev, marks, t, sh, art, label, last_art=None, params=None, last_params=None):
    marks.append((t, label))
    for i, (p, sb, lb) in enumerate(LEITMOTIF):
        last = i == len(LEITMOTIF) - 1
        a = (last_art or art) if last else art
        prm = dict(last_params or params or {}) if last else dict(params or {})
        expr = [[0.0, 0.35], [lb * SEC_PER_BEAT * 0.8, 1.0]] if (last and a == "roll") else None
        ev.append(N(p + sh, t + sb * SEC_PER_BEAT, lb * SEC_PER_BEAT, 92 if sb < 4 else 84, a, expr=expr, params=prm))
    return t + 12 * SEC_PER_BEAT + 1.5


def struck_audition(inst, mallets=None):
    """Xylophone and marimba: scale (each mallet), chord, rising strokes, crescendo roll, leitmotif (rolled landing)."""
    lo, hi = inst.ranges["hit"]
    sh = leitmotif_in_range(int(lo), int(hi))
    base = 62 + sh
    ev, marks = [], []
    t = 0.3
    for m in (mallets or [inst.DEFAULT_MALLET]):
        t = _scale(ev, marks, t, base, "hit", f"scale {m}" if mallets else "scale", params={"mallet": m})
    marks.append((t, "chord"))
    for p in (base - 12, base - 5, base, base + 3):
        if lo <= p <= hi:
            ev.append(N(p, t, 2.0, 88, "hit"))
    t += 3.0
    marks.append((t, "crescendo strokes"))
    p = base + 7
    for k in range(12):
        ev.append(N(p, t + k * 0.32, 0.3, 15 + k * 10, "hit"))
    t += 12 * 0.32 + 1.5
    marks.append((t, "crescendo roll"))
    ev.append(N(base, t, 4.5, 120, "roll", expr=[[0.0, 0.12], [4.0, 1.0], [4.5, 1.0]]))
    t += 4.5 + 2.0
    t = _leitmotif(ev, marks, t, sh, "hit", "leitmotif", last_art="roll")
    return ev, marks


def vibraphone_audition(inst):
    ev, marks = [], []
    sh = leitmotif_in_range(*(int(v) for v in inst.ranges["sustain"]))
    base = 62 + sh
    t = 0.3
    t = _scale(ev, marks, t, base, "sustain", "scale soft", params={"mallet": "soft"})
    t = _scale(ev, marks, t, base, "sustain", "scale hard", params={"mallet": "hard"})
    marks.append((t, "chord (pedal)"))
    for p in (base - 5, base, base + 3, base + 7, base + 12):
        ev.append(N(p, t, 3.0, 80, "sustain"))
    t += 4.0
    marks.append((t, "rising strokes (let ring)"))
    for k in range(10):
        ev.append(N(base + 7, t + k * 0.45, 0.4, 20 + k * 11, "sustain"))
    t += 10 * 0.45 + 1.5
    marks.append((t, "motor 4.5 Hz chord"))
    for p in (base - 5, base, base + 3, base + 8):
        ev.append(N(p, t, 4.5, 84, "hit", params={"motor": 4.5}))
    t += 4.5 + 1.0
    marks.append((t, "bowed swells"))
    for k, p in enumerate((base, base + 7)):
        ev.append(N(p, t + 0.5 * k, 5.0, 110, "bowed", expr=[[0.0, 0.25], [3.5, 1.0], [5.0, 0.6]]))
    t += 6.5
    t = _leitmotif(ev, marks, t, sh, "sustain", "leitmotif (motor)", params={"motor": 3.5})
    t = _leitmotif(ev, marks, t, sh, "bowed", "leitmotif bowed")
    return ev, marks


# ------------------------------------------------------------------------------------------ the three new ids
def _three_dynamics(ev, marks, t, base, art, gap, dur, vels=(40, 80, 120)):
    """The same four notes soft, medium and loud."""
    for v, name in zip(vels, ("p", "mf", "ff")):
        marks.append((t, name))
        for k, p in enumerate((base, base + 3, base + 7, base + 12)):
            ev.append(N(p, t + k * gap, dur, v, art))
        t += 4 * gap + 0.9
    return t + 0.6


def pan_audition(inst):
    """Steel pan: scale, three dynamics, double stops (struck, strummed, rolled), rising strokes and a
    crescendo roll, the leitmotif with its long notes rolled."""
    lo, hi = (int(v) for v in inst.ranges["hit"])
    sh = leitmotif_in_range(lo, hi)
    base = 62 + sh
    if base + 12 > hi:
        base -= 12
    ev, marks = [], []
    t = _scale(ev, marks, 0.3, base, "hit", "scale")
    t = _three_dynamics(ev, marks, t, base, "hit", STEP, STEP * 0.9)
    marks.append((t, "double stops"))
    for k, (a, b) in enumerate(((base, base + 3), (base + 2, base + 5), (base + 3, base + 7), (base, base + 8))):
        ev += [N(a, t + k * 0.5, 0.45, 88, "hit"), N(b, t + k * 0.5, 0.45, 88, "hit")]
    t += 4 * 0.5 + 0.6
    marks.append((t, "strummed"))
    for k, p in enumerate((base - 2, base + 3, base + 7, base + 12, base + 7, base + 3)):
        if lo <= p <= hi:
            ev.append(N(p, t + k * 0.11, 0.1, 84, "hit"))
    t += 6 * 0.11 + 1.4
    marks.append((t, "rolled thirds"))
    for k, (a, b) in enumerate(((base, base + 3), (base + 2, base + 5), (base + 3, base + 7))):
        ev += [N(a, t + k * 1.5, 1.45, 76, "roll"), N(b, t + k * 1.5, 1.45, 76, "roll")]
    t += 3 * 1.5 + 1.6
    marks.append((t, "crescendo strokes"))
    for k in range(12):
        ev.append(N(base + 7, t + k * 0.32, 0.3, 15 + k * 10, "hit"))
    t += 12 * 0.32 + 1.3
    marks.append((t, "crescendo roll"))
    ev.append(N(base + 5, t, 4.5, 120, "roll", expr=[[0.0, 0.12], [4.0, 1.0], [4.5, 1.0]]))
    t += 4.5 + 1.8
    marks.append((t, "leitmotif"))
    for (p, sb, lb) in LEITMOTIF:
        art = "roll" if lb >= 1.5 else "hit"
        expr = [[0.0, 0.7], [lb * SEC_PER_BEAT * 0.5, 1.0], [lb * SEC_PER_BEAT, 0.6]] if art == "roll" else None
        ev.append(N(p + sh, t + sb * SEC_PER_BEAT, lb * SEC_PER_BEAT * 0.97, 90 if sb < 4 else 82, art, expr=expr))
    return ev, marks


def chimes_audition(inst):
    """Hand chimes: scale (each note damped), three dynamics, chords (let ring, rung upwards, damped), rising
    strokes on one chime, the leitmotif (damped, the last note left to ring)."""
    lo, hi = (int(v) for v in inst.ranges["hit"])
    sh = leitmotif_in_range(lo + 5, hi - 12)
    base = 62 + sh
    ev, marks = [], []
    t = _scale(ev, marks, 0.3, base, "sustain", "scale (damped)")
    t = _three_dynamics(ev, marks, t, base, "sustain", 0.4, 0.38)
    marks.append((t, "chord, let ring"))
    for p in (base - 5, base, base + 3, base + 7, base + 12):
        ev.append(N(p, t, 3.0, 84, "hit"))
    t += 5.5
    marks.append((t, "rung upwards"))
    for k, p in enumerate((base - 12, base - 5, base, base + 3, base + 7, base + 12, base + 15, base + 19)):
        if lo <= p <= hi:
            ev.append(N(p, t + k * 0.22, 0.2, 80, "hit"))
    t += 8 * 0.22 + 5.0
    marks.append((t, "chord, damped"))
    for p in (base - 5, base, base + 3, base + 8):
        ev.append(N(p, t, 1.6, 92, "sustain"))
    t += 1.6 + 1.2
    marks.append((t, "crescendo strokes"))
    for k in range(10):
        ev.append(N(base + 7, t + k * 0.45, 0.4, 20 + k * 11, "hit"))
    t += 10 * 0.45 + 2.5
    marks.append((t, "leitmotif"))
    for i, (p, sb, lb) in enumerate(LEITMOTIF):
        last = i == len(LEITMOTIF) - 1
        ev.append(N(p + sh, t + sb * SEC_PER_BEAT, lb * SEC_PER_BEAT * 0.98, 92 if sb < 4 else 84, "hit" if last else "sustain"))
    return ev, marks


def glass_audition(inst):
    """Wine glasses: scale (quarter notes: a glass needs time to sing), three dynamics on one held note, chords,
    a swell, the wavering at 0 / default / 1, the leitmotif."""
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    sh = leitmotif_in_range(lo, hi)
    base = 62 + sh
    ev, marks = [], []
    t = 0.3
    marks.append((t, "scale"))
    notes = scale_notes(base, base + 12, D_HARMONIC_MINOR)
    seq = notes + notes[-2::-1]
    for k, p in enumerate(seq):
        ev.append(N(p, t + k * SEC_PER_BEAT, SEC_PER_BEAT * 0.95, 84 + 10 * np.sin(k / 3), "sustain"))
    t += len(seq) * SEC_PER_BEAT + 2.5
    for v, name in zip((35, 80, 120), ("p", "mf", "ff")):
        marks.append((t, name))
        ev.append(N(base + 3, t, 2.5, v, "sustain"))
        t += 2.5 + 2.0
    marks.append((t, "chords"))
    for p in (base, base + 3, base + 7):
        ev.append(N(p, t, 4.0, 78, "sustain"))
    t += 4.0 + 1.5
    for p in (base - 2, base + 2, base + 5, base + 10):
        if lo <= p <= hi:
            ev.append(N(p, t, 4.0, 78, "sustain"))
    t += 4.0 + 3.0
    marks.append((t, "swell"))
    ev.append(N(base + 7, t, 7.0, 125, "sustain", expr=[[0.0, 0.12], [5.0, 1.0], [7.0, 0.5]]))
    t += 7.0 + 3.0
    for w, name in ((0.0, "waver 0"), (None, "default"), (1.0, "waver 1")):
        marks.append((t, name))
        ev.append(N(base + 5, t, 4.0, 90, "sustain", params={} if w is None else {"waver": w}))
        t += 4.0 + 2.5
    marks.append((t, "leitmotif"))
    for (p, sb, lb) in LEITMOTIF:
        ev.append(N(p + sh, t + sb * SEC_PER_BEAT, lb * SEC_PER_BEAT, 92 if sb < 4 else 84, "sustain"))
    return ev, marks
