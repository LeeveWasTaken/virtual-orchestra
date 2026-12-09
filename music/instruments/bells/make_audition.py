"""Render the current auditions of the bells folder.

    python music/instruments/bells/make_audition.py              # all four
    python music/instruments/bells/make_audition.py celesta      # one

Writes audition/<id>_v<N>.wav (+ _dry.wav, .png, .json) via core.audition.render_audition. N is the current
version of that instrument (VERSIONS below; bump it when the instrument changes, keep older PNG/JSON).
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core.audition import render_audition

from bells_audition import struck_audition

VERSIONS = {"celesta": 4, "glockenspiel": 2, "music_box": 2, "coins": 2}


def build(inst_id: str):
    import instrument as bells
    inst = bells.INSTRUMENTS[inst_id]()
    if inst_id == "celesta":
        ev, marks = struck_audition(inst, sus="sustain", extra_short="staccato", ring="hit")
    elif inst_id == "glockenspiel":
        ev, marks = struck_audition(inst, sus="sustain", extra_short=None, ring="hit")
    elif inst_id == "music_box":
        ev, marks = struck_audition(inst, sus="hit", extra_short=None, ring=None)
    else:
        from bells_coins import coins_audition
        ev, marks = coins_audition(inst)
    return inst, ev, marks


def main(ids):
    for i in ids:
        inst, ev, marks = build(i)
        meas = render_audition(inst, ev, marks, HERE / "audition", tag=f"v{VERSIONS[i]}")
        d = meas["dry"]
        print(f"{i} v{VERSIONS[i]}: {meas['seconds']:.1f}s  LUFS-I {d['lufs_integrated']:.1f}  M-max {d['lufs_momentary_max']:.1f}"
              f"  peak {d['peak_dbfs']:.1f}  TP {d['true_peak_dbtp']:.1f}  centroid {d['centroid_hz']:.0f}  clicks {len(d['clicks'])}"
              f"  limiter GR {getattr(inst, 'last_gr_db', 0.0):.2f} dB")


if __name__ == "__main__":
    main(sys.argv[1:] or list(VERSIONS))
