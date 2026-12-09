"""How fast each instrument speaks: measured, so the interpreter can choose an articulation that delivers the
marked dynamic on SHORT notes.

A held note at a marked dynamic is placed by loudness (perform.dynamics). But a soft sustained sample takes time to
bloom: an unslurred eighth note at half note = 108 lasts 0.12 s, and played with the violins' sustain samples at p
it comes out 15 dB below the mark (cellos 18 dB). The short samples (staccato: spiccato, tongued one-shots) speak at
once. This tool renders runs of repeated notes of several lengths through the real instruments and writes
response.json next to this file:

  short_below_s        an unslurred note shorter than this is played with the short articulation: the shortest
                       length at which a run of sustain notes comes within `TOLERANCE_DB` of the mark at both p and f
  staccato_offset_db   how far a run of staccato notes lands from the mark with the S7 table alone (the table
                       measures one isolated short note on a 400 ms meter); the loudness model subtracts it, so
                       short notes are placed by absolute loudness too
  marcato_offset_db    (instruments with a marcato) how far a run of SHORT marcato notes lands from the mark at f
                       and ff, placed by the sustain table as marcato is. The interpreter plays a short stroke
                       marcato when the short samples cannot reach its level (the violins' spiccato tops out
                       about 3.5 dB under ff) and adds this back

    python music/perform/response.py --update [--only violins cellos] [--workers 4]     # needs the libraries
The numbers are momentary-max loudness (LUFS, 400 ms) of a run that fills the window.
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
MUSIC = HERE.parent
FILE = HERE / "response.json"
LENGTHS = [0.10, 0.14, 0.20, 0.28, 0.40, 0.56, 0.80]      # seconds a note sounds; onsets are length / GATE apart
STACCATO_LENGTHS = [0.14, 0.28]
GATE = 0.88
LEVELS = {"p": -11.0, "f": -1.0}
MARCATO_LEVELS = {"f": -1.0, "ff": 3.0}     # where a short stroke may have to be played marcato
TOLERANCE_DB = 3.0
RUN_SECONDS = 1.7


@lru_cache(maxsize=None)
def table() -> dict:
    if not FILE.exists():
        return {}
    return json.loads(FILE.read_text(encoding="utf-8"))["instruments"]


def short_below(inst: str) -> float:
    """Seconds below which an unslurred note takes the short articulation (0 = never)."""
    return float(table().get(inst, {}).get("short_below_s", 0.0))


def staccato_offset(inst: str) -> float:
    return float(table().get(inst, {}).get("staccato_offset_db", 0.0))


def marcato_offset(inst: str) -> float:
    """dB by which a run of short marcato notes misses its mark (negative: it lands low); 0 if not measured."""
    return float(table().get(inst, {}).get("marcato_offset_db", 0.0))


def sustain_boost(inst: str, seconds: float, level_db: float, max_db: float) -> float:
    """dB to add to a sustained note of this length so that it reaches its mark although the sample is still
    blooming: the measured shortfall of a sustain run, interpolated in length and between the p and f rows."""
    row = table().get(inst, {}).get("sustain_run_minus_mark_db")
    if not row:
        return 0.0
    import numpy as np
    out = []
    for name in ("p", "f"):
        xs = sorted(float(k) for k in row[name])
        ys = [row[name][f"{x:.2f}"] for x in xs]
        out.append(0.0 if seconds >= xs[-1] else float(np.interp(seconds, xs, ys)))
    lp, lf = LEVELS["p"], LEVELS["f"]
    w = min(max((level_db - lp) / (lf - lp), 0.0), 1.0)
    short = (1 - w) * out[0] + w * out[1]
    return float(min(max(-short, 0.0), max_db))


def _measure(inst_id: str) -> tuple[str, dict]:
    if str(MUSIC) not in sys.path:
        sys.path.insert(0, str(MUSIC))
    import numpy as np
    from core.analysis import lufs_momentary_max
    from core.events import NoteEvent
    from core.registry import create
    from perform.dynamics import LoudnessModel
    model = LoudnessModel(staccato_offsets=False)
    inst = create(inst_id)
    lo, hi = inst.ranges["sustain"]
    slo, shi = inst.ranges["staccato"]
    pitch = int(round(min(max((lo + hi) / 2, slo), shi)))

    def run(art: str, level: float, length: float) -> float:
        v = model.velocity(inst_id, art, pitch, level)[0]
        step = length / GATE
        n = max(2, int(np.ceil(RUN_SECONDS / step)))
        ev = [NoteEvent(pitch, 0.1 + i * step, length, v, art) for i in range(n)]
        return float(lufs_momentary_max(inst.render(ev, seed=1)))

    out = {"pitch": pitch, "sustain_run_minus_mark_db": {}, "staccato_run_minus_mark_db": {}, "held_minus_mark_db": {}}
    worst = {x: -99.0 for x in LENGTHS}
    st = []
    for name, level in LEVELS.items():
        target = model.reference + level
        v = model.velocity(inst_id, "sustain", pitch, level)[0]
        held = float(lufs_momentary_max(inst.render([NoteEvent(pitch, 0.1, 2.0, v, "sustain")], seed=1)))
        out["held_minus_mark_db"][name] = round(held - target, 1)
        row = {}
        for length in LENGTHS:
            d = run("sustain", level, length) - target
            row[f"{length:.2f}"] = round(d, 1)
            worst[length] = max(worst[length], -d)
        out["sustain_run_minus_mark_db"][name] = row
        srow = {}
        for length in STACCATO_LENGTHS:
            d = run("staccato", level, length) - target
            srow[f"{length:.2f}"] = round(d, 1)
            st.append(d)
        out["staccato_run_minus_mark_db"][name] = srow
    # the shortest length from which on a sustain run stays within the tolerance (at p and at f)
    ok_from = LENGTHS[-1] * 1.5
    for length in reversed(LENGTHS):
        if worst[length] <= TOLERANCE_DB:
            ok_from = length
        else:
            break
    out["short_below_s"] = round(ok_from if ok_from > LENGTHS[0] else 0.0, 2)
    out["staccato_offset_db"] = round(float(np.mean(st)), 1)
    if "marcato" in inst.ranges:
        mlo, mhi = inst.ranges["marcato"]
        if mlo <= pitch <= mhi:
            mc = []
            out["marcato_run_minus_mark_db"] = {}
            for name, level in MARCATO_LEVELS.items():
                target = model.reference + level
                row = {}
                for length in STACCATO_LENGTHS:
                    d = run("marcato", level, length) - target
                    row[f"{length:.2f}"] = round(d, 1)
                    mc.append(d)
                out["marcato_run_minus_mark_db"][name] = row
            out["marcato_offset_db"] = round(float(np.mean(mc)), 1)
    return inst_id, out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--update", action="store_true", required=True)
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    sys.path.insert(0, str(MUSIC))
    from perform.instruments import snapshot
    ids = [k for k, d in sorted(snapshot().items()) if "sustain" in d["ranges"] and "staccato" in d["ranges"]]
    if a.only:
        ids = [i for i in ids if i in a.only]
    old = dict(table()) if a.only else {}
    with ProcessPoolExecutor(max_workers=max(1, a.workers)) as ex:
        for inst_id, row in ex.map(_measure, ids):
            old[inst_id] = row
            print(f"{inst_id:<10} short below {row['short_below_s']:.2f} s, staccato offset "
                  f"{row['staccato_offset_db']:+.1f} dB; sustain runs at p {row['sustain_run_minus_mark_db']['p']}",
                  flush=True)
    data = {"about": "python music/perform/response.py --update; see the module text",
            "lengths_s": LENGTHS, "gate": GATE, "levels_db": LEVELS, "marcato_levels_db": MARCATO_LEVELS,
            "tolerance_db": TOLERANCE_DB,
            "measure": "momentary-max loudness (LUFS, 400 ms) of a run of repeated notes, minus the mark's target",
            "instruments": dict(sorted(old.items()))}
    lines = ["{"] + [f' {json.dumps(k)}: {json.dumps(v)},' for k, v in data.items() if k != "instruments"]
    lines.append(' "instruments": {')
    items = list(data["instruments"].items())
    lines += [f'  {json.dumps(k)}: {json.dumps(v)}' + ("," if i < len(items) - 1 else "") for i, (k, v) in enumerate(items)]
    lines += [" }", "}"]
    FILE.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"{FILE.name}: {len(items)} instruments")
    return 0


if __name__ == "__main__":
    sys.exit(main())
