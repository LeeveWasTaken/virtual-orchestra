"""Solo violin, calibration pass 3: level trims measured on the rendered instrument.

Every semitone of every articulation is rendered alone (dry, no trims, no humanising) and its momentary-max
loudness (LUFS, 400 ms: the CONTRACT's measure) is compared with the loudness law:

    bowed (sustain, tremolo)    2 s note:  -20 LUFS at velocity 96, 36 x log10(d / d96) dB below it,
                                           40 x log10(d / d96) above (d = velocity / 127)
    one-shots (staccato, pizzicato)        the same law, SINGLE_DB lower for one note alone (a run of
                                           sixteenths fills the 400 ms window: README "Short notes")

per take (soft / loud), per recording (bowed: nearest or the other one used for a repeated note; one-shots:
each slot of the round-robin cycle) and at two or three dynamics. instrument.py interpolates the trims over
the dynamic.

Before the levels, the colour: at the dynamic where the instrument changes from the soft to the loud take
(velocity 66) every recording a pitch can sound with is rendered and the level of its band above the 8th
harmonic is measured (dB against the whole, 0.3 to 1.8 s of a 2 s note; one-shots: the first 0.3 s). The
pitch's colour is the mean of its nearest soft and loud recording; each recording gets the gain of its upper
band that puts it there ("colour" trims, at most +-COLOUR_TRIM_MAX dB; measured COLOUR_ROUNDS times, each
round correcting what the last left, because the shelf's slope moves the band by less than its gain). So
the take change and a repeated note's other recording are not a change of colour. Called by
solo_violin_calib.py.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core.analysis import lufs_momentary_max  # noqa: E402
from core.events import NoteEvent  # noqa: E402

REFERENCE = -20.0
SINGLE_DB = {"spic": -3.5, "pizz": -4.0}          # one short note alone against the law
BOWED_ART = {"sus": "sustain", "trem": "tremolo"}
SHORT_ART = {"spic": "staccato", "pizz": "pizzicato"}
VEL = {"p": (30, 64), "f": (68, 96, 127)}          # where each take is measured (it is used on its own side)
VEL_SHORT = {"p": (36, 64), "f": (68, 96, 127)}
V_SWITCH = 66
COLOUR_TRIM_MAX = 8.0
COLOUR_ROUNDS = 4


def colour(only: tuple = ()) -> dict:
    import instrument as I
    from core import SR
    from solo_violin_engine import hi_share
    out: dict = {}
    for fam, art in {**BOWED_ART, **SHORT_ART}.items():
        if only and fam not in only:
            continue
        bowed = fam in BOWED_ART
        lo, hi = I.SoloViolin.ranges[art]
        rows: dict = {}
        target: dict = {}
        for rnd in range(COLOUR_ROUNDS):
            meas: dict = {}
            cur = {"colour": {fam: rows}}
            for layer in ("p", "f"):
                for r in ((0, 1) if bowed else range(4)):
                    inst = (I.SoloViolin(trims=cur, layer=layer, rank=r, humanize=False) if bowed else
                            I.SoloViolin(trims=cur, layer=layer, slot=r, humanize=False, ceiling=False))
                    for p in range(int(lo), int(hi) + 1):
                        if bowed and r == 1 and inst._zone(fam, layer, p, 1)[1] == 0:
                            continue
                        y = inst.render([NoteEvent(p, 0.0, 2.0 if bowed else 0.25, V_SWITCH, art)], seed=1)
                        if not bowed and inst.used[0][4] != r:
                            continue
                        seg = y[int(0.3 * SR): int(1.8 * SR)] if bowed else y[: int(0.3 * SR)]
                        meas.setdefault(p, {})[f"{layer}{r}"] = 10 * np.log10(hi_share(seg, p) + 1e-12)
            if rnd == 0:                              # the pitch's colour: its nearest soft and loud recording
                target = {p: 0.5 * (m["p0"] + m["f0"]) for p, m in meas.items()}
            err = [abs(target[p] - v) for p, m in meas.items() for v in m.values()]
            print(f"  colour {fam} round {rnd}: mean |error| {np.mean(err):.2f} dB, worst {np.max(err):.2f}", flush=True)
            rows = {str(p): {k: round(float(np.clip(rows.get(str(p), {}).get(k, 0.0) + target[p] - v,
                                                    -COLOUR_TRIM_MAX, COLOUR_TRIM_MAX)), 2)
                             for k, v in m.items()} for p, m in meas.items()}
        out[fam] = rows
    return out


def measure(only: tuple = ()) -> dict:
    import instrument as I
    t0 = time.time()
    out: dict = {"colour": colour(only)}
    print(f"colour trims: {time.time() - t0:.0f} s", flush=True)
    base = {"colour": out["colour"]}
    for fam, art in BOWED_ART.items():
        if only and fam not in only:
            continue
        lo, hi = I.SoloViolin.ranges[art]
        rows: dict = {}
        for layer in ("p", "f"):
            for rank in (0, 1):
                inst = I.SoloViolin(trims=base, layer=layer, rank=rank, humanize=False)
                for p in range(int(lo), int(hi) + 1):
                    if rank == 1 and inst._zone(fam, layer, p, 1)[1] == 0:
                        continue                       # no second recording near enough
                    ds, db = [], []
                    for v in VEL[layer]:
                        y = inst.render([NoteEvent(p, 0.0, 2.0, v, art)], seed=1)
                        ds.append(round(v / 127.0, 4))
                        db.append(round(REFERENCE + float(I.level_db(v / 127.0)) - lufs_momentary_max(y), 2))
                    rows.setdefault(str(p), {})[f"{layer}{rank}"] = {"d": ds, "db": db}
        out[fam] = rows
        print(f"trims {fam}: {time.time() - t0:.0f} s", flush=True)
    for fam, art in SHORT_ART.items():
        if only and fam not in only:
            continue
        lo, hi = I.SoloViolin.ranges[art]
        rows = {}
        for layer in ("p", "f"):
            for slot in range(4):
                inst = I.SoloViolin(trims=base, layer=layer, slot=slot, humanize=False, ceiling=False)
                for p in range(int(lo), int(hi) + 1):
                    ds, db = [], []
                    for v in VEL_SHORT[layer]:
                        y = inst.render([NoteEvent(p, 0.0, 0.25, v, art)], seed=1)
                        if inst.used[0][4] != slot:    # the cycle of this pitch is shorter
                            break
                        ds.append(round(v / 127.0, 4))
                        db.append(round(REFERENCE + SINGLE_DB[fam] + float(I.level_db(v / 127.0)) - lufs_momentary_max(y), 2))
                    if ds:
                        rows.setdefault(str(p), {})[f"{layer}{slot}"] = {"d": ds, "db": db}
        out[fam] = rows
        print(f"trims {fam}: {time.time() - t0:.0f} s", flush=True)
    return out


def report(trims: dict) -> None:
    for fam, rows in trims["colour"].items():
        v = np.array([x for r in rows.values() for x in r.values()])
        print(f"colour {fam}: {len(v)} trims, {v.min():+.2f} .. {v.max():+.2f} dB, mean |trim| {np.abs(v).mean():.2f}")
    for fam, rows in trims.items():
        if fam == "colour":
            continue
        v = np.array([x for r in rows.values() for e in r.values() for x in e["db"]])
        print(f"{fam}: {len(v)} trims, {v.min():+.2f} .. {v.max():+.2f} dB, median {np.median(v):+.2f}")
