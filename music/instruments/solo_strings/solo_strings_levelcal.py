"""Solo strings: the level tables, measured through the engine (level_calibration.json).

    python music/instruments/solo_strings/solo_strings_levelcal.py [cello_solo|viola_solo] [sus stroke pizz]

For every semitone, every take that can sound there and a few dynamics inside that take's reach, one note is
rendered with the level tables switched off and its momentary-max loudness (the CONTRACT's measure) compared with
the loudness law: the difference is the correction the engine adds. So a take, a transposition, a colour morph or
a shelf cannot move a note off the law. Run it again after any change to the engine, the takes or calibration.json
(about 12 minutes for everything, 2 processes).
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

OUT = HERE / "level_calibration.json"
TABLES = ("sus", "stroke", "pizz")
DUR = {"sus": 2.0, "stroke": 0.25, "pizz": 0.3}
ART = {"sus": "sustain", "stroke": "staccato", "pizz": "pizzicato"}


def grid(inst, take) -> list[float]:
    """The dynamics at which a take is measured: its layer's position, the boundaries to its neighbours and the
    points half way to them; the outermost layers also the ends of the scale."""
    layers = inst.sus_layers if take.kind == "sus" else inst.stroke_layers
    pos = [p for _, p in layers]
    i = [n for n, _ in layers].index(take.layer)
    out = {pos[i]}
    for j in (i - 1, i + 1):
        if 0 <= j < len(pos):
            b = 0.5 * (pos[i] + pos[j])
            out |= {b + (0.04 if j > i else -0.04), b, 0.5 * (b + pos[i])}
    if i == 0:
        out |= {0.08, 0.5 * (0.08 + pos[0])}
    if i == len(pos) - 1:
        out |= {1.0, 0.5 * (1.0 + pos[-1])}
    return sorted(round(v, 4) for v in out)


def jobs_for(inst, table: str) -> list[tuple]:
    out = []
    art = ART[table]
    lo, hi = inst.ranges[art]
    for p in range(int(lo), int(hi) + 1):
        for t in inst.takes_at(table, p):
            ds = [0.3, 0.55, 96 / 127, 0.9, 1.0] if table == "pizz" else grid(inst, t)
            out.append((inst.id, table, p, t.name, ds))
    return out


_INST: dict = {}


def _measure(job: tuple) -> tuple:
    iid, table, p, name, ds = job
    from core.analysis import lufs_momentary_max
    from core.events import NoteEvent
    from core.registry import create
    from solo_strings_engine import REFERENCE_LUFS, level_db
    if iid not in _INST:
        _INST[iid] = create(iid, cal=False, humanize=False)
    inst = _INST[iid]
    off = {"sus": 0.0, "stroke": inst.stroke_offset_db, "pizz": inst.pizz_offset_db}[table]
    res = []
    for d in ds:
        y = inst.render([NoteEvent(p, 0.0, DUR[table], d * 127.0, ART[table], params={"_take": name})], seed=1)
        law = inst.pizz_level(d) if table == "pizz" else float(level_db(d))
        res.append(round(REFERENCE_LUFS + off + law - lufs_momentary_max(y), 2))
    return iid, table, p, name, ds, res


def main() -> None:
    from core.registry import create
    args = sys.argv[1:]
    ids = [a for a in args if a in ("cello_solo", "viola_solo")] or ["cello_solo", "viola_solo"]
    tables = [a for a in args if a in TABLES] or list(TABLES)
    data = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    jobs = []
    for iid in ids:
        inst = create(iid, cal=False, humanize=False)
        for tb in tables:
            data.setdefault(iid, {})[tb] = {}
            jobs += jobs_for(inst, tb)
    print(f"{len(jobs)} takes x pitches, {sum(len(j[4]) for j in jobs)} notes")
    with ProcessPoolExecutor(max_workers=2) as ex:
        for iid, table, p, name, ds, res in ex.map(_measure, jobs, chunksize=24):
            data[iid][table].setdefault(str(p), {})[name] = [ds, res]
    lines = ["{"]
    for a, iid in enumerate(sorted(data)):
        lines.append(f' "{iid}": {{')
        for b, tb in enumerate(sorted(data[iid])):
            lines.append(f'  "{tb}": {{')
            ps = sorted(data[iid][tb], key=int)
            lines += [f'   "{p}": ' + json.dumps(data[iid][tb][p], separators=(",", ":")) + ("," if i + 1 < len(ps) else "")
                      for i, p in enumerate(ps)]
            lines.append("  }" + ("," if b + 1 < len(data[iid]) else ""))
        lines.append(" }" + ("," if a + 1 < len(data) else ""))
    lines.append("}")
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    for iid in ids:
        for tb in tables:
            v = np.array([r for row in data[iid][tb].values() for _, res in row.values() for r in res])
            print(f"{iid} {tb}: {len(v)} corrections, median {np.median(v):+.2f} dB, 5..95 % {np.percentile(v, 5):+.2f}.."
                  f"{np.percentile(v, 95):+.2f}, extremes {v.min():+.2f}..{v.max():+.2f}")


if __name__ == "__main__":
    main()
