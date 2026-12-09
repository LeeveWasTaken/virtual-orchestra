"""Render the harp audition (CONTRACT 7): audition/harp_<VERSION>.wav (+ _dry.wav, .png, .json).

    python music/instruments/harp/make_audition.py [tag]

Sections: the standard four (scale, chord, crescendo as rising-velocity plucks, the leitmotif), then the harp's
own material for the theme: an etouffe bass line, 32nd-note "glissando" runs, rippling 16th-note arpeggios
(i - iv - V - i, strings left ringing), repeated notes, harmonics doubling the leitmotif head (the bells'
shimmer), and the low strings left to ring.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np

from core import SEC_PER_BEAT as B
from core.audition import render_audition
from core.events import NoteEvent
from core.theory import D_HARMONIC_MINOR, LEITMOTIF, scale_notes

from instrument import Harp

VERSION = "v3"


def build(h: Harp) -> tuple[list[NoteEvent], list[tuple[float, str]]]:
    ev: list[NoteEvent] = []
    marks: list[tuple[float, str]] = []
    t = 0.3
    # 1) scale: D harmonic minor D4..D5 and back, eighths, each damped at its written end
    marks.append((t, "scale"))
    notes = scale_notes(62, 74, D_HARMONIC_MINOR)
    seq = notes + notes[-2::-1]
    for k, p in enumerate(seq):
        ev.append(NoteEvent(p, t + k * B / 2, B / 2 * 0.95, 84 + 10 * np.sin(k / 3)))
    t += len(seq) * B / 2 + 1.5
    # 2) chord: D minor, 8 strings (mf: 8 plucks at the -20 LUFS reference would peak near 0 dBFS, see README), ring 3 s
    marks.append((t, "chord"))
    for p in (38, 50, 57, 62, 65, 69, 74, 77):
        ev.append(NoteEvent(p, t, 3.0, 80))
    t += 3.0 + 1.5
    # 3) crescendo: repeated A4 plucks, velocity 15 -> 125
    marks.append((t, "crescendo"))
    for k in range(12):
        ev.append(NoteEvent(69, t + k * 0.32, 0.3, 15 + k * 10))
    t += 12 * 0.32 + 1.5
    # 4) the leitmotif, D4, strings ring for their written value (+ the natural damping)
    marks.append((t, "leitmotif"))
    for (p, sb, lb) in LEITMOTIF:
        ev.append(NoteEvent(p, t + sb * B, lb * B, 92 if sb < 4 else 84))
    t += 12 * B + 1.0
    # 5) etouffe bass line (D minor walk), 8ths
    marks.append((t, "etouffe"))
    for k, p in enumerate([38, 45, 50, 45, 43, 50, 55, 50, 45, 52, 57, 49, 50, 45, 38, 38]):
        ev.append(NoteEvent(p, t + k * B / 2, B / 2, 96 if k % 4 == 0 else 82, "staccato"))
    t += 16 * B / 2 + 1.0
    # 6) "glissando" runs: 32nds up three octaves of D harmonic minor and down, strings ring ~0.6 s
    marks.append((t, "runs 32nd"))
    sc = scale_notes(50, 86, D_HARMONIC_MINOR)
    run = sc + sc[-2::-1]
    for k, p in enumerate(run):
        ev.append(NoteEvent(p, t + k * B / 8, 0.6, 88 + 8 * np.sin(k / 5)))
    t += len(run) * B / 8 + 1.5
    # 7) rippling arpeggios, 16ths, each string left ringing for 2 beats: Dm | Gm | A | Dm
    marks.append((t, "arpeggios"))
    chords = [[38, 45, 50, 53, 57, 62, 65, 69, 74, 69, 65, 62, 57, 53, 50, 45],
              [43, 50, 55, 58, 62, 67, 70, 74, 79, 74, 70, 67, 62, 58, 55, 50],
              [45, 52, 57, 61, 64, 69, 73, 76, 81, 76, 73, 69, 64, 61, 57, 52],
              [38, 45, 50, 53, 57, 62, 65, 69, 74, 77, 81, 86, 0, 0, 0, 0]]
    k = 0
    for bar, ch in enumerate(chords):
        for i, p in enumerate(ch):
            if p:
                dur = 2 * B - 0.01 if not (bar == 3 and i >= 8) else 3.0
                ev.append(NoteEvent(p, t + (bar * 16 + i) * B / 4, dur, 80 + 12 * np.sin(k / 4)))
            k += 1
    t += 4 * 4 * B + 2.5
    # 8) repeated notes: A4 16ths, crescendo then diminuendo (the re-plucked string chokes itself)
    marks.append((t, "repeats"))
    for k in range(24):
        ev.append(NoteEvent(69, t + k * B / 4, B / 4 * 1.5, 60 + 40 * np.sin(np.pi * k / 23)))
    t += 24 * B / 4 + 1.5
    # 9) harmonics doubling the leitmotif head an octave up (D5 A5 Bb5 A5) over plucked D4/A4
    marks.append((t, "harmonics"))
    for (p, sb, lb) in LEITMOTIF[:4]:
        ev.append(NoteEvent(p + 12, t + sb * B, lb * B + 1.0, 90, "harmonic"))
    for (p, sb, lb) in LEITMOTIF[:4]:
        ev.append(NoteEvent(p + 12, t + (sb + 4) * B, lb * B + 1.0, 80))
    t += 8 * B + 1.5
    # 10) the low strings left to ring: D1, A1, D2 (written long), then damped
    marks.append((t, "low strings"))
    for k, p in enumerate((26, 33, 38)):
        ev.append(NoteEvent(p, t + k * 2 * B, 6.0 - k * 2 * B, 96))
    t += 6.5
    return ev, marks


def main() -> None:
    tag = sys.argv[1] if len(sys.argv) > 1 else VERSION
    h = Harp()
    ev, marks = build(h)
    t0 = time.time()
    meas = render_audition(h, ev, marks, Path(__file__).parent / "audition", tag=tag)
    meas["render_seconds"] = round(time.time() - t0, 2)
    meas["notes"] = len(ev)
    (Path(__file__).parent / "audition" / f"harp_{tag}.json").write_text(json.dumps(meas, indent=1), encoding="utf-8", newline="\n")
    d = meas["dry"]
    print(f"harp {tag}: {meas['seconds']:.1f} s, {len(ev)} notes, render+write {meas['render_seconds']} s, "
          f"LUFS-I {d['lufs_integrated']:.1f}, M-max {d['lufs_momentary_max']:.1f}, peak {d['peak_dbfs']:.1f} dBFS, "
          f"TP {d['true_peak_dbtp']:.1f}, centroid {d['centroid_hz']:.0f} Hz, clicks {len(d['clicks'])}")


if __name__ == "__main__":
    main()
