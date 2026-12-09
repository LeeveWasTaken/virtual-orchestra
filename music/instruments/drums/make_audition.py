"""Render the drums auditions (CONTRACT section 7):

    python music/instruments/drums/make_audition.py            # current version (VERSION below)
    python music/instruments/drums/make_audition.py v2 taiko   # explicit tag / ids

For each id: every key and articulation (two hits, a crescendo roll, a choke), a velocity ramp per key
(12 hits, v15..125), then the groove at 96 BPM (drums_patterns.py). Writes audition/<id>_<tag>.wav (hall),
_dry.wav, .png (spectrogram + loudness) and .json (measurements) via core.audition.render_audition.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core.audition import render_audition           # noqa: E402

from drums_patterns import GROOVES, demo, velocity_ramp   # noqa: E402
from instrument import INSTRUMENTS                  # noqa: E402

VERSION = "v5"


def audition_events(inst):
    ev, marks, t = demo(inst.KEYMAP)
    e2, m2, t = velocity_ramp(list(inst.KEYMAP), t + 0.5)
    ev += e2
    marks += m2
    t += 0.5
    marks.append((t, "groove 96 BPM"))
    ev += GROOVES[inst.id](t0=t)
    return sorted(ev, key=lambda e: e.start), marks


def clicks_outside_strokes(wav, ev) -> list:
    """find_clicks on the dry audition, ignoring [start - 2 ms, start + 60 ms] of every hit and whole roll
    spans (+80 ms): what is left is a tick that no stroke explains."""
    import soundfile as sf
    from drums_engine import spike_scan as find_clicks
    y, _ = sf.read(str(wav), always_2d=True)
    excl = [(e.start - 0.002, e.start + (e.duration + 0.08 if e.articulation == "roll" else 0.06)) for e in ev]
    return [(round(t, 3), round(x, 1)) for t, x in find_clicks(y) if not any(a <= t <= b for a, b in excl)]


def main(tag: str, ids: list[str]) -> None:
    out = HERE / "audition"
    for iid in ids:
        inst = INSTRUMENTS[iid]()
        ev, marks = audition_events(inst)
        meas = render_audition(inst, ev, marks, out, tag=tag)
        meas["bus_limiter_gain_reduction_db"] = getattr(inst, "last_gain_reduction_db", 0.0)
        meas["clicks_outside_strokes"] = clicks_outside_strokes(out / f"{iid}_{tag}_dry.wav", ev)
        meas["calibration"] = inst.calibration()
        (out / f"{iid}_{tag}.json").write_text(json.dumps(meas, indent=1), encoding="utf-8", newline="\n")
        d = meas["dry"]
        print(f"{iid} {tag}: {meas['seconds']:.1f}s  M max {d['lufs_momentary_max']:.1f} LUFS  "
              f"int {d['lufs_integrated']:.1f}  peak {d['peak_dbfs']:.1f} dBFS  TP {d['true_peak_dbtp']:.1f}  "
              f"clicks outside strokes {len(meas['clicks_outside_strokes'])}  bus GR {meas['bus_limiter_gain_reduction_db']:.1f} dB")


if __name__ == "__main__":
    tag = sys.argv[1] if len(sys.argv) > 1 else VERSION
    ids = sys.argv[2:] or ["taiko", "bass_drum", "snare"]
    main(tag, ids)
