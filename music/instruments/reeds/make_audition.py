"""Render the current auditions of the reeds folder.

    python music/instruments/reeds/make_audition.py               # all three
    python music/instruments/reeds/make_audition.py bagpipe       # one

Writes audition/<id>_v<N>.wav (+ _dry.wav, .png, .json) via core.audition.render_audition. N is the current
version of that instrument (VERSIONS below; bump it when the instrument changes, keep older PNG/JSON).
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core.audition import render_audition  # noqa: E402

import reeds_audition as A  # noqa: E402

VERSIONS = {"accordion": 1, "harmonica": 1, "bagpipe": 1}


def build(inst_id: str):
    import instrument as reeds
    inst = reeds.INSTRUMENTS[inst_id]()
    ev, marks = getattr(A, f"{inst_id}_audition")(inst)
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
