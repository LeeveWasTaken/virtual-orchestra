"""Calibration of the organ samples -> calibration.json (run from the repo root; ~40 s, one process):

    python music/instruments/organ/organ_calib.py

Per file (paths relative to the vsco2ce root, resolved at run time through core.paths.library): energy onset, the
tuning of the ranks (YIN mean period of the whole waveform; spectral and per-partial values kept for reference),
the soft-set comb, the key-release point, the end of the useful recorded tail, the loop, the held level (target of
the steadying gain) and, in closed loop (two passes through the real instrument), the gain that puts one note at
velocity 96, 2 s, at the reference loudness: -20 LUFS momentary max for the soft registrations, + FULL_OFFSET_DB
(manuals) / + PEDAL_FULL_OFFSET_DB (pedal) for the full ones. Run it again after changing the engine.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
from core.analysis import lufs_momentary_max, measure_f0  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.samples import load_sample  # noqa: E402
from core.theory import midi_to_hz, midi_to_name  # noqa: E402

import organ_prep as P  # noqa: E402

TARGET = -20.0
# the pedal's soft (foundation-only) path: zones whose 16'/8' ranks wander audibly once the upper work is filtered away
EXCLUDE_SOFT = {
    ("pedal", 39): "16' and 8' partials wander -15..+2 cents within the held note (yin, 2 s windows: -9.7, -3.8, -1.1, "
                   "-3.4, -2.0 cents); exposed in the foundation-only registration. C2 (+3) and F#2 (-2) serve it",
}
EXCLUDE = {
    ("soft", 39): "fundamental 20 dB under its own 3rd harmonic (a hollow quint colour unlike its neighbours); "
                  "C2 (+3) and A2 (-6..) serve the zone",
    ("soft", 42): "speaks with an 18 dB overshoot in its first 0.4 s, then settles; held-sound SNR 9.5 dB raw",
}


def yin_cents(x: np.ndarray, f_key: float, t0: float, t1: float) -> dict:
    """Mean period of the whole waveform over the held sound (core YIN): the pitch all the sounding ranks agree
    on, which is what a listener hears (multi-rank sounds beat; their single spectral lines wander by +-15 cents)."""
    m = measure_f0(x, f_key, t0=t0, t1=t1, method="yin")
    return {"cents": round(m["cents"], 2), "std_cents": round(m.get("std_cents", float("nan")), 2),
            "periodic_share": round(m.get("periodic_share", float("nan")), 3)}


def held_db(x: np.ndarray, rel: float) -> float:
    """Held level at unit gain: median 0.4 s RMS (dB) of the mono sum over 1.0 s .. key-up - 0.5 s (the target of
    the steadying gain)."""
    mono = x.mean(axis=1).astype(np.float64)
    w = int(0.4 * SR)
    tt = np.arange(int(1.0 * SR), int((rel - 0.5) * SR), int(0.05 * SR))
    lev = [10 * np.log10(np.mean(mono[i - w // 2: i + w // 2] ** 2) + 1e-24) for i in tt]
    return round(float(np.median(lev)), 3)


def analyse(z: dict) -> dict:
    import instrument as I
    t = time.time()
    raw = P._hp(load_sample(Path(z["path"])).astype(np.float64))
    f_key = midi_to_hz(z["key"])
    on_raw = P.onset_time(raw)
    has_sub = z["set"] == "full" and P.sub_octave_level(raw, f_key) > -30.0
    tun = P.rank_tuning(raw, f_key, 1.0, 9.4, has_sub)
    prep = {}
    if z["set"] == "soft":
        m = measure_f0(raw, f_key, t0=1.0, t1=9.4, search_cents=80.0)
        prep["f0_hz"] = round(m["hz"], 3)
    x = P.prepared(z, prep)
    on = P.onset_time(x)
    rel = P.release_point(x)
    tend = P.tail_end(x, rel)
    loop = P.find_loop(x, on, rel)
    t0, t1 = on + 0.8, min(9.4, rel - 0.3)
    yf = yin_cents(x, f_key, t0, t1)
    mf = measure_f0(x, f_key, t0=t0, t1=t1, search_cents=80.0)
    use = (z["set"], z["key"]) not in EXCLUDE
    rec = {"held_db": held_db(x, rel),
        "set": z["set"], "file": z["file"], "key": z["key"], "name": midi_to_name(z["key"]),
        "use": use, "reason": EXCLUDE.get((z["set"], z["key"]), ""),
        "root": round(z["key"] + yf["cents"] / 100.0, 4),
        "tuning": {"yin": yf, "spectral_fundamental_cents": round(mf["cents"], 2),
                   "weighted_partials_cents": tun["cents_weighted"], "lowest_partial_cents": tun["cents_lowest"],
                   "lowest_rel_db": tun["lowest_rel_db"], "has_16ft_rank": bool(has_sub),
                   "partials": tun["partials"][:10]},
        "prep": prep, "onset": round(on, 4), "onset_raw": round(on_raw, 4), "rel": round(rel, 4),
        "tail_end": round(tend, 3), "file_seconds": round(len(x) / SR, 3), "loop": loop, "gain_db": {},
    }
    extra = ""
    if z["set"] == "pedal":
        fc = I.OrganPedal.soft_cutoff(z["key"])
        xs = I.D.lowpass_static(I.D.lowpass_static(x, fc, 0.707), fc, 0.707)
        ys = yin_cents(xs, f_key, t0, t1)
        rec["root_soft"] = round(z["key"] + ys["cents"] / 100.0, 4)
        # held level of the foundation-only path (0.4 s RMS of the mono sum, median over the held sound, unit gain):
        # the target of the pedal's steadying gain
        rec["soft_held_db"] = held_db(xs, rel)
        rec["use_soft"] = (z["set"], z["key"]) not in EXCLUDE_SOFT
        rec["reason_soft"] = EXCLUDE_SOFT.get((z["set"], z["key"]), "")
        rec["tuning"]["yin_soft"] = ys
        extra = f" soft-yin {ys['cents']:+6.2f}"
    print(f"  {z['set']:5s} {rec['name']:4s} yin {yf['cents']:+6.2f} (sd {yf['std_cents']:5.2f}){extra} spec {mf['cents']:+6.2f} "
          f"w {tun['cents_weighted']:+6.2f} low {tun['cents_lowest']:+6.2f} sub {has_sub} on {on:.3f} rel {rel:.2f} "
          f"end {tend:.2f} loop {loop['ls']:.2f}-{loop['le']:.2f} rho {loop['rho']:.3f} ({time.time() - t:.1f}s)", flush=True)
    return rec


def closed_loop_gains(cal: dict, passes: int = 2) -> None:
    import instrument as I
    for z in cal["zones"]:
        z["gain_db"] = {"main": 0.0} if z["set"] != "pedal" else {"soft": 0.0, "full": 0.0}
    for ps in range(passes):
        org = I.Organ(calibration=cal)
        ped = I.OrganPedal(calibration=cal)
        for z in cal["zones"]:
            if not z["use"]:
                continue
            p = int(round(z["key"]))
            if z["set"] == "pedal":
                for reg in (("soft", "full") if z["use_soft"] else ("full",)):
                    y = ped.render([NoteEvent(p, 0.0, 2.0, 96, "sustain", params={"registration": reg, "_zone": z["file"]})], seed=2)
                    lv = lufs_momentary_max(y)
                    off = I.PEDAL_FULL_OFFSET_DB if reg == "full" else 0.0
                    z["gain_db"][reg] = round(z["gain_db"][reg] + TARGET + off - lv, 3)
            else:
                reg = z["set"]
                y = org.render([NoteEvent(p, 0.0, 2.0, 96, "sustain", params={"registration": reg, "_zone": z["file"]})], seed=2)
                lv = lufs_momentary_max(y)
                off = I.FULL_OFFSET_DB if reg == "full" else 0.0
                z["gain_db"]["main"] = round(z["gain_db"]["main"] + TARGET + off - lv, 3)
            print(f"  pass {ps + 1} {z['set']:5s} {z['name']:4s} gain {z['gain_db']}", flush=True)


def main():
    t0 = time.time()
    zones = [analyse(z) for z in P.inventory()]
    cal = {"about": "organ calibration (organ_calib.py): per-file tuning, preparation, onset, key release, loop, "
                    "gain to the reference level", "target_lufs": TARGET, "zones": zones}
    closed_loop_gains(cal)
    (HERE / "calibration.json").write_text(json.dumps(cal, indent=1), encoding="utf-8", newline="\n")
    print(f"wrote calibration.json in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
