"""Render the choir audition: audition/choir_<tag>.wav (+ _dry.wav, .png, .json).

    python music/instruments/choir/make_audition.py            # tag = VERSION below
    python music/instruments/choir/make_audition.py v2         # explicit tag

Content: the core default audition (scale on "aah", D-minor chord, pp->ff crescendo, the leitmotif legato),
then the choir sections: an "ooh" chord swelling from pp (the mysterious intro), an "ooh" -> "aah" vowel
morph on a crescendo, the SATB progression Dm - Bb - Gm - A - Dm slurred in every part, the climax chord in
eight parts (sopranos on A5, ff), and the hummed resolution.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core.audition import default_audition, render_audition  # noqa: E402
from core.events import NoteEvent  # noqa: E402

from instrument import Choir  # noqa: E402

VERSION = "v4"


def choir_sections(t: float) -> tuple[list[NoteEvent], list[tuple[float, str]], float]:
    ev: list[NoteEvent] = []
    marks: list[tuple[float, str]] = []
    satb = ("S", "A", "T", "B")

    # 1) intro: "ooh", Dm, pp swelling to mp and back
    marks.append((t, "ooh pp swell"))
    for part, p in zip(satb, (69, 65, 62, 50)):
        ev.append(NoteEvent(p, t, 5.0, 64, "ooh", params={"part": part},
                            expr=[[0.0, 0.35], [2.5, 0.9], [5.0, 0.55]]))
    t += 5.0 + 1.5

    # 2) vowel morph ooh -> aah on a crescendo (the intro opening into the theme)
    marks.append((t, "ooh->aah morph"))
    for part, p in zip(satb, (74, 65, 57, 50)):
        ev.append(NoteEvent(p, t, 5.0, 110, "aah", params={"part": part, "vowel": [[0.0, "u"], [1.5, "u"], [3.5, "a"]]},
                            expr=[[0.0, 0.35], [4.5, 1.0], [5.0, 1.0]]))
    t += 5.0 + 1.5

    # 3) SATB progression Dm - Bb - Gm - A - Dm, one bar each, every part slurred (common tones held)
    marks.append((t, "Dm Bb Gm A Dm"))
    voicing = {"S": (74, 74, 74, 73, 74), "A": (65, 65, 67, 64, 65), "T": (57, 58, 58, 57, 57), "B": (50, 46, 43, 45, 50)}
    vel = (72, 82, 92, 108, 84)
    bar = 2.5
    for part, ps in voicing.items():
        for k, p in enumerate(ps):
            ev.append(NoteEvent(p, t + k * bar, bar, vel[k], "aah", params={"part": part, "legato": True}))
    t += 5 * bar + 2.0

    # 4) the climax: Dm in eight parts, sopranos on A5, ff swell
    marks.append((t, "climax 8 parts ff"))
    eight = (("S", 81), ("S", 77), ("A", 74), ("A", 69), ("T", 65), ("T", 62), ("B", 57), ("B", 50))
    for part, p in eight:
        ev.append(NoteEvent(p, t, 5.0, 124, "aah", params={"part": part}, expr=[[0.0, 0.6], [3.0, 1.0], [5.0, 1.0]]))
    t += 5.0 + 2.0

    # 5) the hummed resolution
    marks.append((t, "mmm resolution"))
    for part, p in zip(satb, (69, 65, 57, 50)):
        ev.append(NoteEvent(p, t, 6.0, 60, "mmm", params={"part": part}, expr=[[0.0, 0.7], [3.0, 1.0], [6.0, 0.6]]))
    t += 6.0
    return ev, marks, t


def main():
    tag = sys.argv[1] if len(sys.argv) > 1 else VERSION
    inst = Choir()
    ev, marks = default_audition(inst, art_sustain="aah", art_legato="legato")
    t = max(e.end for e in ev) + 2.0
    ev2, marks2, _ = choir_sections(t)
    meas = render_audition(inst, ev + ev2, marks + marks2, HERE / "audition", tag=tag)
    d = meas["dry"]
    print(f"choir_{tag}: {meas['seconds']:.1f} s, LUFS-I {d['lufs_integrated']:.1f}, M-max {d['lufs_momentary_max']:.1f}, "
          f"peak {d['peak_dbfs']:.1f} dBFS, TP {d['true_peak_dbtp']:.1f}, clicks {len(d['clicks'])}, wet trim {meas['wet_trim_db']:.1f} dB")


if __name__ == "__main__":
    main()
