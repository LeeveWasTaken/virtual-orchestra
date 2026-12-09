"""Render the violins audition: audition/violins_<tag>.wav (+ _dry.wav, .png, .json).

    python music/instruments/violins/make_audition.py          # current version tag
    python music/instruments/violins/make_audition.py v7       # explicit tag

Sections: the standard core.audition content (scale, spiccato run, chord, crescendo, legato leitmotif), then
the theme's use cases: a mysterious low tremolo intro, a fast spiccato build figure, pizzicato, marcato
accents, the leitmotif in octaves (divisi legato) at the climax, a soaring high counter-melody, and a 24 s
held note with a swell (sustain extension).
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from core import SEC_PER_BEAT  # noqa: E402
from core.audition import default_audition, render_audition  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.registry import create  # noqa: E402
from core.theory import LEITMOTIF  # noqa: E402

VERSION = "v4"
B = SEC_PER_BEAT


def extra_sections(t: float) -> tuple[list[NoteEvent], list[tuple[float, str]], float]:
    ev: list[NoteEvent] = []
    marks: list[tuple[float, str]] = []
    # 1) tremolo intro: D minor, low and soft, swelling and fading (2 bars), then a legato tremolo line
    marks.append((t, "tremolo intro"))
    sw = [[0.0, 0.25], [3.0, 0.75], [5.0, 0.35]]
    for p in (57, 62, 65):
        ev.append(NoteEvent(p, t, 5.0, 70, "tremolo", expr=sw))
    t += 5.0 + 0.5
    line = [(62, 2), (65, 2), (64, 2), (61, 2)]
    tt = t
    for k, (p, nb) in enumerate(line):
        ev.append(NoteEvent(p, tt, nb * B, 64, "tremolo", params={"legato": k > 0}))
        tt += nb * B
    t = tt + 1.5
    # 2) spiccato build: 16ths at 96 bpm, D minor figure, rising velocity
    marks.append((t, "spiccato build"))
    fig = [62, 65, 69, 65, 62, 65, 69, 74, 70, 69, 67, 65, 64, 65, 67, 69]
    for r in range(3):
        for k, p in enumerate(fig):
            ev.append(NoteEvent(p + (12 if r == 2 else 0), t + (r * 16 + k) * B / 4, B / 4 * 0.9,
                                70 + 12 * r + (10 if k % 4 == 0 else 0), "staccato"))
    t += 3 * 16 * B / 4 + 1.5
    # 3) pizzicato: arpeggio i - iv - V
    marks.append((t, "pizzicato"))
    for k, p in enumerate([62, 65, 69, 74, 67, 70, 74, 79, 69, 73, 76, 81, 74]):
        ev.append(NoteEvent(p, t + k * B / 2, B / 2, 80 + (12 if k % 4 == 0 else 0), "pizzicato"))
    t += 13 * B / 2 + 2.0
    # 4) marcato accents: dotted rhythm hits
    marks.append((t, "marcato"))
    for k, (p, sb, lb) in enumerate([(74, 0, 1.5), (74, 1.5, 0.5), (77, 2, 1.0), (76, 3, 1.0), (74, 4, 2.0)]):
        ev.append(NoteEvent(p, t + sb * B, lb * B * 0.95, 110, "marcato"))
    t += 6 * B + 1.5
    # 5) the leitmotif in octaves (divisi legato): D4/D5 ... forte
    marks.append((t, "leitmotif octaves"))
    for k, (p, sb, lb) in enumerate(LEITMOTIF):
        for o in (0, 12):
            ev.append(NoteEvent(p + o, t + sb * B, lb * B, 108, "legato" if k > 0 else "sustain"))
    t += 12 * B + 1.5
    # 6) soaring counter-melody, high register, expressive legato with a swell
    marks.append((t, "counter-melody"))
    cm = [(81, 0, 2), (86, 2, 1), (88, 3, 1), (89, 4, 3), (88, 7, 0.5), (86, 7.5, 0.5), (85, 8, 2), (81, 10, 2),
          (82, 12, 1.5), (81, 13.5, 0.5), (79, 14, 1), (77, 15, 1), (76, 16, 4)]
    for k, (p, sb, lb) in enumerate(cm):
        ev.append(NoteEvent(p, t + sb * B, lb * B, 96, "legato" if k > 0 else "sustain",
                            expr=[[0.0, 0.85], [lb * B, 1.0]]))
    t += 20 * B + 1.5
    # 7) long held note (sustain extension): 24 s on A4, p -> mf -> p
    marks.append((t, "24 s hold"))
    ev.append(NoteEvent(69, t, 24.0, 90, "sustain", expr=[[0.0, 0.6], [12.0, 0.95], [24.0, 0.6]]))
    t += 24.0 + 1.0
    return ev, marks, t


def build(inst) -> tuple[list[NoteEvent], list[tuple[float, str]]]:
    ev, marks = default_audition(inst, art_short="staccato")
    t = max(e.end for e in ev) + 2.0
    ev2, marks2, _ = extra_sections(t)
    return ev + ev2, marks + marks2


def main(tag: str = VERSION) -> dict:
    inst = create("violins")
    ev, marks = build(inst)
    meas = render_audition(inst, ev, marks, HERE / "audition", tag=tag)
    print(f"{tag}: {meas['seconds']:.1f} s, LUFS-I {meas['dry']['lufs_integrated']:.1f}, peak {meas['dry']['peak_dbfs']:.1f} dBFS, "
          f"clicks {len(meas['dry']['clicks'])}")
    return meas


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else VERSION)
