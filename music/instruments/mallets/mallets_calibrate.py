"""Calibrate the mallets folder: writes calibration.json (committed).

    python music/instruments/mallets/mallets_calibrate.py            # everything (takes, dynamics, trims)
    python music/instruments/mallets/mallets_calibrate.py takes      # stage 1 only
    python music/instruments/mallets/mallets_calibrate.py trims      # stage 3 only (needs stage 1)
    python music/instruments/mallets/mallets_calibrate.py trims marimba   # stage 3 for one id
    python music/instruments/mallets/mallets_calibrate.py steel_pan       # one of steel_pan, hand_chimes, wine_glasses

Stage 1  "takes": every sample's pitch (core.analysis.measure_f0 on the processed take), loudness (momentary
         max), peak, brightness, length, noise floor; the alignment of a bar's layers and their correlation.
Stage 2  "dyn": per instrument and mallet, the natural loudness of each recorded layer relative to the loudest
         (median over bars) and from it the slope of the velocity law below velocity 96 (dB per unit of d), so
         that the law reproduces the recorded pp -> ff difference between the layer positions.
Stage 3  "trims": residual level trims measured on the RENDERED instrument at velocity 96 (hits at every
         semitone for the nearest and the second-nearest bar, rolls and bowed notes every 2nd semitone), so
         every pitch lands on the -20 LUFS reference after pitch-shifting and layer crossfades.

Stages 1-3 are xylophone, marimba and vibraphone. steel_pan, hand_chimes and wine_glasses each have one stage of
their own (their takes, then their trims: mallets_pan.calibrate, mallets_chimes.calibrate, mallets_glass.calibrate),
written to a section of calibration.json named after the id. Without arguments everything is calibrated.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np

from mallets_common import load_calibration, save_calibration_section
from mallets_takes import LAYER_POS, inventory, measure_all

S_HI = 6.0                        # dB per unit d above velocity 96 (= mallets_player.MalletInstrument.S_HI)
D_REF = 96.0 / 127.0


def stage_takes() -> dict:
    data = measure_all()
    save_calibration_section("takes", data)
    worst = max(abs(v["cents"]) for v in data["takes"].values())
    print(f"takes: {len(data['takes'])} measured (raw tuning up to {worst:.1f} cents, corrected), "
          f"{len(data['pairs'])} layer pairs")
    return data


def stage_dyn(data: dict) -> dict:
    """Natural layer loudness (re the loudest layer of the same bar) -> slope below velocity 96."""
    out: dict = {}
    takes = inventory()
    meas = data["takes"]
    groups: dict = {}
    for t in takes:
        if not t.bowed:
            groups.setdefault((t.inst, t.mallet), {}).setdefault(t.bar, {})[t.layer] = meas[t.key]["lufs_mmax"]
    for (inst, mallet), bars in groups.items():
        layers = sorted({ly for b in bars.values() for ly in b}, key=lambda ly: LAYER_POS[inst][ly])
        top = layers[-1]
        rel = {ly: float(np.median([b[ly] - b[top] for b in bars.values() if ly in b and top in b])) for ly in layers}
        lo = layers[0]
        p_lo, p_top = LAYER_POS[inst][lo], LAYER_POS[inst][top]
        nat = -rel[lo]                                     # recorded pp -> ff difference (dB)
        # law: L(d) = S_LO (d - D_REF) below D_REF, S_HI (d - D_REF) above. Solve L(p_top) - L(p_lo) = nat.
        if p_top >= D_REF:
            s_lo = (nat - S_HI * (p_top - D_REF)) / (D_REF - p_lo)
        else:
            s_lo = nat / (p_top - p_lo)
        s_lo = float(np.clip(s_lo, 18.0, 40.0))
        out.setdefault(inst, {})[mallet] = {"layer_rel_db": {k: round(v, 2) for k, v in rel.items()},
                                            "natural_range_db": round(nat, 2), "s_lo": round(s_lo, 2), "s_hi": S_HI}
    # loudness of the mallets against each other at their shared layers (mallet trim, xylophone and vibraphone)
    for inst, ref_m in (("xylophone", "hard"), ("vibraphone", "soft")):
        by = {}
        for t in takes:
            if t.inst == inst and not t.bowed:
                by.setdefault((t.bar, t.layer), {})[t.mallet] = meas[t.key]["lufs_mmax"]
        for m in out[inst]:
            diffs = [v[m] - v[ref_m] for v in by.values() if m in v and ref_m in v]
            out[inst][m]["natural_vs_" + ref_m + "_db"] = round(float(np.median(diffs)), 2) if diffs else 0.0
    save_calibration_section("dyn", out)
    for inst, ms in out.items():
        for m, v in ms.items():
            print(f"dyn {inst}/{m}: layers {v['layer_rel_db']}  natural range {v['natural_range_db']:.1f} dB  "
                  f"-> slope below vel 96: {v['s_lo']:.1f} dB/unit d")
    return out


def stage_trims(ids=("xylophone", "marimba", "vibraphone")) -> dict:
    from core.analysis import lufs_momentary_max
    from core.events import NoteEvent
    import instrument as mallets
    out: dict = dict(load_calibration().get("trims", {}))
    for iid in ids:
        inst = mallets.INSTRUMENTS[iid](trims=False, humanize=False, limiter=False)
        # rolls: strokes with their humanised timing (exactly periodic strokes add with a FIXED phase relation and
        # would bias the level by several dB at some pitches); mean over 4 seeds
        insth = mallets.INSTRUMENTS[iid](trims=False, humanize=True, limiter=False)
        lo, hi = inst.ranges["hit"]
        res: dict = {}
        for mallet in inst.MALLETS:
            mt = inst.mallet_trim.get(mallet, 0.0)      # a softer mallet stays softer: target -20 + its trim
            hit = {"0": {}, "1": {}}
            for p in range(int(lo), int(hi) + 1):
                for rank in (0, 1):
                    y = inst.render([NoteEvent(p, 0.0, 2.0, 96, "hit", params={"mallet": mallet, "rank": rank})], seed=0)
                    hit[str(rank)][str(p)] = round(-20.0 + mt - lufs_momentary_max(y), 2)
            res[mallet] = {"hit": hit}
            if "roll" in inst.ranges:
                roll = {}
                for p in list(range(int(lo), int(hi) + 1, 2)) + [int(hi)]:
                    ls = [lufs_momentary_max(insth.render([NoteEvent(p, 0.0, 2.0, 96, "roll", params={"mallet": mallet})], seed=s))
                          for s in range(4)]
                    roll[str(p)] = round(-20.0 + mt - float(np.mean(ls)), 2)
                res[mallet]["roll"] = roll
            v = np.array(list(hit["0"].values()))
            print(f"trims {iid}/{mallet} (mallet trim {mt:+.1f} dB): hit {v.min():+.1f}..{v.max():+.1f} dB"
                  + (f", roll {min(res[mallet]['roll'].values()):+.1f}..{max(res[mallet]['roll'].values()):+.1f} dB"
                     if "roll" in res[mallet] else ""))
        if "bowed" in inst.ranges:
            lo_b, hi_b = inst.ranges["bowed"]
            bowed = {}
            for p in range(int(lo_b), int(hi_b) + 1):
                y = inst.render([NoteEvent(p, 0.0, 2.0, 96, "bowed")], seed=0)
                bowed[str(p)] = round(-20.0 - lufs_momentary_max(y), 2)
            res["bow"] = {"bowed": bowed}
            print(f"trims {iid}/bowed: {min(bowed.values()):+.1f}..{max(bowed.values()):+.1f} dB")
        out[iid] = res
    save_calibration_section("trims", out)
    return out


def main(stages):
    if "takes" in stages:
        data = stage_takes()
    elif "dyn" in stages:
        data = load_calibration()["takes"]
    if "dyn" in stages:
        stage_dyn(data)
    if "trims" in stages:
        ids = [s for s in stages if s in ("xylophone", "marimba", "vibraphone")]
        stage_trims(ids or ("xylophone", "marimba", "vibraphone"))
    for name, module in MORE.items():
        if name in stages:
            __import__(module).calibrate(save_calibration_section)


MORE = {"steel_pan": "mallets_pan", "hand_chimes": "mallets_chimes", "wine_glasses": "mallets_glass"}

if __name__ == "__main__":
    main(sys.argv[1:] or ["takes", "dyn", "trims", *MORE])
