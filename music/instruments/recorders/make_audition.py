"""Render the current auditions of the recorders folder.

    python music/instruments/recorders/make_audition.py                    # the four recorders and the consort
    python music/instruments/recorders/make_audition.py recorder_alto      # one
    python music/instruments/recorders/make_audition.py --raw              # version 1 again: the recordings as they
                                                                           # are (tuned and levelled by one number each)

Writes audition/<id>_v<N>.wav (+ _dry.wav, .png, .json) via core.audition.render_audition, with the hall at the send
the README suggests. N is the current version (VERSION; bump it when the instruments change, keep older PNG/JSON).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core.audition import render_audition  # noqa: E402
from core.registry import create  # noqa: E402
from recorders_audition import IDS, Consort, consort_audition, solo_audition  # noqa: E402

VERSION = 5
RAW = dict(pitch_fix=False, level_fix=False, window=False, stac_body=99.0, align=False, graft=False,
           att_fix=False)                                                 # version 1 (recorders_tables.V1)


def main(argv):
    raw = "--raw" in argv
    ids = [a for a in argv if not a.startswith("--")] or IDS + ["recorder_consort"]
    opts = RAW if raw else {}
    tag = "v1" if raw else f"v{VERSION}"
    for i in ids:
        if i == "recorder_consort":
            inst = Consort(**opts)
            ev, marks = consort_audition()
        else:
            inst = create(i, **opts)
            ev, marks = solo_audition(inst)
        meas = render_audition(inst, ev, marks, HERE / "audition", tag=tag, wet_db=-11.0)
        d = meas["dry"]
        path = HERE / "audition" / f"{i}_{tag}.json"
        meas["notes"] = len(ev)
        path.write_text(json.dumps(meas, indent=1), encoding="utf-8", newline="\n")
        print(f"{i} {tag}: {meas['seconds']:.1f}s  {len(ev)} notes  LUFS-I {d['lufs_integrated']:.1f}  M-max {d['lufs_momentary_max']:.1f}"
              f"  peak {d['peak_dbfs']:.1f}  TP {d['true_peak_dbtp']:.1f}  centroid {d['centroid_hz']:.0f}  clicks {len(d['clicks'])}")


if __name__ == "__main__":
    main(sys.argv[1:])
