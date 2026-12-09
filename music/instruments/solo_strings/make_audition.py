"""Render the auditions of the solo strings.

    python music/instruments/solo_strings/make_audition.py              # both instruments and the duet
    python music/instruments/solo_strings/make_audition.py cello_solo   # one of cello_solo, viola_solo, duet

Writes audition/<id>_v<N>.wav (+ _dry.wav; git-ignored) and .png, .json (committed) via core.audition; the duet
as audition/duet_v<N>.*: both instruments dry on the seats the README suggests, with the hall. N = VERSION.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402

from core import SR  # noqa: E402
from core.analysis import (band_balance, find_clicks, lufs_integrated, lufs_momentary_max, peak_db,  # noqa: E402
                           spectrogram_png, true_peak_db)
from core.audition import render_audition, write_wav  # noqa: E402
from core.dsp import pan_stereo  # noqa: E402
from core.registry import create  # noqa: E402
from core.reverb import add_reverb, hall_ir  # noqa: E402
from solo_strings_audition import duet, solo  # noqa: E402

VERSION = 1
BASE = {"cello_solo": 50, "viola_solo": 62}
SEATS = {"cello_solo": (0.30, -12.0), "viola_solo": (-0.20, -12.0)}       # (pan, hall send dB): the README's suggestion


def one(iid: str) -> None:
    inst = create(iid)
    ev, marks = solo(BASE[iid])
    meas = render_audition(inst, ev, marks, HERE / "audition", tag=f"v{VERSION}")
    d = meas["dry"]
    print(f"{iid} v{VERSION}: {meas['seconds']:.1f} s  LUFS-I {d['lufs_integrated']:.1f}  M-max {d['lufs_momentary_max']:.1f}"
          f"  peak {d['peak_dbfs']:.1f}  TP {d['true_peak_dbtp']:.1f}  centroid {d['centroid_hz']:.0f} Hz  clicks {len(d['clicks'])}")


def both() -> None:
    vc_ev, va_ev, marks = duet()
    parts = {}
    for iid, ev in (("cello_solo", vc_ev), ("viola_solo", va_ev)):
        parts[iid] = create(iid).render(ev, seed=0).astype(np.float64)
    n = max(len(p) for p in parts.values())
    dry = np.zeros((n, 2))
    wet = np.zeros((n + len(hall_ir()) - 1, 2))
    meas = {"tag": f"v{VERSION}", "parts": {}}
    for iid, y in parts.items():
        pan, send = SEATS[iid]
        seat = pan_stereo(y, pan, 0.0)
        dry[: len(seat)] += seat
        w = add_reverb(seat, send, hall_ir())
        wet[: len(w)] += w
        meas["parts"][iid] = {"pan": pan, "send_db": send, "lufs_integrated": lufs_integrated(y),
                              "lufs_momentary_max": lufs_momentary_max(y), "peak_dbfs": peak_db(y)}
    base = HERE / "audition" / f"duet_v{VERSION}"
    base.parent.mkdir(exist_ok=True)
    write_wav(str(base) + ".wav", wet)
    write_wav(str(base) + "_dry.wav", dry)
    spectrogram_png(wet, str(base) + ".png", title=f"solo strings duet - v{VERSION}", marks=marks)
    meas.update({"seconds": len(dry) / SR, "dry": {"lufs_integrated": lufs_integrated(dry),
                 "lufs_momentary_max": lufs_momentary_max(dry), "peak_dbfs": peak_db(dry),
                 "true_peak_dbtp": true_peak_db(dry), "bands_db": band_balance(dry), "clicks": find_clicks(dry)[:20]},
                 "viola_minus_cello_lufs": meas["parts"]["viola_solo"]["lufs_integrated"] - meas["parts"]["cello_solo"]["lufs_integrated"],
                 "marks": marks})
    Path(str(base) + ".json").write_text(json.dumps(meas, indent=1), encoding="utf-8", newline="\n")
    print(f"duet v{VERSION}: {meas['seconds']:.1f} s  LUFS-I {meas['dry']['lufs_integrated']:.1f}  peak {meas['dry']['peak_dbfs']:.1f}"
          f"  viola - cello {meas['viola_minus_cello_lufs']:+.1f} LU  clicks {len(meas['dry']['clicks'])}")


def main(names: list[str]) -> None:
    for n in names:
        both() if n == "duet" else one(n)


if __name__ == "__main__":
    main(sys.argv[1:] or ["cello_solo", "viola_solo", "duet"])
