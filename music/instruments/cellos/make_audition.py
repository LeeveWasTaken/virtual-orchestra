"""Render the cellos audition: python music/instruments/cellos/make_audition.py [tag]

Sections: the core.audition default (scale, staccato run, chord, crescendo, leitmotif legato in D3) plus
  * ostinato: the theme's engine, D D D F D D E D in sixteenths (D2 and D3), accents on the beat, a
    crescendo bar, then eighths
  * leitmotif in the singing tenor register (D4, legato, mf -> f with an expression swell)
  * pizzicato walking line, tremolo crescendo (pp -> ff), a 12 s held D2 (sustain extension), a soft chord
Writes audition/cellos_<tag>.wav (+ _dry.wav, .png, .json); the JSON also gets extra measurements.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SEC_PER_BEAT  # noqa: E402
from core.audition import default_audition, render_audition  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.theory import LEITMOTIF  # noqa: E402
from instrument import INSTRUMENTS  # noqa: E402

TAG = sys.argv[1] if len(sys.argv) > 1 else "v1"
FIG = [0, 0, 0, 3, 0, 0, 2, 0]


def extra_sections(t: float) -> tuple[list[NoteEvent], list[tuple[float, str]], float]:
    ev, marks = [], []
    s16, s8 = SEC_PER_BEAT / 4, SEC_PER_BEAT / 2
    # 1) the ostinato: 2 bars D2, 2 bars D3 (16ths), 1 bar crescendo, 1 bar eighths
    marks.append((t, "ostinato 16ths"))
    for bar, base in enumerate((38, 38, 50, 50)):
        for j in range(16):
            vel = 110 if j % 4 == 0 else (92 if j % 2 == 0 else 84)
            ev.append(NoteEvent(base + FIG[j % 8], t + bar * 2.5 + j * s16, s16, vel, "staccato"))
    t += 4 * 2.5
    marks.append((t, "ostinato cresc"))
    for j in range(16):
        ev.append(NoteEvent(38 + FIG[j % 8], t + j * s16, s16, 50 + j * 4.6, "staccato"))
    t += 2.5
    marks.append((t, "ostinato 8ths"))
    for j in range(8):
        ev.append(NoteEvent([38, 38, 41, 38, 40, 38, 37, 38][j], t + j * s8, s8, 104 if j % 2 == 0 else 90, "staccato"))
    t += 2.5 + 1.5
    # 2) leitmotif in the singing tenor register (D4), legato, swelling
    marks.append((t, "leitmotif tenor"))
    for (p, sb, lb) in LEITMOTIF:
        expr = [[0.0, 0.85], [lb * SEC_PER_BEAT, 1.0]] if lb >= 1.5 else None
        ev.append(NoteEvent(p, t + sb * SEC_PER_BEAT, lb * SEC_PER_BEAT, 84 if sb < 4 else 96 if sb < 8 else 88,
                            "legato", expr=expr))
    t += 12 * SEC_PER_BEAT + 2.0
    # 3) pizzicato walking line
    marks.append((t, "pizzicato"))
    for j, p in enumerate([38, 45, 50, 53, 52, 50, 49, 45, 43, 46, 50, 55, 57, 49, 50, 38]):
        ev.append(NoteEvent(p, t + j * s8, s8, 96 if j % 4 == 0 else 80, "pizzicato"))
    t += 16 * s8 + 2.5
    # 4) tremolo crescendo pp -> ff on A2, then D3+F3 tremolo
    marks.append((t, "tremolo cresc"))
    ev.append(NoteEvent(45, t, 5.0, 127, "tremolo", expr=[[0.0, 0.15], [4.5, 1.0], [5.0, 1.0]]))
    t += 5.0 + 1.0
    ev.append(NoteEvent(50, t, 2.5, 100, "tremolo"))
    ev.append(NoteEvent(53, t, 2.5, 100, "tremolo"))
    t += 2.5 + 2.0
    # 5) a 12 s held low D (sustain extension past the recorded length), mf
    marks.append((t, "12 s held D2"))
    ev.append(NoteEvent(38, t, 12.0, 84, "sustain"))
    t += 12.0 + 2.0
    # 6) a soft chord (p), darker
    marks.append((t, "soft chord"))
    for p in (38, 45, 53):
        ev.append(NoteEvent(p, t, 4.0, 40, "sustain"))
    t += 4.0 + 2.5
    return ev, marks, t


def main():
    inst = INSTRUMENTS["cellos"]()
    events, marks = default_audition(inst, art_short="staccato")
    t_end = max(e.end for e in events) + 2.0
    ev2, marks2, _ = extra_sections(t_end)
    meas = render_audition(inst, events + ev2, marks + marks2, HERE / "audition", tag=TAG)
    print(json.dumps({k: meas["dry"][k] for k in ("lufs_integrated", "lufs_momentary_max", "peak_dbfs",
                                                   "true_peak_dbtp", "centroid_hz")}, indent=1))
    print("clicks:", meas["dry"]["clicks"][:10], "seconds:", round(meas["seconds"], 1))


if __name__ == "__main__":
    main()
