"""Render the tuba audition: python music/instruments/tuba/make_audition.py [tag]   (default tag: VERSION)

Writes audition/tuba_<tag>.wav (hall), _dry.wav, .png (spectrogram + loudness, sections marked), .json
(core measurements + per-section centroid / loudness / band shares added under "tuba_sections").
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np
from scipy import signal

from core import SEC_PER_BEAT as B
from core import SR
from core.analysis import lufs_momentary_max, spectral_centroid
from core.audition import default_audition, render_audition
from core.dsp import to_mono
from core.events import NoteEvent as N

from instrument import Tuba

VERSION = "v3"


def tuba_sections(t: float) -> tuple[list, list]:
    ev, marks = [], []
    # dynamics ladder on F2: velocity 30 .. 127 (timbre must darken / brighten, not only change level)
    marks.append((t, "vel ladder"))
    for k, v in enumerate((30, 50, 70, 90, 110, 127)):
        ev.append(N(41, t + k * 1.4, 1.2, v, "sustain"))
    t += 6 * 1.4 + 1.0
    # the low D pedal: D1 swell pp -> ff -> mf, then D2 ff
    marks.append((t, "D1 pedal swell"))
    ev.append(N(26, t, 6.0, 127, "sustain", expr=[[0, 0.2], [4.0, 1.0], [6.0, 0.6]]))
    ev.append(N(38, t + 6.5, 2.5, 115, "marcato"))
    t += 9.0 + 1.0
    # the theme's bass line: i | iv | V | i under the brass (marcato onsets, legato connections)
    marks.append((t, "bass line"))
    line = [(38, 2, "marcato", 108), (38, 1, "legato", 100), (41, 1, "legato", 100), (31, 2, "marcato", 110),
            (34, 2, "legato", 104), (33, 2, "marcato", 112), (28, 2, "legato", 108), (26, 4, "marcato", 118)]
    tb = t
    for p, beats, art, v in line:
        ev.append(N(p, tb, beats * B, v, art))
        tb += beats * B
    t = tb + 1.5
    # repeated notes: D2 eighths (sustain, round-robin alternation) then staccato quarters
    marks.append((t, "repeats"))
    for k in range(8):
        ev.append(N(38, t + k * B / 2, B / 2 * 0.9, 96 if k % 4 == 0 else 84, "sustain"))
    t += 4 * B + 0.3
    for k in range(8):
        ev.append(N(38 if k % 2 == 0 else 45, t + k * B / 2, B / 4, 100 if k % 4 == 0 else 86, "staccato"))
    t += 4 * B + 1.5
    return ev, marks


def band(y, lo, hi):
    f, p = signal.welch(to_mono(np.asarray(y, dtype=np.float64)), SR, nperseg=8192)
    return float(10 * np.log10(p[(f >= lo) & (f < hi)].sum() / (p.sum() + 1e-30) + 1e-30))


def main() -> None:
    tag = sys.argv[1] if len(sys.argv) > 1 else VERSION
    inst = Tuba()
    ev, marks = default_audition(inst, art_short="staccato")
    t_end = max(e.end for e in ev) + 1.5
    ev2, marks2 = tuba_sections(t_end)
    ev += ev2
    marks += marks2
    out = HERE / "audition"
    meas = render_audition(inst, ev, marks, out, tag=tag)
    # per-section measurements on the dry render
    import soundfile as sf
    dry, _ = sf.read(str(out / f"tuba_{tag}_dry.wav"), always_2d=True)
    secs = {}
    bounds = [m[0] for m in marks] + [len(dry) / SR]
    for (t0, name), t1 in zip(marks, bounds[1:]):
        seg = dry[int(t0 * SR): int(t1 * SR)]
        secs[name] = {"t": [round(t0, 2), round(t1, 2)], "lufs_m_max": round(lufs_momentary_max(seg), 2),
                      "centroid_hz": round(spectral_centroid(seg), 1),
                      "bands_db": {k: round(band(seg, a, b), 2) for k, (a, b) in
                                   {"30-80": (30, 80), "80-150": (80, 150), "150-400": (150, 400),
                                    "400-1500": (400, 1500), "1500-5000": (1500, 5000)}.items()}}
    meas["tuba_sections"] = secs
    meas["guard_hits"] = inst.guard_hits
    (out / f"tuba_{tag}.json").write_text(json.dumps(meas, indent=1), encoding="utf-8", newline="\n")
    print(json.dumps({k: meas["dry"][k] for k in ("lufs_integrated", "lufs_momentary_max", "peak_dbfs", "true_peak_dbtp",
                                                  "centroid_hz")}, indent=1))
    print("bands", {k: round(v, 1) for k, v in meas["dry"]["bands_db"].items()}, "clicks", meas["dry"]["clicks"][:5])
    for k, v in secs.items():
        print(f"{k:16s} {v['t']} L {v['lufs_m_max']:6.1f} cen {v['centroid_hz']:6.0f}  {v['bands_db']}")
    print("guard hits", inst.guard_hits, "->", out / f"tuba_{tag}.png")


if __name__ == "__main__":
    main()
