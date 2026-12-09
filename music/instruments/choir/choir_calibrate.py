"""Measure and store the level calibration of the choir (calibration.json).

For every articulation class (aah / ooh / mmm), every part and every semitone of the part's range,
one 2 s note at velocity 96 is rendered uncalibrated (4 seeds: a note varies ~1 dB from seed to seed) and its momentary-max loudness measured.
The trim that brings it to the class target (aah -21, ooh -22.5, mmm -26.5 LUFS) is smoothed lightly across
pitch (1-4-1) and stored. The instrument interpolates it by pitch and adds a +-1 dB register tilt on top.

    python music/instruments/choir/choir_calibrate.py
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402

from core.analysis import lufs_momentary_max  # noqa: E402
from core.events import NoteEvent  # noqa: E402

from choir_data import HUM_TOP, PARTS  # noqa: E402
from instrument import Choir  # noqa: E402

TARGET = {"aah": -21.0, "ooh": -22.5, "mmm": -26.5}


def main():
    t0 = time.time()
    c = Choir(calibrate=False)
    out = {}
    raw = {}
    for cls, target in TARGET.items():
        out[cls], raw[cls] = {}, {}
        for part, (lo, hi, _) in PARTS.items():
            top = min(hi, HUM_TOP[part]) if cls == "mmm" else hi
            ps = list(range(lo, top + 1))
            meas = []
            for p in ps:
                v = [lufs_momentary_max(c.render([NoteEvent(p, 0.0, 2.0, 96, cls, params={"part": part})], seed=s))
                     for s in (101, 202, 303, 404)]
                meas.append(float(np.mean(v)))
            m = np.array(meas)
            ms = m.copy()
            if len(m) >= 3:
                ms[1:-1] = (m[:-2] + 4 * m[1:-1] + m[2:]) / 6.0
            off = target - ms
            out[cls][part] = [[int(p), round(float(o), 2)] for p, o in zip(ps, off)]
            raw[cls][part] = [[int(p), round(float(v), 2)] for p, v in zip(ps, m)]
            print(f"{cls} {part}: measured {m.min():.1f}..{m.max():.1f} LUFS -> trims {off.min():+.1f}..{off.max():+.1f} dB")
    data = {"doc": "Level trims (dB) per articulation class, part and pitch, measured by choir_calibrate.py "
                   "(velocity 96, 2 s, momentary-max LUFS, mean of 4 seeds, 1-4-1 smoothing).",
            "targets_lufs": TARGET, "offsets_db": out, "measured_uncalibrated_lufs": raw}
    (HERE / "calibration.json").write_text(json.dumps(data, indent=1), encoding="utf-8", newline="\n")
    print(f"wrote calibration.json in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
