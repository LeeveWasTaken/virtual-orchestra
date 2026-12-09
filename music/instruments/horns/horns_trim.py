"""Measure the per-pitch level trim and the articulation gains by rendering the (untrimmed) instrument.

Sustain: momentary-max loudness of a 2 s unison note at velocity 96 on every semitone, lightly smoothed;
the trim flattens it, the sustain gain puts the median at the contract's -20 LUFS.
Staccato: same on every semitone; calibrated 3 dB under the sustain (a 0.2 s note in a 0.4 s loudness
window: the same instantaneous level as a held note reads about 3 dB lower).
"""
from __future__ import annotations

import numpy as np

from core.analysis import lufs_momentary_max
from core.events import NoteEvent

REF = -20.0
STAC_REL = -3.0


def _smooth(v: np.ndarray) -> np.ndarray:
    p = np.pad(v, 1, mode="edge")
    return (p[:-2] + 2 * p[1:-1] + p[2:]) / 4.0


ANCHOR_VELS = (40, 96, 120)


def measure_trim() -> dict:
    """Per-pitch trims at three dynamic anchors (velocity 40, 96, 120): at each anchor every semitone is brought
    to that anchor's median loudness (so the dynamic curve itself is untouched); the articulation gain then puts
    the sustain median at -20 LUFS for velocity 96 (staccato 3 dB under)."""
    from instrument import Horns
    h = Horns(calibrating=True)
    out = {"range_trim_db": {}, "range_trim_stac_db": {}, "art_gain_db": {}, "trim_raw_lufs": {}}
    for art, key, rel in (("sustain", "range_trim_db", 0.0), ("staccato", "range_trim_stac_db", STAC_REL)):
        lo, hi = h.ranges[art]
        ps = list(range(int(lo), int(hi) + 1))
        med96 = None
        for v in ANCHOR_VELS:
            L = np.array([lufs_momentary_max(h.render([NoteEvent(p, 0.0, 2.0, v, art)], seed=2)) for p in ps])
            Ls = _smooth(L)
            med = float(np.median(Ls))
            trim = np.clip(med - Ls, -9.0, 9.0)
            out[key][f"{v / 127.0:.4f}"] = {str(p): round(float(t), 2) for p, t in zip(ps, trim)}
            out["trim_raw_lufs"][f"{art}_{v}"] = {str(p): round(float(x), 2) for p, x in zip(ps, L)}
            if v == 96:
                med96 = med
            print(f"{art} vel {v}: raw {L.min():.1f}..{L.max():.1f} (spread {L.max() - L.min():.1f}, median {med:.1f})")
        out["art_gain_db"][art] = round(REF + rel - med96, 2)
        print(f"{art}: gain {out['art_gain_db'][art]:+.2f} dB")
    return out


TAU_GRID = [-1.0, -0.75, -0.5, -0.3, -0.15, 0.0, 0.1, 0.2, 0.35, 0.5, 0.65, 0.8, 0.9, 1.0]


def calibrate_tilt() -> dict:
    """Per sustain take: its native brass index BI and how BI moves under the tilt operator (a monotonic
    table over TAU_GRID, inverted at play time). Per root: the pp anchor (softest take) and the ff target
    (the same player's ff staccato at that root, 3-point smoothed over roots)."""
    from core import SR
    from core.theory import midi_to_hz
    from horns_dsp import tilt
    from horns_metrics import brass_index
    from horns_zones import load_zones, prepared
    out = {"tilt_grid": TAU_GRID, "tilt": {}, "bi_pp": {}, "bi_ff": {}}
    for z in load_zones():
        if z.art != "sus":
            continue
        f0 = midi_to_hz(z.nominal)
        x = np.asarray(prepared(z)[0], dtype=np.float64)[int(0.3 * SR):int(2.1 * SR)]
        bi0 = brass_index(x, f0, 0.05, 1.75)
        dbi = [brass_index(tilt(x, np.full(len(x), t), f0, f0), f0, 0.05, 1.75) - bi0 for t in TAU_GRID]
        i0 = TAU_GRID.index(0.0)
        dbi = np.array(dbi)
        dbi[i0:] = np.maximum.accumulate(dbi[i0:])                       # monotonic up
        dbi[:i0 + 1] = np.minimum.accumulate(dbi[:i0 + 1][::-1])[::-1]   # monotonic down
        out["tilt"][z.file] = {"bi": round(bi0, 2), "dbi": [round(float(v), 2) for v in dbi]}
        print(f"tilt sus {z.nominal} v{z.v}: BI {bi0:6.1f}  range {dbi[0]:+6.1f} .. {dbi[-1]:+6.1f} dB")
    pp = {}
    for z in load_zones():
        if z.art == "sus" and z.v == 1:
            pp[z.nominal] = out["tilt"][z.file]["bi"]
    top = {}
    for z in load_zones():
        if z.art == "stac" and z.v == z.n_layers:
            x = np.asarray(prepared(z)[0], dtype=np.float64)
            top.setdefault(z.nominal, []).append(brass_index(x, midi_to_hz(z.nominal), 0.03, 0.2))
    roots = sorted(top)
    raw = np.array([np.mean(top[r]) for r in roots])
    sm = np.array([raw[max(0, i - 1): i + 2].mean() for i in range(len(raw))])
    for r, v, rw in zip(roots, sm, raw):
        out["bi_ff"][str(r)] = round(float(v), 2)
        out["bi_pp"][str(r)] = round(float(pp[r]), 2)
        print(f"root {r}: BI pp {pp[r]:6.1f}   ff target {v:6.1f} (raw staccato ff {rw:6.1f})")
    return out
