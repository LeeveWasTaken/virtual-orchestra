"""Render the small_percussion auditions (CONTRACT section 7):

    python music/instruments/small_percussion/make_audition.py              # current version (VERSION below)
    python music/instruments/small_percussion/make_audition.py v2 toms      # explicit tag / ids

For each id: every key alone at three dynamics (velocity 40, 80, 120), with its choke and its roll (a crescendo
and back), then a groove at 100 BPM that uses the sounds together (small_percussion_patterns.py). Writes
audition/<id>_<tag>.wav (hall), _dry.wav, .png (spectrogram + loudness, every key marked) and .json
(measurements) via core.audition.render_audition. The WAVs are git-ignored; PNG and JSON are committed.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core.audition import render_audition                       # noqa: E402

from instrument import INSTRUMENTS                              # noqa: E402
from small_percussion_patterns import BPM, GROOVES, demo        # noqa: E402

VERSION = "v1"


def audition_events(inst):
    ev, marks, t = demo(inst)
    t += 0.6
    marks.append((t, f"groove {BPM:.0f} BPM"))
    groove = GROOVES[inst.id](t0=t)
    return sorted(ev + groove, key=lambda e: (e.start, e.pitch)), marks, len(ev), len(groove)


def main(tag: str, ids: list[str]) -> None:
    out = HERE / "audition"
    for iid in ids:
        inst = INSTRUMENTS[iid]()
        ev, marks, n_demo, n_groove = audition_events(inst)
        meas = render_audition(inst, ev, marks, out, tag=tag)
        meas["events"] = {"every_key_alone": n_demo, "groove": n_groove}
        meas["bus_limiter_gain_reduction_db"] = round(float(inst.last_gain_reduction_db), 2)
        meas["levels"] = {k: {"name": v["name"], "hit_level_db": v.get("hit_level_db"), "roll_level_db": v.get("roll_level_db"),
                              "distinct_takes_per_layer": v.get("distinct_takes_per_layer")}
                          for k, v in inst.calibration().items()}
        (out / f"{iid}_{tag}.json").write_text(json.dumps(meas, indent=1), encoding="utf-8", newline="\n")
        d = meas["dry"]
        print(f"{iid} {tag}: {meas['seconds']:.1f} s, {len(ev)} events  M max {d['lufs_momentary_max']:.1f} LUFS  "
              f"int {d['lufs_integrated']:.1f}  peak {d['peak_dbfs']:.1f} dBFS  TP {d['true_peak_dbtp']:.1f}  "
              f"bus limiter {meas['bus_limiter_gain_reduction_db']:.1f} dB")


if __name__ == "__main__":
    tag = sys.argv[1] if len(sys.argv) > 1 else VERSION
    main(tag, sys.argv[2:] or list(INSTRUMENTS))
