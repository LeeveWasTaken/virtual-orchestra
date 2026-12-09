"""Measure every zone of cymbals_fx_catalog and write calibration.json (committed).

    python music/instruments/cymbals_fx/cymbals_fx_calibrate.py          # zones + key trims
    python music/instruments/cymbals_fx/cymbals_fx_calibrate.py --trims  # only re-measure the key trims

Per zone: tuning shift (semitones, from the catalog's tune rule), onset (s, after the shift), loudness
trim to -20 LUFS momentary-max, 50 ms-RMS peak time (crescendo samples), sustain offset/level (rolls),
K-weighted band spectrum and HF share (for the velocity darkening), and `end` (s): where the decay meets the
recording's noise floor (+10 dB) - the player fades out there instead of playing hiss.
Key trims: each key/articulation is rendered at velocity 96 (swells and rolls 2.5 s, chokes 0.5 s,
downlifter 2.0 s) over several seeds and trimmed so its momentary-max loudness is -20 LUFS.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np

from core import SR
from core.analysis import loudness_curve, lufs_momentary_max
from core.samples import load_sample
from core.theory import hz_to_midi, midi_to_hz

import cymbals_fx_catalog as cat
from cymbals_fx_dsp import (band_powers, repair_dropouts, centroid_table, hf_share_db, lib_path, mono, peak_time_50ms,
                            prepared, rms_env)

CAL_PATH = HERE / "calibration.json"
REF = -20.0


def strongest_partial(m, f_lo, f_hi, t0, t1):
    seg = m[int(t0 * SR): int(t1 * SR)]
    seg = seg - seg.mean()
    nfft = 1 << int(np.ceil(np.log2(len(seg) * 8)))
    sp = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), nfft))
    f = np.fft.rfftfreq(nfft, 1 / SR)
    i0, i1 = np.searchsorted(f, f_lo), np.searchsorted(f, f_hi)
    i = i0 + int(np.argmax(sp[i0:i1]))
    a, b, c = np.log(sp[i - 1:i + 2] + 1e-20)
    p = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
    return float((i + p) * SR / nfft)


def tune_shift(zd) -> tuple[float, dict]:
    rule = zd["tune"]
    if rule is None:
        return 0.0, {}
    if rule[0] == "fixed":
        return float(rule[1]), {"rule": "fixed"}
    m = mono(load_sample(lib_path(zd["lib"], zd["rel"])))
    if rule[0] == "partial":
        _, f_near, f_tgt, t0, t1 = rule
        hz = strongest_partial(m, f_near * 2 ** (-1.5 / 12), f_near * 2 ** (1.5 / 12), t0, t1)
        return float(12 * np.log2(f_tgt / hz)), {"rule": "partial", "measured_hz": round(hz, 2), "target_hz": f_tgt}
    if rule[0] == "strong_dfa":
        _, t0, t1 = rule
        hz = strongest_partial(m, 60.0, 1000.0, t0, t1)
        mid = hz_to_midi(hz)
        cands = [k for k in range(int(mid) - 3, int(mid) + 4) if k % 12 in (2, 5, 9)]
        tgt = min(cands, key=lambda k: abs(k - mid))
        return float(tgt - mid), {"rule": "strong_dfa", "measured_hz": round(hz, 2), "target_hz": round(midi_to_hz(tgt), 2)}
    raise ValueError(rule)


def onset_of(m) -> float:
    t, e = rms_env(m, 0.001, 0.0005)
    edb = 20 * np.log10(e + 1e-12)
    i = int(np.nonzero(edb > edb.max() - 40)[0][0])
    return max(0.0, float(t[i]) - 0.0015)


def floor_end(m, t_peak: float) -> tuple[float, float]:
    """(end s, floor dBFS): last time the 100 ms envelope is >= 10 dB above the noise floor."""
    t, e = rms_env(m, 0.1, 0.05)
    edb = 20 * np.log10(e + 1e-12)
    after = edb[t >= t_peak]
    floor = max(float(np.percentile(after, 3)), -110.0)
    above = np.nonzero(edb > floor + 10)[0]
    end = float(t[above[-1]]) + 0.3 if len(above) else float(t[-1])
    return min(end, len(m) / SR), floor


def measure_zone(zd) -> dict:
    shift, tinfo = tune_shift(zd)
    x = np.asarray(prepared(zd["lib"], zd["rel"], shift, zd.get("hp")), dtype=np.float64)
    m = mono(x)
    out = {"shift": round(shift, 4), "tune": tinfo, "len": round(len(m) / SR, 3)}
    gaps = []
    for rel in [zd["rel"]] + ([zd["release"]] if "release" in zd else []):
        _, g = repair_dropouts(load_sample(lib_path(zd["lib"], rel)))
        gaps += [(Path(rel).name, round(a / SR, 3), round((b - a) / SR * 1000, 1)) for a, b in g]
    if gaps:
        out["repaired_dropouts"] = gaps
    kind = zd["kind"]
    if kind in ("hit", "rev"):
        on = onset_of(m)
        y = x[int(on * SR):]
        my = mono(y)
        lm = lufs_momentary_max(y)
        pk = float(np.abs(y).max())
        tpk = peak_time_50ms(y[: int(3 * SR)])
        end, floor = floor_end(my, tpk)
        out.update(onset=round(on, 4), lufs=round(lm, 2), gain_db=round(REF - lm, 2),
                   crest_db=round(20 * np.log10(pk) - lm, 2), end=round(end, 3), floor_db=round(floor, 1),
                   bands=[round(v, 6) for v in band_powers(my[: int(1.0 * SR)])],
                   hf_db=round(hf_share_db(my[: int(1.0 * SR)]), 2), peak_t=round(tpk, 3))
        if zd.get("bright"):
            out["cen_table"] = centroid_table(my[: int(1.0 * SR)], zd["shelf_hz"])
    elif kind == "cresc":
        P = peak_time_50ms(x)
        lm = lufs_momentary_max(x)
        on = onset_of(m)
        end, floor = floor_end(m, P)
        a, b = int(max(0, P - 0.5) * SR), int((P + 0.5) * SR)
        out.update(onset=round(on, 4), peak_t=round(P, 4), lufs=round(lm, 2), gain_db=round(REF - lm, 2),
                   end=round(end, 3), floor_db=round(floor, 1), bands=[round(v, 6) for v in band_powers(m[a:b])],
                   hf_db=round(hf_share_db(m[a:b]), 2))
    elif kind == "roll":
        t, lk = loudness_curve(x, 0.4, 0.1)
        sus = lk[(t > 2.0) & (t < len(m) / SR - 1.0)]
        sus_l = float(np.median(sus))
        tt, e = rms_env(m, 0.2, 0.01)
        edb = 20 * np.log10(e + 1e-12)
        med_db = float(np.median(edb[(tt > 2.0) & (tt < tt[-1] - 1.0)]))
        i = int(np.nonzero(edb >= med_db - 3.0)[0][0])
        sus_off = max(0.0, float(tt[i]) - 0.15)
        sus_rms = 10 ** (med_db / 20)
        r = np.asarray(prepared(zd["lib"], zd["release"], shift, zd.get("hp")), dtype=np.float64)
        rm = mono(r)
        rel_rms0 = float(np.sqrt(np.mean(rm[: int(0.15 * SR)] ** 2)))
        g = REF - sus_l
        g_rel = g + float(np.clip(20 * np.log10(sus_rms / max(rel_rms0, 1e-9)), -6, 6))
        rend, rfloor = floor_end(rm, 0.0)
        a = int(sus_off * SR)
        out.update(sus_off=round(sus_off, 3), sus_lufs=round(sus_l, 2), gain_db=round(g, 2), rel_gain_db=round(g_rel, 2),
                   rel_end=round(rend, 3), rel_floor_db=round(rfloor, 1),
                   bands=[round(v, 6) for v in band_powers(m[a: a + 2 * SR])], hf_db=round(hf_share_db(m[a: a + 2 * SR]), 2))
    return out


def measure_zones() -> dict:
    zones = {}
    for gname, lst in cat.GROUPS.items():
        for zd in lst:
            zid = cat.zone_id(zd)
            zones[zid] = measure_zone(zd)
            print(f"{gname:13s} {Path(zd['rel']).name:42s} " + " ".join(
                f"{k}={v}" for k, v in zones[zid].items() if k not in ("bands", "tune", "cen_table", "repaired_dropouts")) + f" {zones[zid].get('tune', '')}")
    return zones


TRIM_CASES = {  # (instrument, key, articulation, duration)
    "cymbals": [(49, "hit", 2.0), (49, "choke", 0.5), (51, "hit", 2.0), (51, "roll", 2.5), (51, "swell", 2.5),
                (53, "hit", 2.0), (52, "hit", 2.0), (52, "swell", 2.5), (54, "hit", 2.0)],
    "fx": [(60, "swell", 2.5), (61, "swell", 2.5), (36, "hit", 2.0), (38, "hit", 2.0), (40, "hit", 2.0)],
}


def measure_trims(cal: dict, rounds: int = 2) -> dict:
    import importlib
    from core.events import NoteEvent
    trims = dict(cal.get("key_trim_db", {}))
    for _ in range(rounds):
        cal["key_trim_db"] = trims
        CAL_PATH.write_text(json.dumps(cal, indent=1), encoding="utf-8", newline="\n")
        inst_mod = importlib.import_module("instrument")
        importlib.reload(inst_mod)
        for iid, cases in TRIM_CASES.items():
            inst = inst_mod.INSTRUMENTS[iid]()
            for key, art, dur in cases:
                vals = [lufs_momentary_max(inst.render([NoteEvent(key, 0.0, dur, 96, art)], seed=s)) for s in range(4)]
                v = float(np.mean(vals))
                k = f"{iid}:{key}:{art}"
                trims[k] = round(trims.get(k, 0.0) + (REF - v), 2)
                print(f"trim {k:22s} measured {v:6.2f} (spread {max(vals) - min(vals):.2f}) -> trim {trims[k]:+.2f}")
    cal["key_trim_db"] = trims
    return cal


def main():
    if "--trims" in sys.argv and CAL_PATH.exists():
        cal = json.loads(CAL_PATH.read_text(encoding="utf-8"))
    else:
        old = json.loads(CAL_PATH.read_text(encoding="utf-8")) if CAL_PATH.exists() else {}
        cal = {"_doc": "written by cymbals_fx_calibrate.py; see README", "zones": measure_zones(),
               "key_trim_db": old.get("key_trim_db", {})}
        CAL_PATH.write_text(json.dumps(cal, indent=1), encoding="utf-8", newline="\n")
    if "--zones" not in sys.argv:
        cal = measure_trims(cal)
    CAL_PATH.write_text(json.dumps(cal, indent=1), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
