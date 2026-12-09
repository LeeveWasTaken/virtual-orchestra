"""Closed-loop level calibration (pass 2 of timpani_calib.py): python music/instruments/timpani/timpani_calib.py rolls

  hit_trim_db[p]   residual per pitch after the per-sample loudness normalisation (pitch shift, brightness shelf,
                   crest trim): velocity-96 hits rendered with 3 seeds, averaged, pulled to REF_LUFS.
  roll_trim_db[p]  how far below a single stroke each roll stroke must sit so that the roll (whose strokes pile
                   up their ring) reaches the -20 LUFS reference at velocity 96. Two passes, 4 s rolls, 4 seeds each (a roll's loudest 400 ms varies with the random strokes).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core.analysis import lufs_momentary_max  # noqa: E402
from core.events import NoteEvent  # noqa: E402

CAL_PATH = HERE / "calibration.json"
ROLL_REF = -20.0


def tune_table(cal: dict) -> None:
    """For every zone and every pitch it can serve (after shifting its calibrated root to that pitch):
      tune_fix_cents["hit"][file][pitch]   residual of the principal on 0.03-0.6 s (the test window). Shifting a
                                           stroke a semitone or two also scales its glide in time, which moves the
                                           windowed pitch a few cents; this removes it.
      tune_fix_cents["ring"][file][pitch]  the same on 0.15-0.75 s: roll strokes use it, so that the drum rings in
                                           tune when a roll stops (its last strokes are then 0.1-0.15 s old).
      level_fix_db[file][pitch]            loudness lost/gained by shift, de-glide and notches (re lufs_m).
    Corrections beyond +-15 c (+-30 c for de-glided zones, whose early window holds part of the de-glide ramp)
    are not trusted (would mean a different line) and dropped."""
    import instrument as ti
    from core.analysis import measure_f0
    from core.theory import midi_to_hz
    cal["tune_fix_cents"] = {}
    cal["level_fix_db"] = {}
    CAL_PATH.write_text(json.dumps(cal, indent=1), encoding="utf-8", newline="\n")
    inst = ti.Timpani()
    table: dict = {"hit": {}, "ring": {}}
    lev: dict = {}
    for z in inst.zones:
        for p in range(ti.LO, ti.HI + 1):
            if not any(z.idx == q.idx for L in range(3) for roll in (False, True) for q in inst._pool(p, L, roll)):
                continue
            y = inst._shifted(z, p, fix=None)
            for kind, (a, b) in (("hit", (0.03, 0.6)), ("ring", (0.15, 0.75))):
                c = measure_f0(y, midi_to_hz(p), t0=a, t1=b)["cents"]
                if abs(c) <= (30.0 if z.deglide > 0 else 15.0):
                    table[kind].setdefault(z.name, {})[str(p)] = round(-c, 2)
            lev.setdefault(z.name, {})[str(p)] = round(z.lufs_m - lufs_momentary_max(y[: int(3.0 * 48000)]), 2)
    cal["tune_fix_cents"] = table
    cal["level_fix_db"] = lev
    CAL_PATH.write_text(json.dumps(cal, indent=1), encoding="utf-8", newline="\n")
    for kind in ("hit", "ring"):
        vals = [abs(v) for d in table[kind].values() for v in d.values()]
        print(f"tuning table {kind}: {len(vals)} (zone, pitch) pairs, median |fix| {np.median(vals):.2f} c, max {max(vals):.2f} c")
    vals = [abs(v) for d in lev.values() for v in d.values()]
    print(f"level table: median |fix| {np.median(vals):.2f} dB, max {max(vals):.2f} dB")


def calibrate_roll_cents(cal: dict, seeds: int = 11) -> None:
    """Roll tuning: the drum must ring in tune when the roll stops (its strokes' early parts are a few cents
    sharper - the same downward glide as a single stroke). Ring-out pitch (0.03-0.6 s after the end) of a 3 s
    roll at velocity 80, median of `seeds` renders (one ring-out scatters by up to +-13 c on G#3/A3)."""
    import instrument as ti
    from core.theory import midi_to_hz
    from timpani_measure import ringout_pitch
    rc = {str(p): 0.0 for p in range(ti.LO, ti.HI + 1)}
    cal["roll_cents"] = rc
    CAL_PATH.write_text(json.dumps(cal, indent=1), encoding="utf-8", newline="\n")
    inst = ti.Timpani()
    for p in range(ti.LO, ti.HI + 1):
        c = [ringout_pitch(inst.render([NoteEvent(p, 0.0, 3.0, 80, "roll", params={"damp": 2.0})], seed=1000 + s), 3.0,
                           midi_to_hz(p))["cents"] for s in range(seeds)]
        rc[str(p)] = round(-float(np.median(c)), 2)
    cal["roll_cents"] = rc
    CAL_PATH.write_text(json.dumps(cal, indent=1), encoding="utf-8", newline="\n")
    print("roll cents", rc)


def calibrate_rolls(passes: int = 2) -> None:
    import instrument as ti
    cal = json.loads(CAL_PATH.read_text(encoding="utf-8"))
    tune_table(cal)
    cal["hit_trim_db"] = {}
    CAL_PATH.write_text(json.dumps(cal, indent=1), encoding="utf-8", newline="\n")
    inst = ti.Timpani()
    hit = {}
    for p in range(ti.LO, ti.HI + 1):
        v = [lufs_momentary_max(inst.render([NoteEvent(p, 0.0, 2.0, 96, "hit")], seed=s)) for s in (1, 2, 3)]
        hit[str(p)] = round(ti.REF_LUFS - float(np.mean(v)), 2)
    cal["hit_trim_db"] = hit
    roll = {str(p): float(cal.get("roll_trim_db", {}).get(str(p), -9.0)) for p in range(ti.LO, ti.HI + 1)}
    for it in range(passes):
        cal["roll_trim_db"] = roll
        CAL_PATH.write_text(json.dumps(cal, indent=1), encoding="utf-8", newline="\n")
        inst = ti.Timpani()
        for p in range(ti.LO, ti.HI + 1):
            v = [lufs_momentary_max(inst.render([NoteEvent(p, 0.0, 4.0, 96, "roll")], seed=s)) for s in (1, 2, 3, 4)]
            roll[str(p)] = round(roll[str(p)] + ROLL_REF - float(np.mean(v)), 2)
        print(f"pass {it + 1}: roll trims", roll)
    cal["roll_trim_db"] = roll
    calibrate_roll_cents(cal)
    print("hit trims", hit)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "cents":
        calibrate_roll_cents(json.loads(CAL_PATH.read_text(encoding="utf-8")))
    else:
        calibrate_rolls()
