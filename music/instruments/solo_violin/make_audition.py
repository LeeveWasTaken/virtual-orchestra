"""Solo violin audition: renders audition/violin_solo_<TAG>.wav (with hall), _dry.wav, .png and .json.

    python music/instruments/solo_violin/make_audition.py

Sections: a three-octave scale (detached, then slurred), a slow melody with long notes (the vibrato grows,
one note swells and dies away), a fast passage (spiccato sixteenths, a slurred run, marcato strokes), double
stops (sixths and thirds, a broken four-string chord), pizzicato (a line and strummed chords), tremolo, the
same phrase at pp, mf and ff, and the top of the range. The WAVs are not committed; the PNG and JSON are.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
from core.analysis import loudness_curve, lufs_integrated  # noqa: E402
from core.audition import render_audition  # noqa: E402
from core.events import NoteEvent as N  # noqa: E402
from core.registry import create  # noqa: E402

TAG = "v1"
Q = 0.625                                     # a quarter note at 96 to the minute
G_MAJOR = [55, 57, 59, 60, 62, 64, 66, 67, 69, 71, 72, 74, 76, 78, 79, 81, 83, 84, 86, 88, 90, 91]
PHRASE = [(62, 0, 2), (69, 2, 1), (70, 3, .5), (69, 3.5, .5), (67, 4, 1.5), (65, 5.5, .5), (64, 6, 1), (61, 7, 1), (62, 8, 3)]


def phrase(t: float, vel: float, shift: int = 12) -> list[N]:
    return [N(p + shift, t + b * Q, d * Q, vel, "legato" if k else "sustain") for k, (p, b, d) in enumerate(PHRASE)]


def build() -> tuple[list[N], list[tuple[float, str]]]:
    ev: list[N] = []
    marks: list[tuple[float, str]] = []
    t = 0.3
    # 1. the scale: G major over three octaves, detached up, slurred down
    marks.append((t, "scale G3-G6, detached"))
    for k, p in enumerate(G_MAJOR):
        ev.append(N(p, t + k * 0.3, 0.27, 84, "sustain"))
    t += len(G_MAJOR) * 0.3 + 0.4
    marks.append((t, "slurred down"))
    down = G_MAJOR[::-1]
    for k, p in enumerate(down):
        ev.append(N(p, t + k * 0.22, 0.22 if k < len(down) - 1 else 1.0, 80, "legato" if k else "sustain"))
    t += len(down) * 0.22 + 2.0
    # 2. a slow melody with long notes
    marks.append((t, "slow melody"))
    mel = [(74, 0, 3), (77, 3, 1), (76, 4, 2), (72, 6, 2), (74, 8, 4), (69, 12, 2), (70, 14, 1), (72, 15, 1), (74, 16, 2), (81, 18, 6)]
    for k, (p, b, d) in enumerate(mel):
        ex = [[0.0, 0.35], [2.2, 1.0], [3.75, 0.25]] if p == 81 else None
        ev.append(N(p, t + b * Q, d * Q, 112 if p == 81 else 74, "legato" if k else "sustain", expr=ex))
    t += 24 * Q + 1.5
    # 3. a fast passage: spiccato sixteenths, a slurred run, marcato strokes
    marks.append((t, "spiccato 16ths"))
    run = [62, 64, 65, 67, 69, 67, 65, 64, 62, 65, 69, 74, 72, 69, 65, 62, 61, 64, 67, 69, 73, 69, 67, 64, 62, 62, 62, 62]
    for k, p in enumerate(run):
        ev.append(N(p + 12, t + k * Q / 4, Q / 4 * 0.6, 100 if k % 4 == 0 else 84, "staccato"))
    t += len(run) * Q / 4 + 0.6
    marks.append((t, "slurred run"))
    fast = [74, 76, 77, 79, 81, 82, 81, 79, 77, 76, 74, 73, 74, 77, 81, 86, 85, 86, 81, 77, 74, 69, 66, 62]
    for k, p in enumerate(fast):
        ev.append(N(p, t + k * 0.13, 0.13 if k < len(fast) - 1 else 0.9, 92, "legato" if k % 8 else "sustain"))
    t += len(fast) * 0.13 + 1.5
    marks.append((t, "marcato"))
    for k, p in enumerate([62, 69, 74, 77, 81, 77, 74, 86]):
        ev.append(N(p, t + k * Q / 2, Q / 2 * 0.7 if k < 7 else 1.6, 112, "marcato"))
    t += 8 * Q / 2 + 2.2
    # 4. double stops: sixths, thirds, a broken four-string chord
    marks.append((t, "double stops"))
    pairs = [(62, 71), (64, 72), (66, 74), (67, 76), (69, 78), (67, 76), (66, 74), (62, 69)]
    for k, (a, b) in enumerate(pairs):
        for p in (a, b):
            ev.append(N(p, t + k * Q, Q if k < 7 else 2 * Q, 88, "legato" if k else "sustain"))
    t += 9 * Q + 0.8
    marks.append((t, "chord G-D-B-G"))
    ev += [N(55, t, 0.20, 110, "sustain"), N(62, t, 0.20, 110, "sustain"),
           N(71, t + 0.20, 2.0, 110, "marcato"), N(79, t + 0.20, 2.0, 110, "marcato")]
    t += 3.4
    # 5. pizzicato
    marks.append((t, "pizzicato"))
    pz = [62, 69, 65, 74, 73, 69, 64, 57, 62, 66, 69, 74, 78, 81, 86, 81]
    for k, p in enumerate(pz):
        ev.append(N(p, t + k * Q / 2, Q / 2, 60 + 5 * (k % 4) + 2 * k, "pizzicato"))
    t += len(pz) * Q / 2 + 0.5
    for j, chord in enumerate(((55, 62, 71, 79), (57, 64, 73, 81))):
        for k, p in enumerate(chord):
            ev.append(N(p, t + j * 1.0 + 0.012 * k, 0.012, 104, "pizzicato"))
    t += 3.4
    # 6. tremolo: a swell and a slurred change
    marks.append((t, "tremolo"))
    ev.append(N(69, t, 3.0, 120, "tremolo", expr=[[0.0, 0.2], [2.6, 1.0]]))
    ev.append(N(70, t + 3.0, 1.5, 100, "tremolo", params={"legato": True}))
    t += 6.0
    # 7. the same phrase at pp, mf and ff
    for vel, name in ((30, "phrase pp"), (78, "phrase mf"), (118, "phrase ff")):
        marks.append((t, name))
        ev += phrase(t, vel)
        t += 11 * Q + 1.2
    # 8. the top: C7 is the highest recording, D7 and E7 are that take played faster
    marks.append((t, "top A6-E7"))
    for k, p in enumerate([93, 96, 98, 100, 98, 96]):
        ev.append(N(p, t + k * Q, Q if k < 5 else 2 * Q, 90, "legato" if k else "sustain"))
    return ev, marks


def main() -> None:
    inst = create("violin_solo")
    ev, marks = build()
    out = HERE / "audition"
    meas = render_audition(inst, ev, marks, out, tag=TAG)
    dry = inst.render(ev, seed=0)
    tt, lk = loudness_curve(dry, 0.4, 0.05)
    ends = [m[0] for m in marks[1:]] + [len(dry) / SR]
    meas["sections"] = [{"at": round(a, 2), "name": n, "lufs_momentary_max": round(float(lk[(tt >= a + 0.2) & (tt < b - 0.2)].max()), 2),
                         "lufs_integrated": round(float(lufs_integrated(dry[int(a * SR): int(b * SR)])), 2)}
                        for (a, n), b in zip(marks, ends)]
    meas["notes"] = len(ev)
    meas["safety_limiter_db"] = round(float(inst.last_gr_db), 2)
    (out / f"violin_solo_{TAG}.json").write_text(json.dumps(meas, indent=1), encoding="utf-8", newline="\n")
    d = meas["dry"]
    print(f"violin_solo {TAG}: {meas['seconds']:.1f} s, {len(ev)} notes, dry {d['lufs_integrated']:.1f} LUFS-I, M max "
          f"{d['lufs_momentary_max']:.1f}, peak {d['peak_dbfs']:.1f} dBFS, TP {d['true_peak_dbtp']:.1f}, clicks {len(d['clicks'])}, "
          f"limiter {meas['safety_limiter_db']} dB")
    for s in meas["sections"]:
        print(f"  {s['at']:6.1f} s  {s['name']:26s} M max {s['lufs_momentary_max']:6.1f}  integrated {s['lufs_integrated']:6.1f}")


if __name__ == "__main__":
    main()
