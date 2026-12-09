"""Render the basses audition:  python music/instruments/basses/make_audition.py [tag]
Writes audition/basses_<tag>.wav (+ _dry.wav, .png, .json). Tag defaults to the current VERSION.

Sections: the standard ones (D harmonic minor scale, spiccato run, 2-note chord, crescendo, legato
leitmotif) plus pizzicato walking line, the intro's tremolo D pedal ppp -> mf, a 20 s non-vibrato D pedal
(sustain extension), the build's 8th-note ostinato (cello figure an octave lower, spiccato) and a climax
(octave D2/D3 ff with marcato-like accents written as sustains at velocity 120-127)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SEC_PER_BEAT
from core.audition import default_audition, render_audition
from core.events import NoteEvent

from instrument import Basses

VERSION = "v4"


def build(inst):
    ev, marks = default_audition(inst, art_short="staccato")
    t = max(e.end for e in ev) + 2.0
    q, e8 = SEC_PER_BEAT, SEC_PER_BEAT / 2
    # pizzicato walking line (D minor), quarter notes
    marks.append((t, "pizzicato"))
    for k, p in enumerate([38, 45, 41, 38, 43, 46, 45, 37, 38, 33, 38, 26 + 12]):
        ev.append(NoteEvent(p, t + k * q, q * 0.9, 100 if k % 4 == 0 else 84, "pizzicato"))
    t += 12 * q + 2.0
    # tremolo D pedal ppp -> mf -> ppp (intro)
    marks.append((t, "tremolo pedal"))
    ev.append(NoteEvent(38, t, 8.0, 80, "tremolo", expr=[[0, 0.2], [5.0, 0.85], [8.0, 0.3]]))
    t += 8.0 + 1.5
    # 20 s non-vibrato D pedal pp with a slow swell (sustain extension)
    marks.append((t, "20 s pedal nv"))
    ev.append(NoteEvent(38, t, 20.0, 64, "sustain", params={"nv": True}, expr=[[0, 0.55], [10, 0.9], [20, 0.6]]))
    t += 20.0 + 1.5
    # build: 8th-note ostinato an octave under the cellos (2 bars, twice)
    marks.append((t, "ostinato"))
    fig = [38, 38, 41, 38, 45, 38, 43, 41]
    for bar in range(4):
        for k, p in enumerate(fig):
            ev.append(NoteEvent(p, t + (bar * 8 + k) * e8, e8 * 0.9, 104 if k % 4 == 0 else 88, "staccato"))
    t += 32 * e8 + 1.5
    # climax: octave D2/D3, ff, re-bowed half notes, then i - iv - V - i roots
    marks.append((t, "climax"))
    for k, (a, b) in enumerate([(38, 50), (38, 50), (43, 55), (45, 57), (38, 50)]):
        L = 2 * q if k < 4 else 4 * q
        ev.append(NoteEvent(a, t, L * 0.97, 122, "sustain"))
        ev.append(NoteEvent(b, t, L * 0.97, 118, "sustain"))
        t += L
    t += 1.0
    return ev, marks


def main():
    tag = sys.argv[1] if len(sys.argv) > 1 else VERSION
    inst = Basses()
    ev, marks = build(inst)
    meas = render_audition(inst, ev, marks, HERE / "audition", tag=tag)
    print(json.dumps({k: meas[k] for k in ("tag", "seconds")}, indent=1))
    print(json.dumps(meas["dry"], indent=1)[:1500])


if __name__ == "__main__":
    main()
