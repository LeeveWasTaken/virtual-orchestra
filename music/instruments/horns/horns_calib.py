"""Measure every horn sample and write calibration.json (tuning, onset, loudness, steady part, spectrum).

    python music/instruments/horns/horns_calib.py            # zones only (about 30 s)
    python music/instruments/horns/horns_calib.py --trim     # re-measure the per-pitch level trim and the
                                                             # articulation gains (renders the instrument)
    python music/instruments/horns/horns_calib.py --trim --bright   # first calibrate the timbre (tilt) tables
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np

from horns_zones import CAL_PATH, measure_zone, zone_files


def main():
    t = time.time()
    old = json.loads(CAL_PATH.read_text(encoding="utf-8")) if CAL_PATH.exists() else {}
    if "--trim" not in sys.argv:
        zs = []
        for z in zone_files():
            r = measure_zone(z)
            zs.append({**z, **r})
            print(f"{z['art']:5s} {z['nominal']:3d} v{z['v']} rr{z['rr']}  on {r['onset']:.3f}  cents {r['cents']:+6.1f}"
                  f"  lk {r['lk_db']:6.1f}  hc {r['harm_centroid']:.2f}  steady {r['steady']}")
        data = {"source": "VSCO 2 CE (CC0), Brass/F Horn/{sus,stac,mute}, measured by horns_calib.py",
                "zones": zs, "extra": old.get("extra", {})}
        CAL_PATH.write_text(json.dumps(data, indent=1), encoding="utf-8", newline="\n")
        # verification: re-measure every prepared take; a take whose correction does not hold (unstable,
        # scooped or cracked pitch: > 4 cents off afterwards) is excluded if its layer has another take
        import horns_zones
        from core.analysis import measure_f0
        from core.theory import midi_to_hz
        horns_zones.load_zones.cache_clear()
        horns_zones.prepared.cache_clear()
        for hz in horns_zones.load_zones():
            x = horns_zones.prepared(hz)[0].astype(np.float64)
            t0, t1 = (0.03, 0.6) if hz.art == "stac" else (0.12, 2.0)
            c = measure_f0(x, midi_to_hz(hz.nominal), t0=t0, t1=t1)["cents"]
            d = next(q for q in zs if q["file"] == hz.file)
            d["cents_after"] = round(float(c), 2)
            others = [q for q in zs if q["art"] == d["art"] and q["nominal"] == d["nominal"] and q["v"] == d["v"]
                      and q["file"] != d["file"]]
            if abs(c) > 4.0 and others:
                d["exclude"] = True
                print(f"EXCLUDED {d['file']}: {c:+.1f} cents after correction")
        CAL_PATH.write_text(json.dumps(data, indent=1), encoding="utf-8", newline="\n")
    else:
        from horns_trim import calibrate_tilt, measure_trim
        data = old
        data.setdefault("extra", {})
        data["extra"].pop("bright_sus", None)
        if "--bright" in sys.argv:
            data["extra"].update(calibrate_tilt())
            CAL_PATH.write_text(json.dumps(data, indent=1), encoding="utf-8", newline="\n")
        data["extra"].update(measure_trim())
        CAL_PATH.write_text(json.dumps(data, indent=1), encoding="utf-8", newline="\n")
    print(f"wrote {CAL_PATH} in {time.time() - t:.1f}s")


if __name__ == "__main__":
    main()
