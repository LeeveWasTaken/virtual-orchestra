"""Render the current auditions of the mallets folder.

    python music/instruments/mallets/make_audition.py               # all six
    python music/instruments/mallets/make_audition.py marimba       # one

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

from mallets_audition import chimes_audition, glass_audition, pan_audition, struck_audition, vibraphone_audition

VERSIONS = {"xylophone": 1, "marimba": 1, "vibraphone": 1, "steel_pan": 1, "hand_chimes": 1, "wine_glasses": 1}


def build(inst_id: str):
    import instrument as mallets
    inst = mallets.INSTRUMENTS[inst_id]()
    if inst_id == "xylophone":
        ev, marks = struck_audition(inst, mallets=["hard", "medium", "soft"])
    elif inst_id == "marimba":
        ev, marks = struck_audition(inst)
    elif inst_id == "steel_pan":
        ev, marks = pan_audition(inst)
    elif inst_id == "hand_chimes":
        ev, marks = chimes_audition(inst)
    elif inst_id == "wine_glasses":
        ev, marks = glass_audition(inst)
    else:
        ev, marks = vibraphone_audition(inst)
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
