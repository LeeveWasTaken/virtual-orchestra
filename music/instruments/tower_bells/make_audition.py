"""Render the current auditions of the tower_bells folder.

    python music/instruments/tower_bells/make_audition.py                 # both
    python music/instruments/tower_bells/make_audition.py church_bell     # one

Writes audition/<id>_v<N>.wav (+ _dry.wav, .png, .json). N = VERSIONS below (bump it when the instrument
changes; older PNG/JSON stay). Hall reverb at -6 dB (the tower bells sit far back, CONTRACT section 6).
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SR

from tower_bells_audition import church_audition, render_bed, render_with_bed, tubular_audition

VERSIONS = {"tubular_bells": 2, "church_bell": 3}


def main(ids):
    import instrument as tower
    for i in ids:
        inst = tower.INSTRUMENTS[i]()
        tag = f"v{VERSIONS[i]}"
        if i == "tubular_bells":
            ev, marks = tubular_audition(inst)
            meas = render_with_bed(inst, ev, marks, HERE / "audition", tag)
        else:
            ev, marks, bed = church_audition(inst)
            n = int((max(e.end for e in ev) + inst.tail) * SR) + 1
            meas = render_with_bed(inst, ev, marks, HERE / "audition", tag, bed=render_bed(bed, n),
                                   bed_info=f"cellos D2 A2 F3 (vel {[v for _, v in bed['notes']]}) from {bed['start']:.1f} s, "
                                            f"{bed['duration']:.0f} s, audition only")
        d = meas["dry"]
        print(f"{i} {tag}: {meas['seconds']:.1f}s  LUFS-I {d['lufs_integrated']:.1f}  M-max {d['lufs_momentary_max']:.1f}"
              f"  peak {d['peak_dbfs']:.1f}  TP {d['true_peak_dbtp']:.1f}  centroid {d['centroid_hz']:.0f}"
              f"  clicks {len(d['clicks'])}  limiter GR {d['limiter_gr_db']:.2f} dB")


if __name__ == "__main__":
    main(sys.argv[1:] or list(VERSIONS))
