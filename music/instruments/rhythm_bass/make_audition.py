"""Render the current auditions of the rhythm_bass folder.

    python music/instruments/rhythm_bass/make_audition.py                    # all three
    python music/instruments/rhythm_bass/make_audition.py bass_upright       # one

Writes audition/<id>_v<N>.wav (+ _dry.wav, .png, .json) via core.audition.render_audition. N is the current
version of that instrument (VERSIONS below; bump it when the instrument changes, keep older PNG/JSON).
A bass sits dry in a mix: the "wet" file has the hall at -20 dB (the default audition level is -11).
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core.audition import render_audition

from rhythm_bass_audition import bass_audition

VERSIONS = {"bass_electric": 1, "bass_electric_pick": 1, "bass_upright": 1}
SUSTAIN = {"bass_electric": "sustain", "bass_electric_pick": "sustain", "bass_upright": "pizzicato"}


def build(inst_id: str):
    import instrument as rhythm_bass
    inst = rhythm_bass.INSTRUMENTS[inst_id]()
    ev, marks = bass_audition(inst, SUSTAIN[inst_id], bowed=inst_id == "bass_upright")
    return inst, ev, marks


def main(ids):
    for i in ids:
        inst, ev, marks = build(i)
        meas = render_audition(inst, ev, marks, HERE / "audition", tag=f"v{VERSIONS[i]}", wet_db=-20.0)
        d = meas["dry"]
        print(f"{i} v{VERSIONS[i]}: {meas['seconds']:.1f}s  {len(ev)} notes  LUFS-I {d['lufs_integrated']:.1f}  M-max {d['lufs_momentary_max']:.1f}"
              f"  peak {d['peak_dbfs']:.1f}  TP {d['true_peak_dbtp']:.1f}  centroid {d['centroid_hz']:.0f}  clicks {len(d['clicks'])}"
              f"  bands {' '.join(f'{k} {v:.1f}' for k, v in d['bands_db'].items())}  limiter GR {getattr(inst, 'last_gr_db', 0.0):.2f} dB")


if __name__ == "__main__":
    main(sys.argv[1:] or list(VERSIONS))
