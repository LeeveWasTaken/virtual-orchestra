"""Render the current auditions of the ukulele_banjo folder.

    python music/instruments/ukulele_banjo/make_audition.py              # both
    python music/instruments/ukulele_banjo/make_audition.py banjo        # one

Writes audition/<id>_v<N>.wav (+ _dry.wav, .png, .json) via core.audition.render_audition. N is the current
version of that instrument (VERSIONS below; bump it when the instrument changes, keep older PNG/JSON).

Content of each audition: a scale (every note stopped by the next on its string), an arpeggio left to ring,
strummed chords down and up (and one slow strum), a picked pattern, the same phrase at three dynamics, the damped
stroke, repeated notes; the ukulele adds chuck and tap. The banjo has a second, shorter audition
(audition/banjo_v<N>_open_g.*): the same recordings laid out as a five-string in open G, with its rolls at 132
and 184 (one part has one tuning, so it cannot be mixed into the first).
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core.audition import render_audition
from core.events import NoteEvent

N = NoteEvent
VERSIONS = {"ukulele": 1, "banjo": 1}


def _scale(ev, marks, t, notes, step, label, vel=88, **params):
    marks.append((t, label))
    for k, p in enumerate(notes):
        ev.append(N(p, t + k * step, step, vel + (6 if k % 4 == 0 else 0), "sustain", params=dict(params)))
    return t + len(notes) * step + 1.2


def _strums(ev, marks, t, chords, step, label, pattern, vel=88, **params):
    """pattern: one letter per step: d = down, u = up, - = nothing, x = chuck (ukulele)."""
    marks.append((t, label))
    k = 0
    for ch in chords:
        for c in pattern:
            if c == "x":
                ev.append(N(60, t + k * step, 0.15, vel, "chuck"))
            elif c in "du":
                for p in ch:
                    ev.append(N(p, t + k * step, step, vel + (8 if c == "d" else -6), "sustain",
                                params={"strum": "down" if c == "d" else "up", **params}))
            k += 1
    return t + k * step + 1.2


def _phrase(ev, t, notes, step, vel, art="sustain", **params):
    for k, (p, n) in enumerate(notes):
        ev.append(N(p, t, n * step, vel, art, params=dict(params)))
        t += n * step
    return t


def ukulele_audition():
    ev, marks = [], []
    t = 0.3
    up = [60, 62, 64, 65, 67, 69, 71, 72, 74, 76, 77, 79, 81, 83, 84]
    t = _scale(ev, marks, t, up + up[-2::-1], 0.22, "scale C4-C6 (each note stopped by the next on its string)")
    t = _scale(ev, marks, t, [60, 64, 67, 72, 76, 79, 84], 0.3, "arpeggio, let ring", let_ring=True)
    t += 1.0
    C, Am, F, G7 = [67, 60, 64, 72], [69, 60, 64, 69], [69, 60, 65, 69], [67, 62, 65, 71]
    t = _strums(ev, marks, t, [C, Am, F, G7], 0.25, "strums: down down-up -up down-up (C Am F G7)", "d-du-udu")
    marks.append((t, "one slow strum down, one up (40 ms a string)"))
    for k, d in enumerate(("down", "up")):
        for p in C:
            ev.append(N(p, t + 1.4 * k, 1.3, 92, "sustain", params={"strum": d, "strum_ms": 40}))
    t += 2.8 + 0.8
    t = _strums(ev, marks, t, [C, Am, F, G7], 0.25, "strums with the chuck on 2 and 4", "d-x-d-xu")
    marks.append((t, "picked pattern (thumb 4-3, fingers 2-1), let ring"))
    for b, ch in enumerate([C, Am, F, G7] * 2):
        g, c3, e2, a1 = ch
        for k, p in enumerate([c3, e2, g, a1, e2, g, c3, a1]):
            ev.append(N(p, t + (8 * b + k) * 0.16, 0.16, 84 + (8 if k % 4 == 0 else 0), "sustain", params={"let_ring": True}))
    t += 64 * 0.16 + 1.5
    melody = [(72, 2), (76, 1), (79, 1), (81, 2), (79, 2), (77, 1), (76, 1), (74, 2), (72, 4)]
    for vel, name in ((36, "p"), (76, "mf"), (118, "ff")):
        marks.append((t, f"the same phrase, velocity {vel} ({name})"))
        t = _phrase(ev, t, melody, 0.2, vel) + 0.9
    marks.append((t, "the same phrase, damped (staccato)"))
    t = _phrase(ev, t, melody, 0.2, 92, "staccato") + 0.9
    marks.append((t, "one note eight times, rising velocity"))
    for k in range(8):
        ev.append(N(69, t + k * 0.3, 0.28, 30 + 13 * k, "sustain"))
    t += 8 * 0.3 + 1.0
    marks.append((t, "tap, chuck (four each, rising)"))
    for k in range(4):
        ev.append(N(60, t + k * 0.3, 0.2, 50 + 22 * k, "tap"))
        ev.append(N(60, t + 1.4 + k * 0.3, 0.2, 50 + 22 * k, "chuck"))
    t += 2.8 + 0.5
    marks.append((t, "last chord, let ring"))
    for p in [67, 60, 64, 72]:
        ev.append(N(p, t, 3.0, 84, "sustain", params={"strum": "down", "strum_ms": 25, "let_ring": True}))
    return ev, marks


def _roll(ev, t, bars, step, **params):
    k = 0
    for a, b, c, d in bars:
        for p in [b, c, d, b, c, a, d, c]:
            ev.append(N(p, t + k * step, step, 86 + (8 if k % 8 == 0 else 0), "sustain", params={"let_ring": True, **params}))
            k += 1
    return t + k * step + 1.2


def banjo_audition():
    """The instrument as it was recorded: six strings in guitar tuning, the whole range."""
    ev, marks = [], []
    t = 0.3
    up = [40, 42, 43, 45, 47, 48, 50, 52, 54, 55, 57, 59, 60, 62, 64, 66, 67, 69, 71, 72, 74]
    t = _scale(ev, marks, t, up + up[-2::-1], 0.18, "scale E2-D5 (each note stopped by the next on its string)")
    t = _scale(ev, marks, t, [43, 50, 55, 59, 62, 67, 71, 74], 0.3, "arpeggio, let ring", let_ring=True)
    G, C, D7, Em = [43, 47, 50, 55, 59, 67], [48, 52, 55, 60, 64], [50, 57, 60, 66], [40, 47, 52, 55, 59, 64]
    t = _strums(ev, marks, t, [G, C, D7, G], 0.25, "strums: down down-up -up down-up (G C D7 G)", "d-du-udu")
    marks.append((t, "one slow strum down, one up (35 ms a string)"))
    for k, d in enumerate(("down", "up")):
        for p in Em:
            ev.append(N(p, t + 1.3 * k, 1.2, 92, "sustain", params={"strum": d, "strum_ms": 35}))
    t += 2.6 + 0.8
    marks.append((t, "picked pattern over strings 4-3-2-1, sixteenths at 132, let ring (G C D7 G)"))
    bars = [(50, 55, 59, 67), (48, 55, 60, 64), (50, 57, 60, 66), (50, 55, 59, 67)] * 2
    t = _roll(ev, t, bars, 60.0 / 132 / 4)
    melody = [(62, 2), (64, 1), (67, 1), (69, 2), (67, 2), (64, 1), (62, 1), (59, 2), (55, 4)]
    for vel, name in ((36, "p"), (76, "mf"), (118, "ff")):
        marks.append((t, f"the same phrase, velocity {vel} ({name})"))
        t = _phrase(ev, t, melody, 0.18, vel) + 0.8
    marks.append((t, "the same phrase, damped (staccato)"))
    t = _phrase(ev, t, melody, 0.18, 92, "staccato") + 0.8
    marks.append((t, "one note eight times, rising velocity"))
    for k in range(8):
        ev.append(N(58, t + k * 0.28, 0.26, 30 + 13 * k, "sustain"))
    t += 8 * 0.28 + 1.0
    marks.append((t, "last chord, let ring"))
    for p in G:
        ev.append(N(p, t, 2.0, 88, "sustain", params={"strum": "down", "strum_ms": 20, "let_ring": True}))
    return ev, marks


def banjo_open_g_audition():
    """The same recordings laid out as a five-string banjo (params.tuning = open_g): g4 D3 G3 B3 D4."""
    ev, marks = [], []
    og = {"tuning": "open_g"}
    t = 0.3
    up = [50, 52, 54, 55, 57, 59, 60, 62, 64, 66, 67, 69, 71, 72, 74]
    t = _scale(ev, marks, t, up + up[-2::-1], 0.2, "scale D3-D5, G major", **og)
    G, C, D7 = [67, 50, 55, 59, 62], [67, 52, 55, 60, 64], [50, 57, 60, 66]
    t = _strums(ev, marks, t, [G, C, D7, G], 0.25, "strums: down down-up -up down-up (G C D7 G)", "d-du-udu", **og)
    bars = [(62, 55, 59, 67), (64, 55, 60, 67), (62, 54, 57, 67), (62, 55, 59, 67)] * 2
    marks.append((t, "forward roll 3-2-5 / 3-2-1-5, sixteenths at 132, let ring"))
    t = _roll(ev, t, bars, 60.0 / 132 / 4, **og)
    marks.append((t, "the same roll at 184"))
    t = _roll(ev, t, bars, 60.0 / 184 / 4, **og)
    marks.append((t, "the same roll at 132, soft (velocity 40)"))
    k0 = len(ev)
    t = _roll(ev, t, bars, 60.0 / 132 / 4, **og)
    for e in ev[k0:]:
        e.velocity = 40 + (6 if e.velocity > 90 else 0)
    marks.append((t, "last chord, let ring"))
    for p in G:
        ev.append(N(p, t, 2.0, 88, "sustain", params={"strum": "down", "strum_ms": 20, "let_ring": True, **og}))
    return ev, marks


AUDITIONS = {"ukulele": [("", ukulele_audition)], "banjo": [("", banjo_audition), ("_open_g", banjo_open_g_audition)]}


def build(inst_id: str, which: int = 0):
    import instrument as ub
    inst = ub.INSTRUMENTS[inst_id]()
    suffix, fn = AUDITIONS[inst_id][which]
    ev, marks = fn()
    return inst, ev, marks, suffix


def main(ids):
    for i in ids:
        for which in range(len(AUDITIONS[i])):
            inst, ev, marks, suffix = build(i, which)
            meas = render_audition(inst, ev, marks, HERE / "audition", tag=f"v{VERSIONS[i]}{suffix}")
            d = meas["dry"]
            print(f"{i} v{VERSIONS[i]}{suffix}: {meas['seconds']:.1f}s  LUFS-I {d['lufs_integrated']:.1f}  M-max {d['lufs_momentary_max']:.1f}"
                  f"  peak {d['peak_dbfs']:.1f}  TP {d['true_peak_dbtp']:.1f}  centroid {d['centroid_hz']:.0f}  clicks {len(d['clicks'])}"
                  f"  output limiter {inst.last_gr_db:.2f} dB  pluck ceiling {inst.last_ceiling_db:.2f} dB")


if __name__ == "__main__":
    main(sys.argv[1:] or list(VERSIONS))
