"""Render the viola audition:  python music/instruments/violas/make_audition.py [tag]

core.audition.default_audition (scale, spiccato run, 3-note chord, pp->ff crescendo, the leitmotif legato) plus
the viola's own sections:
  pizzicato     walking D-minor line, mixed velocities
  ostinato      the build: spiccato 8ths doubling a cello-style D3/A3 ostinato, crescendo by velocity
  tremolo       a D minor triad in tremolo swelling pp -> ff -> p (expression curve)
  marcato       accented chord stabs (i - iv - V - i)
  counter-line  a legato counter-melody in the dark middle register (C string / G string)
  long note     a 20 s held D3 (twice the length of the recordings: tests the sustain extension)
Writes audition/violas_<tag>.wav, _dry.wav, .png, .json (tag default: the CURRENT version below).
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SEC_PER_BEAT  # noqa: E402
from core.audition import default_audition, render_audition  # noqa: E402
from core.events import NoteEvent  # noqa: E402

from instrument import Violas  # noqa: E402

CURRENT = "v5"
B = SEC_PER_BEAT


def extra_sections(t: float) -> tuple[list[NoteEvent], list[tuple[float, str]]]:
    ev: list[NoteEvent] = []
    marks: list[tuple[float, str]] = []
    # pizzicato walking line
    marks.append((t, "pizzicato"))
    line = [50, 53, 57, 62, 61, 57, 55, 52, 50, 57, 58, 57, 55, 53, 52, 50]
    for k, p in enumerate(line):
        ev.append(NoteEvent(p, t + k * B / 2, B / 2 * 0.9, 70 + 30 * ((k % 4) == 0) + 3 * (k % 3), "pizzicato"))
    t += len(line) * B / 2 + 1.5
    # the build: spiccato ostinato, 8ths, crescendo by velocity over 4 bars
    marks.append((t, "ostinato"))
    cell = [50, 50, 57, 50, 58, 50, 57, 55]
    n = 32
    for k in range(n):
        ev.append(NoteEvent(cell[k % 8], t + k * B / 2, B / 2 * 0.6, 60 + 60 * k / (n - 1), "staccato"))
    t += n * B / 2 + 1.5
    # tremolo triad, swell pp -> ff -> p
    marks.append((t, "tremolo"))
    for p in (50, 57, 62):
        ev.append(NoteEvent(p, t, 6.0, 120, "tremolo", expr=[[0.0, 0.15], [3.5, 1.0], [6.0, 0.35]]))
    t += 6.0 + 2.0
    # marcato stabs: i - iv - V - i
    marks.append((t, "marcato"))
    for k, chord in enumerate(((50, 57, 62), (55, 58, 62), (52, 57, 61), (50, 57, 62))):
        for p in chord:
            ev.append(NoteEvent(p, t + k * 2 * B, 1.4 * B, 110, "marcato"))
    t += 8 * B + 1.5
    # legato counter-line, dark middle register (C and G strings)
    marks.append((t, "counter-line"))
    cl = [(57, 1.5), (58, 0.5), (57, 1.0), (55, 1.0), (53, 2.0), (52, 1.0), (49, 1.0), (50, 4.0)]
    tt = t
    for p, L in cl:
        ev.append(NoteEvent(p, tt, L * B, 84, "legato"))
        tt += L * B
    t = tt + 2.0
    # long note: 20 s, twice the recordings, with a slow swell in the middle
    marks.append((t, "long 20 s"))
    ev.append(NoteEvent(50, t, 20.0, 100, "sustain", expr=[[0.0, 0.6], [8.0, 0.6], [12.0, 0.9], [16.0, 0.6], [20.0, 0.6]]))
    t += 20.0 + 2.0
    return ev, marks


def main(tag: str = CURRENT) -> dict:
    inst = Violas()
    ev, marks = default_audition(inst, art_short="staccato")
    t_end = max(e.end for e in ev) + 1.5
    ev2, marks2 = extra_sections(t_end)
    meas = render_audition(inst, ev + ev2, marks + marks2, HERE / "audition", tag=tag)
    print({k: meas["dry"][k] for k in ("lufs_integrated", "lufs_momentary_max", "peak_dbfs", "true_peak_dbtp", "centroid_hz")},
          "clicks:", meas["dry"]["clicks"][:5], f"{meas['seconds']:.1f} s")
    return meas


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else CURRENT)
