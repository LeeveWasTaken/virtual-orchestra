"""Measure the raw (uncalibrated) loudness of the synths across their range and write calibration.json.

    python music/instruments/synth/synth_calibrate.py            # the songwriter synths (lead, bass, keys, strings)
    python music/instruments/synth/synth_calibrate.py synth_keys # some of them
    python music/instruments/synth/synth_calibrate.py --dark     # the dark layer (synth_sub, synth_arp, synth_pad)

For each instrument (and each of its sounds): one 2 s note at velocity 96 every 3 semitones (plus the top note),
momentary-max loudness (CONTRACT section 5), power-averaged over 4 seeds. gain_db = target - measured,
interpolated linearly in pitch at render time.
Targets: -20 LUFS; -21 LUFS for synth_pad and synth_keys, -21.5 for synth_strings (they play chords of 6 to 10
notes; still inside the contract's +-2 dB). synth_sub and synth_bass:
-20 LUFS from E2 up; below it the target follows HALF of the instrument's natural K-weighted fall-off, so the
lowest notes get some, not all, of the energy a flat-LUFS calibration would pump into 20-40 Hz (keeps C1/D1 from
booming; see README).
Entries that are not re-measured are kept exactly as they are in the file. The dark layer's entries decide how The
Tithe sounds: re-measure them (--dark) only after a deliberate change to those three, and re-record the golden
outputs then. Re-run for the songwriter synths after any change to their sound. Takes about a minute.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402

from core.analysis import lufs_momentary_max  # noqa: E402
from core.events import NoteEvent  # noqa: E402
import instrument as I  # noqa: E402

TARGET = -20.0
SUB_LOW_RESTRAINT = 0.5
SEEDS = (0, 1, 2, 3)
# the chord players are calibrated 1 to 1.5 dB under the reference (inside the +-2 dB tolerance) so a full mf
# chord does not touch the bus safety limiter
TARGET_OFFSET = {"synth_pad": -1.0, "synth_keys": -1.0, "synth_strings": -1.5}
DARK = (("synth_sub", "sub"), ("synth_arp", "arp"), ("synth_pad", "pad"))
SONG = ("synth_lead", "synth_bass", "synth_keys", "synth_strings")
LOW_RESTRAINT = ("synth_sub", "synth_bass")


def measure(inst, art, lo, hi):
    ps = list(range(int(lo), int(hi) + 1, 3))
    if ps[-1] != int(hi):
        ps.append(int(hi))
    raw = []
    for p in ps:   # power-average over 4 seeds: the per-note drift/beating moves single renders by ~1 dB
        v = [lufs_momentary_max(inst.render([NoteEvent(p, 0.0, 2.0, 96, art)], seed=sd)) for sd in SEEDS]
        raw.append(10 * np.log10(np.mean(10 ** (np.array(v) / 10))))
    return ps, raw


def entry(iid: str, inst, art: str) -> dict:
    lo, hi = inst.ranges[art]
    ps, raw = measure(inst, art, lo, hi)
    raw = np.array(raw)
    tgt = np.full(len(ps), TARGET + TARGET_OFFSET.get(iid, 0.0))
    if iid in LOW_RESTRAINT:
        ref = float(np.interp(40, ps, raw))
        tgt = TARGET - SUB_LOW_RESTRAINT * np.maximum(0.0, ref - raw) * (np.array(ps) < 40)
    gain = tgt - raw
    print(f"{iid}{' ' + inst.sound if hasattr(inst, 'sound') else ''}: raw {raw.min():.1f}..{raw.max():.1f} LUFS, "
          f"gain {gain.min():+.1f}..{gain.max():+.1f} dB")
    return {"pitch": ps, "gain_db": [round(float(g), 3) for g in gain],
            "raw_lufs": [round(float(r), 2) for r in raw], "target_lufs": [round(float(x), 2) for x in tgt]}


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    dark = "--dark" in args
    names = [a for a in args if not a.startswith("--")]
    try:
        out = json.loads(I.CAL_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        out = {}
    if dark:
        for iid, art in DARK:
            if names and iid not in names:
                continue
            out[iid] = entry(iid, I.INSTRUMENTS[iid](calibrated=False, limiter=False), art)
    else:
        for iid in SONG:
            if names and iid not in names:
                continue
            sounds = {}
            for snd in I.INSTRUMENTS[iid]().SOUNDS:
                sounds[snd] = entry(iid, I.INSTRUMENTS[iid](calibrated=False, limiter=False, sound=snd), "sustain")
            out[iid] = {"sounds": sounds}
    I.CAL_PATH.write_text(json.dumps(out, indent=1), encoding="utf-8", newline="\n")
    print("wrote", I.CAL_PATH)


if __name__ == "__main__":
    main()
