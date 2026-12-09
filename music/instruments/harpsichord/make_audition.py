"""Render the harpsichord's audition.

    python music/instruments/harpsichord/make_audition.py

Writes audition/harpsichord_v<N>.wav (+ _dry.wav, git-ignored) and the committed .png (spectrogram and loudness,
sections marked) and .json (measurements, plus the velocity-to-loudness table of the README) through
core.audition.render_audition. N is VERSION: bump it when the instrument changes, keep the older PNG and JSON.

Sections: every key (chromatic scale F1..F6), full chords in both hands (block and rolled), fast two-part
figuration, an arpeggiated continuo pattern with notes held over, the four registers on one phrase (main 8',
Flemish 8', 4', 8'+4'), the same phrase at three velocities, repeated notes and a trill, the release sound on
and off.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core.analysis import lufs_momentary_max  # noqa: E402
from core.audition import render_audition  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.theory import midi_to_name  # noqa: E402

VERSION = 1
N = NoteEvent
VELS = [1, 16, 32, 48, 64, 80, 96, 112, 127]
# a cadence in D minor: (keys, start in eighths, length in eighths)
PHRASE = [((38, 62, 65, 69), 0, 2), ((74,), 2, 1), ((72,), 3, 1), ((43, 58, 62, 70), 4, 2), ((69,), 6, 1), ((67,), 7, 1),
          ((45, 57, 61, 64, 69), 8, 3), ((67,), 11, 1), ((38, 50, 57, 62, 65), 12, 6)]


def phrase(t: float, vel: float, eighth: float = 0.22, **params) -> tuple[list[NoteEvent], float]:
    ev = [N(k, t + s * eighth, n * eighth * 0.96, vel, params=dict(params)) for keys, s, n in PHRASE for k in keys]
    return ev, t + 18 * eighth + 1.0


def build():
    ev: list[NoteEvent] = []
    marks: list[tuple[float, str]] = []
    t = 0.3
    marks.append((t, "every key F1..F6"))
    for i, k in enumerate(range(29, 90)):
        ev.append(N(k, t + 0.14 * i, 0.13, 88))
    t += 61 * 0.14 + 1.2

    marks.append((t, "chords"))
    chords = [(38, 45, 50, 53, 57, 62, 65, 69, 74), (43, 50, 55, 58, 62, 67, 70, 74), (33, 45, 52, 57, 61, 64, 67, 73, 76),
              (38, 50, 53, 57, 62, 65, 69, 74, 77, 81)]
    for ch in chords[:3]:
        ev += [N(k, t, 1.1, 92) for k in ch]
        t += 1.3
    for j, k in enumerate(chords[3]):                 # rolled from the bass, 35 ms a key, all held
        ev.append(N(k, t + 0.035 * j, 2.4 - 0.035 * j, 92))
    t += 2.4 + 1.2

    marks.append((t, "two-part figuration"))
    s = 0.115                                         # sixteenths at 130 to the quarter
    rh = [74, 76, 77, 74, 76, 72, 74, 69, 70, 72, 74, 70, 72, 69, 70, 67, 69, 70, 72, 69, 70, 67, 69, 65, 67, 69, 70, 67, 69, 64, 65, 62,
          64, 65, 67, 64, 65, 62, 64, 61, 62, 64, 65, 62, 64, 61, 62, 57, 62, 65, 69, 74, 77, 74, 69, 65, 62, 57, 53, 50, 62, 62, 62, 62]
    lh = [50, 53, 57, 53, 50, 55, 58, 55, 48, 52, 57, 52, 45, 50, 53, 50, 43, 46, 50, 46, 45, 49, 52, 49, 50, 45, 41, 45, 38, 38, 38, 38]
    for i, k in enumerate(rh[:60]):
        ev.append(N(k, t + s * i, s * 0.92, 90 if i % 4 == 0 else 80))
    for i, k in enumerate(lh[:30]):
        ev.append(N(k, t + 2 * s * i, 2 * s * 0.85, 84))
    ev += [N(k, t + 60 * s, 1.2, 88) for k in (38, 50, 62, 65, 69)]
    t += 60 * s + 1.2 + 1.2

    marks.append((t, "continuo, held over"))
    q = 0.17
    for b, (bass, tones) in enumerate([(38, (57, 62, 65, 69)), (43, (58, 62, 67, 70)), (45, (57, 61, 64, 69)), (38, (57, 62, 65, 69))]):
        t0 = t + b * 8 * q
        ev.append(N(bass, t0, 8 * q * 0.97, 92))
        ev.append(N(bass + 12, t0 + 4 * q, 4 * q * 0.97, 80))
        for i, k in enumerate(tones + tones[-2::-1] + tones[1:2]):       # up and back, every tone held to the bar's end
            ev.append(N(k, t0 + i * q, (8 - i) * q * 0.97 if i < 4 else q * 0.95, 78 + 4 * (i % 2)))
    t += 4 * 8 * q + 1.2

    for model, reg in (("main", "8"), ("flemish", "8"), ("flemish", "4"), ("flemish", "8+4")):
        marks.append((t, f"{model} {reg}'"))
        e, t = phrase(t, 92, model=model, register=reg)
        ev += e
    for v in (40, 80, 120):
        marks.append((t, f"velocity {v}"))
        e, t = phrase(t, v)
        ev += e

    marks.append((t, "repeats, trill"))
    for i in range(12):
        ev.append(N(69, t + 0.11 * i, 0.08, 90))
    t += 12 * 0.11 + 0.5
    for i in range(20):
        ev.append(N(74 if i % 2 == 0 else 76, t + 0.075 * i, 0.07, 86))
    ev.append(N(74, t + 20 * 0.075, 1.0, 88))
    t += 20 * 0.075 + 1.0 + 1.0

    marks.append((t, "release on / off"))
    for j, rel in enumerate((True, False)):
        for i, k in enumerate((38, 50, 62, 74)):
            ev.append(N(k, t + 0.5 * i, 0.3, 96, params={"release": rel}))
        t += 4 * 0.5 + 0.6
    return ev, marks


def velocity_table(inst) -> dict:
    return {midi_to_name(k): {str(v): round(lufs_momentary_max(inst.render([N(k, 0.0, 2.0, v)], seed=3)), 2) for v in VELS}
            for k in (36, 60, 84)}


def main() -> None:
    import instrument as HI
    inst = HI.INSTRUMENTS["harpsichord"]()
    ev, marks = build()
    probs = inst.problems(sorted(ev, key=lambda e: (e.start, e.pitch)))
    if probs:
        raise SystemExit("\n".join(probs))
    tag = f"v{VERSION}"
    meas = render_audition(inst, ev, marks, HERE / "audition", tag=tag)
    path = HERE / "audition" / f"harpsichord_{tag}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["notes"] = len(ev)
    data["limiter_gain_reduction_db"] = round(float(inst.last_gain_reduction_db), 2)
    data["velocity_table_lufs_m_max"] = velocity_table(inst)
    path.write_text(json.dumps(data, indent=1), encoding="utf-8", newline="\n")
    d = meas["dry"]
    print(f"harpsichord {tag}: {meas['seconds']:.1f} s, {len(ev)} notes, LUFS-I {d['lufs_integrated']:.1f}, M-max {d['lufs_momentary_max']:.1f}, "
          f"peak {d['peak_dbfs']:.1f} dBFS, TP {d['true_peak_dbtp']:.1f}, centroid {d['centroid_hz']:.0f} Hz, clicks {len(d['clicks'])}, "
          f"limiter {data['limiter_gain_reduction_db']:.2f} dB")
    for k, row in data["velocity_table_lufs_m_max"].items():
        print(f"  {k}: " + "  ".join(f"{v}:{x}" for v, x in row.items()))


if __name__ == "__main__":
    main()
