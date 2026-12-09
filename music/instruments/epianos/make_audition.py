"""Render the current auditions of the electric pianos.

    python music/instruments/epianos/make_audition.py               # all four
    python music/instruments/epianos/make_audition.py rhodes        # one

Writes audition/<id>_v<N>.wav (+ _dry.wav, both git-ignored; .png and .json are committed) through
core.audition.render_audition. N is the current version (VERSIONS; bump it when the instrument changes and keep the
older PNG and JSON). Content: a scale, soft chords, a ballad phrase, a hard staccato riff, the tremolo, and one
chord at five velocities.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core.audition import render_audition  # noqa: E402
from core.events import NoteEvent  # noqa: E402

N = NoteEvent
VERSIONS = {"rhodes": 1, "wurlitzer": 1, "electric_grand": 1, "pianet": 1}
BEAT = 60.0 / 92.0


def content(inst) -> tuple[list, list]:
    ev, marks = [], []
    ped = inst.HAS_PEDAL
    t = 0.3
    # 1. scale: D dorian, two octaves up and down, eighths
    marks.append((t, "scale"))
    sc = [0, 2, 3, 5, 7, 9, 10]
    up = [50 + 12 * o + s for o in range(2) for s in sc] + [74]
    seq = up + up[-2::-1]
    for i, p in enumerate(seq):
        ev.append(N(p, t + i * BEAT / 2, BEAT / 2 * 0.95, 78 + 12 * ((i % 4) == 0), "sustain"))
    t += len(seq) * BEAT / 2 + 1.2
    # 2. soft chords: Dm9, G13, Cmaj9, A7(b13)
    marks.append((t, "soft chords"))
    chords = [(38, [53, 57, 60, 64]), (43, [53, 59, 64, 69]), (36, [52, 55, 59, 62]), (45, [49, 55, 61, 65])]
    for i, (bass, top) in enumerate(chords):
        ev.append(N(bass, t + i * 2.6, 2.5, 50, "sustain"))
        for j, p in enumerate(top):
            ev.append(N(p, t + i * 2.6 + 0.012 * j, 2.5, 44 + 3 * j, "sustain"))
    t += len(chords) * 2.6 + 1.0
    # 3. ballad phrase: a melody over broken chords, the pedal changing with the harmony
    marks.append((t, "ballad"))
    mel = [(69, 0, 1.5), (72, 1.5, .5), (74, 2, 1), (77, 3, 1), (76, 4, 1.5), (72, 5.5, .5), (71, 6, 2),
           (67, 8, 1.5), (69, 9.5, .5), (71, 10, 1), (74, 11, 1), (73, 12, 3.5)]
    lh = [(38, 0), (45, .5), (53, 1), (57, 1.5), (60, 2), (57, 3), (43, 4), (50, 4.5), (53, 5), (59, 5.5), (57, 6), (53, 7),
          (36, 8), (43, 8.5), (52, 9), (55, 9.5), (59, 10), (55, 11), (45, 12), (52, 12.5), (55, 13), (61, 13.5), (64, 14)]
    for p, b, d in mel:
        ev.append(N(p, t + b * BEAT, d * BEAT * 1.02, 84 if b % 4 == 0 else 72, "sustain"))
    for p, b in lh:
        bar_end = (int(b // 4) + 1) * 4
        prm = {"pedal": (bar_end - b) * BEAT - 0.05} if ped else {}
        ev.append(N(p, t + b * BEAT, (0.9 if ped else min(2.0, bar_end - b)) * BEAT, 58 + 4 * (b % 1 == 0), "sustain", params=prm))
    t += 16 * BEAT + 1.5
    # 4. hard staccato riff: sixteenths, octaves in the bass against stabbed chords
    marks.append((t, "staccato riff"))
    s16 = BEAT / 4
    riff = [(38, 0), (50, 2), (38, 3), (41, 6), (43, 8), (50, 10), (43, 11), (45, 14)]
    stabs = [(4, [57, 60, 65]), (7, [57, 60, 65]), (12, [58, 62, 67]), (15, [57, 61, 64])]
    for rep in range(2):
        for p, s in riff:
            ev.append(N(p, t + (16 * rep + s) * s16, s16 * 0.9, 118 if s % 4 == 0 else 106, "staccato"))
        for s, ch in stabs:
            for p in ch:
                ev.append(N(p, t + (16 * rep + s) * s16, s16 * 0.9, 120, "staccato"))
    t += 32 * s16 + 1.5
    # 5. tremolo: the instrument's own setting, then slow and deep
    tr = inst.TREMOLO
    marks.append((t, f"tremolo {tr['mode']} {tr['rate']} Hz"))
    for p in (38, 53, 57, 60, 64):
        ev.append(N(p, t, 4.0, 76, "sustain", params={"tremolo": True}))
    t += 4.0 + 1.2
    marks.append((t, "tremolo 3 Hz, depth 0.9"))
    for p in (43, 53, 59, 64, 69):
        ev.append(N(p, t, 4.0, 76, "sustain", params={"tremolo": True, "tremolo_rate": 3.0, "tremolo_depth": 0.9}))
    t += 4.0 + 1.5
    # 6. one chord at five velocities
    marks.append((t, "chord at velocities 25 50 75 100 125"))
    for i, v in enumerate((25, 50, 75, 100, 125)):
        for p in (41, 53, 57, 60, 65):
            ev.append(N(p, t + i * 1.9, 1.6, v, "sustain"))
    t += 5 * 1.9
    lo, hi = inst.LOW, inst.HIGH
    for e in ev:
        while e.pitch < lo:
            e.pitch += 12
        while e.pitch > hi:
            e.pitch -= 12
    return ev, marks


def main(ids) -> None:
    import instrument as EP
    for i in ids:
        inst = EP.INSTRUMENTS[i]()
        ev, marks = content(inst)
        meas = render_audition(inst, ev, marks, HERE / "audition", tag=f"v{VERSIONS[i]}")
        d = meas["dry"]
        print(f"{i} v{VERSIONS[i]}: {meas['seconds']:.1f} s  LUFS-I {d['lufs_integrated']:.1f}  M-max {d['lufs_momentary_max']:.1f}"
              f"  peak {d['peak_dbfs']:.1f}  TP {d['true_peak_dbtp']:.1f}  centroid {d['centroid_hz']:.0f}  isolated HF spikes {len(d['clicks'])}"
              f"  limiter {inst.last_gain_reduction_db:.2f} dB")


if __name__ == "__main__":
    main([a for a in sys.argv[1:] if a in VERSIONS] or list(VERSIONS))
