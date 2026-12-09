"""Measure and write calibration.json for the bells folder.

    python music/instruments/bells/bells_calibrate.py [celesta] [music_box] [glockenspiel] [coins]

celesta / music_box: per-pitch gain (dB) so that one note at velocity 96, 2 s, measures the reference
momentary-max loudness (mean of 3 strike seeds). glockenspiel: per-sample f0 (measured) and loudness trim.
coins: per-sample loudness trim + sweep timing for the mark-tree / bell-tree samples, and per-key trims.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np

from core.analysis import lufs_momentary_max
from core.events import NoteEvent

from bells_common import save_calibration_section

REFERENCE = -20.0


def per_pitch(inst, lo: int, hi: int, art: str, seeds=(0, 1, 2), target: float = REFERENCE) -> dict:
    out = {}
    for p in range(lo, hi + 1):
        v = np.mean([lufs_momentary_max(inst.render([NoteEvent(p, 0.0, 2.0, 96, art)], seed=s)) for s in seeds])
        out[str(p)] = round(float(target - v), 3)
    return out


def calibrate_celesta():
    from bells_celesta import HIGH, LOW, Celesta
    table = per_pitch(Celesta(calibrated=False, limiter=False), LOW, HIGH, "sustain")
    save_calibration_section("celesta_gain_db", table)
    print("celesta", table)


def calibrate_music_box():
    from bells_musicbox import HIGH, LOW, MusicBox
    table = per_pitch(MusicBox(calibrated=False, limiter=False), LOW, HIGH, "hit")
    save_calibration_section("music_box_gain_db", table)
    print("music_box", table)


def calibrate_glockenspiel():
    from bells_glock import measure_zones
    data = measure_zones()
    save_calibration_section("glockenspiel", data)
    for k, v in data["samples"].items():
        print(k, v)
    from bells_glock import Glockenspiel
    table = per_pitch(Glockenspiel(pitch_trim=False, limiter=False), 79, 108, "sustain")
    save_calibration_section("glockenspiel_pitch_trim_db", table)
    print("glock pitch trim", table)


def calibrate_coins():
    from bells_coins import measure_coin_samples, Coins, KEYMAP
    save_calibration_section("coins_samples", measure_coin_samples())
    inst = Coins(calibrated=False, limiter=False)
    trims = {}
    for k in KEYMAP:
        v = np.mean([lufs_momentary_max(inst.render([NoteEvent(k, 0.0, 2.0, 96, "hit")], seed=s)) for s in (0, 1, 2, 3)])
        trims[str(k)] = round(float(REFERENCE - v), 3)
    save_calibration_section("coins_key_trim_db", trims)
    print("coins", trims)


if __name__ == "__main__":
    which = sys.argv[1:] or ["celesta", "music_box", "glockenspiel", "coins"]
    for w in which:
        globals()["calibrate_" + w]()
