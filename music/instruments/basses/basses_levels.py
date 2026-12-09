"""Second calibration stage: per-key loudness trim and spectral-shape correction of the finished instrument.

    python music/instruments/basses/basses_levels.py      # after basses_calib.py; ~30 s, 2 processes

Every recording is already normalised (calibration.json "lufs"), but a note is a mix of several of them
(layers, desks, a tremolo body under a real tremolo), shifted up to 2-4 semitones, with its fundamental
levelled: what comes out still varies a few dB from key to key. This renders every key of every
articulation at velocity 96 with the trims switched off, measures the momentary-max loudness (the contract's
metric) and stores, per articulation and key, the dB that brings it to the articulation's median
(clipped to +-5 dB, lightly smoothed over neighbouring keys). Written into calibration.json as "key_trim_db".

It also measures each key's timbre (basses_timbre: the profile of partials 2..6 and the third-octave
envelope from 6 f0 up, both shape only) and stores the correction towards the Gaussian-smoothed (sigma 3
semitones) timbre of the neighbouring keys, 70 %, at most +-6 dB ("key_shape_db"). Zone changes otherwise
make the timbre jump from one key to the next: two recordings shifted in opposite directions move their
body resonances apart.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np

from core.analysis import lufs_momentary_max
from core.events import NoteEvent

from basses_timbre import BANDS, envelope_sel, views

CAL_PATH = HERE / "calibration.json"
ARTS = ("sustain", "tremolo", "staccato", "pizzicato")


def measure(args) -> tuple:
    art, with_shape = args
    from instrument import Basses
    inst = Basses(trim=False, shape=with_shape)
    lo, hi = inst.ranges[art]
    short = art in ("staccato", "pizzicato")
    out, shapes = {}, {}
    for p in range(lo, hi + 1):
        vals, pp, env = [], [], []
        for sd in ((2, 5, 9) if short else (2,)):
            y = inst.render([NoteEvent(p, 0.0, 0.5 if short else 2.0, 96, art)], seed=sd)
            vals.append(lufs_momentary_max(y))
            a, b = views(y, p, short)
            pp.append(a)
            env.append(b)
        out[p] = float(np.mean(vals))
        shapes[p] = (np.mean(pp, axis=0), np.mean(env, axis=0))
    return out, shapes


def shape_corrections(shapes: dict) -> dict:
    """{key: {"partials": dB for partials 2..6, "envelope": dB per third-octave band}}: 70 % of the way to
    the Gaussian-weighted (sigma 3 semitones) mean of the neighbouring keys, at most +-6 dB, mean 0."""
    keys = sorted(shapes)
    w_of = lambda p: np.array([np.exp(-0.5 * ((q - p) / 3.0) ** 2) for q in keys])
    out = {}
    for p in keys:
        w = w_of(p)
        tp = sum(wi * shapes[q][0] for wi, q in zip(w, keys)) / w.sum()
        cp = np.clip(0.7 * (tp - shapes[p][0]), -6.0, 6.0)
        cp -= cp.mean()
        sel = envelope_sel(p)
        ce = np.zeros(len(BANDS))
        if sel.sum() >= 3:
            norm = {q: shapes[q][1][sel] - shapes[q][1][sel].mean() for q in keys}
            te = sum(wi * norm[q] for wi, q in zip(w, keys)) / w.sum()
            ce[sel] = np.clip(0.7 * (te - norm[p]), -6.0, 6.0)
            ce[sel] -= ce[sel].mean()
            ce = np.convolve(np.pad(ce, 1, mode="edge"), [0.25, 0.5, 0.25], mode="valid")
            ce[:int(np.argmax(sel))] = 0.0
        out[p] = {"partials": [round(float(x), 2) for x in cp], "envelope": [round(float(x), 2) for x in ce]}
    return out


def main():
    from multiprocessing import Pool
    # pass 1: timbre corrections, measured with nothing applied
    with Pool(2) as pool:
        res = pool.map(measure, [(a, False) for a in ARTS])
    shapes = {art: {str(k): v for k, v in shape_corrections(sh).items()} for art, (lv, sh) in zip(ARTS, res)}
    data = json.loads(CAL_PATH.read_text(encoding="utf-8"))
    data["key_shape_db"] = shapes
    data["key_shape_bands_hz"] = [round(float(b), 1) for b in BANDS]
    CAL_PATH.write_text(json.dumps(data, indent=1), encoding="utf-8", newline="\n")
    # pass 2: loudness trims, measured with the timbre corrections in place
    with Pool(2) as pool:
        res = pool.map(measure, [(a, True) for a in ARTS])
    trims = {}
    for art, (lv, sh) in zip(ARTS, res):
        keys = sorted(lv)
        v = np.array([lv[k] for k in keys])
        t = np.clip(np.median(v) - v, -5.0, 5.0)
        t = np.convolve(np.pad(t, 1, mode="edge"), [0.25, 0.5, 0.25], mode="valid")   # neighbours share zones
        trims[art] = {str(k): round(float(x), 2) for k, x in zip(keys, t)}
        print(f"{art:10s} spread before {v.max() - v.min():.1f} dB  median {np.median(v):.1f} LUFS  "
              f"trim {t.min():+.1f}..{t.max():+.1f}")
    data = json.loads(CAL_PATH.read_text(encoding="utf-8"))
    data["key_trim_db"] = trims
    data["_doc_key_trim"] = ("per articulation and MIDI key, dB added to every note (basses_levels.py): brings "
                             "the rendered momentary-max loudness at velocity 96 to the articulation's median")
    CAL_PATH.write_text(json.dumps(data, indent=1), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
