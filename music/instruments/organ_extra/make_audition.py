"""Render the current auditions of the organ_extra folder.

    python music/instruments/organ_extra/make_audition.py                  # both
    python music/instruments/organ_extra/make_audition.py organ_chamber    # one

Writes audition/<id>_v<N>.wav (+ _dry.wav, .png, .json) via core.audition.render_audition. N is the current
version of that instrument (VERSIONS below; bump it when the instrument changes, keep older PNG/JSON). The WAVs
are git-ignored; the spectrogram and the measurements are committed.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core.audition import render_audition  # noqa: E402

from organ_extra_audition import chamber_audition, drawbar_audition  # noqa: E402

VERSIONS = {"organ_drawbar": 1, "organ_chamber": 1}


def build(inst_id: str):
    import instrument as organs
    inst = organs.INSTRUMENTS[inst_id]()
    if inst_id == "organ_drawbar":
        from organ_extra_drawbar import REGISTRATIONS
        ev, marks = drawbar_audition(inst, list(REGISTRATIONS))
    else:
        ev, marks = chamber_audition(inst)
    return inst, ev, marks


def main(ids):
    for i in ids:
        inst, ev, marks = build(i)
        meas = render_audition(inst, ev, marks, HERE / "audition", tag=f"v{VERSIONS[i]}")
        d = meas["dry"]
        print(f"{i} v{VERSIONS[i]}: {meas['seconds']:.1f}s  LUFS-I {d['lufs_integrated']:.1f}  M-max {d['lufs_momentary_max']:.1f}"
              f"  peak {d['peak_dbfs']:.1f}  TP {d['true_peak_dbtp']:.1f}  centroid {d['centroid_hz']:.0f}  clicks {len(d['clicks'])}"
              f"  leveller {getattr(inst, 'last_gain_reduction_db', 0.0):.2f} dB")


if __name__ == "__main__":
    main(sys.argv[1:] or list(VERSIONS))
