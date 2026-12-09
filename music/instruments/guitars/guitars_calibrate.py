"""Calibrate the guitars folder: writes calibration.json (committed).

    python music/instruments/guitars/guitars_calibrate.py            # everything (about 4 min, 2 processes)
    python music/instruments/guitars/guitars_calibrate.py iowa       # stage 1: cut the Iowa runs into notes
    python music/instruments/guitars/guitars_calibrate.py takes      # stage 2: measure every prepared take
    python music/instruments/guitars/guitars_calibrate.py colour     # stage 3: the layers' colour and level

Stage 1  "iowa": guitars_iowa.cut_all() -> per file the notes [midi, start, stop, take] (samples at 44.1 kHz).
Stage 2  "takes": per prepared take its pitch (core.analysis.measure_f0), loudness (momentary max), peak,
         length, decay times, the seven colour bands and the hiss above 5 kHz.
Stage 3  "colour": per source the smoothed colour of every recorded layer as a function of pitch (band levels,
         median over the takes within +-2 semitones) and the layers' natural loudness.
No level trims are stored: the player measures the loudness of every pluck it plays (guitars_player.mmax_lufs).
"""
from __future__ import annotations

import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np

from guitars_common import load_calibration, save_calibration_section
import guitars_takes as gt


def stage_iowa() -> dict:
    import guitars_iowa as gi
    out = {}
    n = 0
    for c in gi.cut_all():
        out[c["file"]] = {"dyn": c["dyn"], "string": c["string"],
                          "notes": [[q["midi"], q["start"], q["end"], q["take"]] for q in c["notes"]]}
        n += len(c["notes"])
    save_calibration_section("iowa", out)
    print(f"iowa: {len(out)} runs cut into {n} notes")
    return out


def all_takes(cal: dict) -> list:
    return list(gt.electric_takes()) + list(gt.acoustic_takes()) + list(gt.classical_takes(cal["iowa"]))


def _measure(t):
    return t.key, gt.measure(t)


def stage_takes(cal: dict) -> dict:
    takes = all_takes(cal)
    res = {}
    with ProcessPoolExecutor(2) as ex:
        for k, (key, m) in enumerate(ex.map(_measure, takes, chunksize=24)):
            res[key] = m
            if k % 400 == 0:
                print(f"  takes {k}/{len(takes)}", flush=True)
    by_src: dict = {}
    for key, m in res.items():
        by_src.setdefault(key.split("/")[0], {})[key.split("/", 1)[1]] = m
    by_src["version"] = {"proc": gt.PROC_VERSION, "fingerprint": gt.source_fingerprint()}
    save_calibration_section("takes", by_src)
    for src in ("electric", "acoustic", "classical"):
        c = [abs(m["cents"]) for k, m in by_src[src].items() if "cents" in m and k.startswith("ord")]
        print(f"takes {src}: {len(by_src[src])} measured, raw tuning of the ordinary takes up to {max(c):.1f} cents (corrected when played)")
    return by_src


SNR_MIN = {"electric": 27.0, "acoustic": 35.0, "classical": 35.0}   # loudness - hiss (dB) a take needs to be used


def _layer_of(src: str, key: str) -> str:
    a = key.split("/")[1].split("_")
    return a[2] if src == "classical" else a[1]


def _pitch_of(src: str, key: str, cal: dict) -> int:
    a = key.split("/")[1].split("_")
    if src == "classical":
        return gt.OPEN_STRINGS[int(a[0][1:])] + int(a[1][1:])
    return gt._nm(a[0]) - (12 if src == "electric" else 0)


def stage_colour() -> dict:
    """Which takes are usable, how loud and how bright each recorded layer is, and the tilt between layers."""
    cal = load_calibration()
    out: dict = {}
    for src in ("electric", "acoustic", "classical"):
        T = {k: m for k, m in cal["takes"][src].items() if k.startswith("ord/")}
        layers = sorted(gt.LAYER_POS[src], key=gt.LAYER_POS[src].get)
        excluded = {}
        for k, m in T.items():
            snr = m["lufs"] - m["hiss"]
            if snr < SNR_MIN[src]:
                excluded[k] = f"hiss: only {snr:.0f} dB under the note"
        for k, m in cal["takes"][src].items():
            if isinstance(m, dict) and "bad" in m:
                excluded[k] = m["bad"]
        if src == "acoustic":
            for k in T:
                if k.startswith("ord/db2_"):
                    excluded[k] = "C#2: below the range (the low string tuned down)"
        use = {k: m for k, m in T.items() if k not in excluded}
        pit = {k: _pitch_of(src, k, cal) for k in use}
        lo, hi = min(pit.values()), max(pit.values())
        stats = {}
        for ly in layers:
            ms = [m for k, m in use.items() if _layer_of(src, k) == ly]
            stats[ly] = {"takes": len(ms), "lufs_median": round(float(np.median([m["lufs"] for m in ms])), 2),
                         "b_median": round(float(np.median([m["b"] for m in ms])), 2),
                         "crest_median": round(float(np.median([m["peak"] - m["lufs"] for m in ms])), 2)}
        # tilt between adjacent layers, per pitch: weighted least squares of the band-level differences on the ramp
        tilt = {}
        for a, b in zip(layers[:-1], layers[1:]):
            raw = {}
            for p in range(lo, hi + 1):
                La = [m["bands"] for k, m in use.items() if _layer_of(src, k) == a and abs(pit[k] - p) <= 2]
                Lb = [m["bands"] for k, m in use.items() if _layer_of(src, k) == b and abs(pit[k] - p) <= 2]
                if len(La) < 2 or len(Lb) < 2:
                    continue
                ma, mb = np.median(np.array(La), axis=0), np.median(np.array(Lb), axis=0)
                r = gt.band_ramp(p)
                ok = (np.minimum(ma, mb) > -45.0)
                if ok.sum() < 3 or np.ptp(r[ok]) < 0.3:
                    continue
                w = 10 ** (np.minimum(ma, mb)[ok] / 20.0)
                A = np.stack([r[ok], np.ones(ok.sum())], axis=1) * w[:, None]
                g, _c = np.linalg.lstsq(A, (mb - ma)[ok] * w, rcond=None)[0]
                raw[p] = float(g)
            ps = sorted(raw)
            sm = {}
            for p in range(lo, hi + 1):
                near = [raw[q] for q in ps if abs(q - p) <= 4]
                sm[str(p)] = round(float(np.clip(np.median(near), 0.0, 16.0)), 2) if near else 0.0
            tilt[f"{a}>{b}"] = sm
        out[src] = {"excluded": excluded, "layers": stats, "tilt": tilt}
        print(f"colour {src}: {len(use)} ordinary takes used, {len(excluded)} excluded; "
              + "; ".join(f"{ly} {st['lufs_median']:.1f} LUFS b {st['b_median']:.1f}" for ly, st in stats.items()))
        for pair, sm in tilt.items():
            v = np.array(list(sm.values()))
            print(f"   tilt {pair}: median {np.median(v):.1f} dB (range {v.min():.1f}..{v.max():.1f})")
    save_calibration_section("colour", out)
    return out


def main(stages):
    stages = stages or ["iowa", "takes", "colour"]
    if "iowa" in stages:
        stage_iowa()
    cal = load_calibration()
    if "takes" in stages:
        stage_takes(cal)
    if "colour" in stages:
        stage_colour()


if __name__ == "__main__":
    main(sys.argv[1:])
