"""Spike S7: velocity -> loudness tables for every instrument (for the performance engine's balance).

    python music/tools/dynamic_tables.py [--jobs 6] [--only horns cellos]

For each instrument: its reference articulation (sustain, aah, pad, sub, arp or hit) and, where it exists, staccato;
three registers (25 %, 50 % and 75 % of the articulation's range; unpitched instruments: their first mapped key);
eight velocities. Each note is rendered alone (dry) and measured as momentary-max loudness (LUFS, 400 ms, the
CONTRACT's reference measure). A table is "monotonic" when loudness never falls by more than 0.5 dB as velocity
rises. Writes music/tools/dynamic_tables.json (deterministic) and prints a summary.
The interpreter (roadmap P2) turns a marked dynamic into the velocity that gives the intended loudness on THIS
instrument, so a mf in the horns and a mf in the flutes balance the way an orchestra would.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

MUSIC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MUSIC))

VELOCITIES = [20, 36, 50, 64, 78, 92, 108, 127]
REFERENCE = ["sustain", "aah", "pad", "sub", "arp", "hit"]
OUT = MUSIC / "tools" / "dynamic_tables.json"


def measure_instrument(iid: str) -> dict:
    sys.path.insert(0, str(MUSIC))
    import numpy as np
    from core.analysis import lufs_momentary_max
    from core.events import NoteEvent
    from core.registry import create
    t0 = time.time()
    inst = create(iid)
    arts = [a for a in REFERENCE if a in inst.ranges][:1]
    if "staccato" in inst.ranges and "staccato" not in arts:
        arts.append("staccato")
    table: dict = {}
    for art in arts:
        lo, hi = inst.ranges[art]
        if inst.unpitched:
            pitches = [lo]
        else:
            pitches = sorted({int(round(lo + f * (hi - lo))) for f in (0.25, 0.5, 0.75)})
        dur = 0.25 if art == "staccato" else 0.6 if art == "hit" else 2.0
        rows = {}
        for p in pitches:
            vals = []
            for v in VELOCITIES:
                y = inst.render([NoteEvent(pitch=p, start=0.0, duration=dur, velocity=v, articulation=art)], seed=1)
                vals.append(round(float(lufs_momentary_max(np.asarray(y, dtype=np.float64))), 2))
            rows[str(p)] = vals
        mono = all(b >= a - 0.5 for r in rows.values() for a, b in zip(r, r[1:]))
        span = [round(r[-1] - r[0], 1) for r in rows.values()]
        reg = [round(r[VELOCITIES.index(92)], 1) for r in rows.values()]
        table[art] = {"pitches": [int(p) for p in rows], "lufs": rows, "monotonic": mono, "range_db": span,
                      "register_spread_db_at_v92": round(max(reg) - min(reg), 1)}
    return {"id": iid, "family": inst.family, "unpitched": bool(inst.unpitched), "articulations": table,
            "seconds": round(time.time() - t0, 1)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args(argv)
    from core.registry import available
    ids = sorted(available())
    if a.only:
        ids = [i for i in ids if i in a.only]
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=a.jobs) as ex:
        res = list(ex.map(measure_instrument, ids))
    rows = {r["id"]: {k: v for k, v in r.items() if k not in ("id", "seconds")} for r in res}
    doc = {"velocities": VELOCITIES, "measure": "momentary-max loudness of one dry note, LUFS (400 ms)",
           "instruments": rows}
    if not a.only:
        OUT.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8", newline="\n")
    bad = []
    for r in res:
        for art, t in r["articulations"].items():
            flag = "" if t["monotonic"] else "  NOT MONOTONIC"
            if not t["monotonic"]:
                bad.append(f"{r['id']}:{art}")
            mid = t["lufs"][str(t["pitches"][len(t["pitches"]) // 2])]
            print(f"{r['id']:<15} {art:<9} v20 {mid[0]:6.1f}  v64 {mid[3]:6.1f}  v92 {mid[5]:6.1f}  v127 {mid[-1]:6.1f}  "
                  f"range {'/'.join(f'{x:g}' for x in t['range_db'])} dB  register spread {t['register_spread_db_at_v92']} dB{flag}")
    print(f"\n{len(res)} instruments in {time.time() - t0:.0f} s; not monotonic: {bad or 'none'}"
          + ("" if a.only else f"; written {OUT.relative_to(MUSIC.parent).as_posix()}"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
