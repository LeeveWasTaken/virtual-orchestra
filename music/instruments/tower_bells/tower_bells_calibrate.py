"""Measure and write calibration.json for the tower_bells folder.

    python music/instruments/tower_bells/tower_bells_calibrate.py            # both
    python music/instruments/tower_bells/tower_bells_calibrate.py tubular    # one section
    python music/instruments/tower_bells/tower_bells_calibrate.py church

tubular_bells.takes[key]: root (fractional MIDI = hz_to_midi(f(mode 4) / 2), measured on the processed take),
  mode4_cents (vs the tube's equal-tempered note x 2, as recorded), m_max (LUFS momentary max of the processed
  take at unity gain), m_shelf ([shelf gain dB, LUFS M-max] at every SHELF_GRID gain: the renderer normalises
  at the gain it plays), c_shelf ([shelf gain, spectral centroid of the first 0.25 s]: the brightness control),
  usable_s, crest_db, session, layer.
tubular_bells.c_ref[str(tube)]: median natural centroid of the tube's loud takes; c_target: half-way (log) between their
  log-linear fit over the range and the tube's own value = the brightness target at d = 0.88 (the renderer's shelf
  steers every take to it).
tubular_bells.session_eq.TB3: colouration EQ of the legacy session (dB at the 1/3-octave centres BANDS).
tubular_bells.trim_db: global trim so that velocity 96 lands on -20 LUFS (median over the range, 3 seeds).
church_bell.gain_db[str(midi)]: per strike note, so that velocity 96 lands on -20 LUFS M-max (mean of 3 seeds).
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np

from core import SR
from core.analysis import lufs_momentary_max, measure_f0, peak_db, spectral_centroid
from core.events import NoteEvent
from core.theory import hz_to_midi, midi_to_hz

from tower_bells_common import load_calibration, save_calibration_section

REF = -20.0


def calibrate_tubular():
    import warnings
    from tower_bells_chimes import (CENTROID_S, LOUD, LOW, HIGH, SHELF_GRID, TubularBells, inventory, processed, session_eq_curve, shelf,
                                    third_octave_profile)
    inv = inventory()
    # session colouration: TB3 (legacy session) measured against TB2 on the 11 shared tubes. TB1 is NOT
    # corrected: its differences to TB2 are tube-specific (leave-one-out: 6.70 -> 7.04 dB, worse)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        prof = {t.key: third_octave_profile(processed(t.path, t.tube)[0], t.tube) for t in inv}
        eq = {"TB3": [round(float(g), 3) for g in session_eq_curve(inv, prof, "TB3")]}
    print("session EQ TB3:", eq["TB3"])
    takes = {}
    for t in inv:
        x, usable = processed(t.path, t.tube, tuple(eq.get(t.session, ())))
        m = measure_f0(x, 2 * midi_to_hz(t.tube), t0=0.1, t1=min(2.0, usable), search_cents=100)
        assert m["method"] == "fundamental", (t.key, m)
        root = hz_to_midi(m["hz"] / 2.0)
        seg = np.asarray(x[: int(3.0 * SR)], dtype=np.float64)
        L = lufs_momentary_max(seg)
        m_shelf = [[g, round(lufs_momentary_max(shelf(seg, t.tube, g)), 3)] for g in SHELF_GRID]
        c_shelf = [[g, round(spectral_centroid(shelf(seg, t.tube, g)[: int(CENTROID_S * SR)]), 2)] for g in SHELF_GRID]
        takes[t.key] = {"root": round(root, 5), "mode4_cents": round(100 * (root - t.tube), 2),
                        "m_max": round(L, 3), "m_shelf": m_shelf, "c_shelf": c_shelf, "usable_s": round(usable, 3),
                        "crest_db": round(peak_db(x) - L, 2), "session": t.session, "layer": t.layer}
        print(f"{t.key:28s} root {root:8.3f} ({takes[t.key]['mode4_cents']:+6.2f} c)  M {L:6.1f}  usable {usable:5.1f} s"
              f"  crest {takes[t.key]['crest_db']:5.1f}")
    # brightness reference per tube: median natural centroid (shelf 0) of its loud takes; tubes without a loud take
    # of their own are interpolated (log frequency) by the instrument
    c_ref = {}
    for tube in range(LOW, HIGH + 1):
        cs = [dict(v["c_shelf"])[0.0] for k, v in takes.items() if v["layer"] == LOUD
              and next(t for t in inv if t.key == k).tube == tube]
        if cs:
            c_ref[str(tube)] = round(float(np.median(cs)), 2)
    # the target follows the register trend (log-linear fit over the tubes), not each tube's own take: adjacent
    # tubes' loud takes differ by up to 1.7x in centroid (strike / microphone), which a melody would hear as jumps
    xs = np.array([float(k) for k in c_ref]); ys = np.log([c_ref[k] for k in c_ref])
    b, a = np.polyfit(xs, ys, 1)
    # ... blended half-way (log) with the tube's own loud takes (interpolated for tubes without one), so every take
    # can reach its target within the shelf's range
    own = lambda p: float(np.interp(p, xs, ys))  # noqa: E731
    c_target = {str(p): round(float(np.exp(0.5 * (a + b * p) + 0.5 * own(p))), 2) for p in range(LOW, HIGH + 1)}
    print("c_ref", c_ref)
    print("c_target", c_target)
    save_calibration_section("tubular_bells", {"takes": takes, "trim_db": 0.0, "ref_lufs": REF, "session_eq": eq,
                                               "c_ref": c_ref, "c_target": c_target})
    # global trim from the instrument itself (choice + shelf at velocity 96)
    inst = TubularBells(limiter=False)
    vals = []
    for p in range(LOW, HIGH + 1, 3):
        for s in range(3):
            y = inst.render([NoteEvent(p, 0.0, 2.0, 96, "hit")], seed=20 + s)
            vals.append(lufs_momentary_max(y))
    trim = REF - float(np.median(vals))
    save_calibration_section("tubular_bells", {"takes": takes, "trim_db": round(trim, 3), "ref_lufs": REF, "session_eq": eq,
                                               "c_ref": c_ref, "c_target": c_target})
    print(f"trim {trim:+.2f} dB (median before {np.median(vals):.2f}, spread {np.ptp(vals):.2f} dB)")


def calibrate_church():
    from tower_bells_church import LOW, HIGH, ChurchBell
    cur = load_calibration().get("church_bell", {})
    save_calibration_section("church_bell", {**cur, "gain_db": {}})
    inst = ChurchBell(limiter=False, render_seconds=2.5)
    table = {}
    for p in range(LOW, HIGH + 1):
        v = [lufs_momentary_max(inst.render([NoteEvent(p, 0.0, 1.0, 96, "hit")], seed=30 + s)) for s in range(3)]
        table[str(p)] = round(REF - float(np.mean(v)), 3)
        print(f"church {p}: {np.mean(v):6.2f} LUFS -> gain {table[str(p)]:+.2f} dB  (seeds {np.ptp(v):.2f} dB)")
    save_calibration_section("church_bell", {**cur, "gain_db": table})


if __name__ == "__main__":
    which = sys.argv[1:] or ["tubular", "church"]
    if "tubular" in which:
        calibrate_tubular()
    if "church" in which:
        calibrate_church()
