"""Which notes are held: on which instrument and articulation a player still shapes the note after its attack.

The kit puts a gentle swell on long notes (Part.line, Part.phrase). That is right for a bowed, blown or sung note
and wrong for a struck or plucked one: a guitar, a harp, a vibraphone or a pizzicato reads the expression curve at
the attack only, so a swell that starts at 0.78 makes the whole note 3 to 6 dB softer, and a piano or a Rhodes
follows the curve but cannot swell. An instrument's describe() does not say which kind it is (the family "strings"
holds two plucked basses, "keys" holds organs and pianos, "plucked" a bowed psaltery, "mallets" a bowed vibraphone
and the wine glasses), so the kit MEASURES it, once per instrument, and keeps the answers in held.json:

    python music/compose/held.py --update              # every instrument (needs the sample libraries; about 5 min)
    python music/compose/held.py --update --only rhodes cellos
    python music/compose/held.py --check               # exits 1 if the table does not cover every instrument
    python music/compose/held.py                       # prints the table

Per articulation, one note of 3 s at velocity 80 at three pitches (a quarter, a half and three quarters up its
range), rendered twice:
  follows_db   with a curve that falls from 1.0 to 0.25: the last 0.7 s against the same note without a curve.
               0.0 = the curve is read at the attack only; -8 or lower = the instrument follows it.
  holds_db     without a curve: the last 0.7 s against 0.8 to 1.4 s (after the attack). Near 0 = the player keeps
               the note up; -10 or lower = it is dying away (a struck or plucked note).
A note is HELD when the instrument follows the curve (-3 dB or lower) and keeps its level (-6 to +9 dB) at all
three pitches. held(inst, articulation) answers from the table; an instrument that is not in it yet is not held (so
nothing is shaped by mistake) and test_compose.py fails until `--update --only <id>` has been run for it.
"""
from __future__ import annotations

import argparse
import json
import sys
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
MUSIC = HERE.parent
TABLE = HERE / "held.json"
SECONDS, VELOCITY, SEED = 3.0, 80, 3
CURVE = [[0.0, 1.0], [0.3, 1.0], [SECONDS, 0.25]]
FOLLOWS_DB, HOLDS_DB = -3.0, (-6.0, 9.0)
ABOUT = ("which notes are held (python music/compose/held.py --update): one note of 3 s at velocity 80 at three "
         "pitches per articulation; follows_db = the end of the note under a curve falling to 0.25, against no "
         "curve; holds_db = the end of the note against 0.8-1.4 s, no curve; held = follows <= -3 dB and holds "
         "within -6..+9 dB at every pitch")


@lru_cache(maxsize=None)
def table() -> dict:
    return json.loads(TABLE.read_text(encoding="utf-8"))["instruments"] if TABLE.exists() else {}


def held(inst_id: str, articulation: str = "sustain") -> bool:
    """Does a player shape this note after its attack (so a swell or a hairpin on it means something)?"""
    return bool(table().get(inst_id, {}).get(articulation, {}).get("held", False))


def missing() -> list[str]:
    """What the table lacks against the snapshot of every instrument's describe() (perform/instruments.json)."""
    if str(MUSIC) not in sys.path:
        sys.path.insert(0, str(MUSIC))
    from perform.instruments import snapshot
    out = []
    for iid, d in sorted(snapshot().items()):
        if iid not in table():
            out.append(f"{iid}: not in held.json")
        elif sorted(table()[iid]) != sorted(d["ranges"]):
            out.append(f"{iid}: articulations {sorted(table()[iid])} in held.json, {sorted(d['ranges'])} now")
    out += [f"{iid}: in held.json, but no such instrument" for iid in table() if iid not in snapshot()]
    return out


def measure(inst_id: str) -> dict:
    """{articulation: {held, follows_db, holds_db, pitch}} for one instrument (renders 6 notes per articulation)."""
    import numpy as np

    if str(MUSIC) not in sys.path:
        sys.path.insert(0, str(MUSIC))
    from core.events import NoteEvent
    from core.registry import create

    sr = 48000

    def db(x) -> float:
        return float(10 * np.log10(np.mean(np.square(x, dtype=np.float64)) + 1e-20))

    inst = create(inst_id)
    out = {}
    for art, (lo, hi) in inst.describe()["ranges"].items():
        follows, holds, pitches = [], [], []
        for frac in (0.25, 0.5, 0.75):
            want = round(lo + frac * (hi - lo))
            for p in [want] + list(range(lo, hi + 1)):          # a key-mapped instrument: the next key that exists
                try:
                    plain = inst.render([NoteEvent(p, 0.1, SECONDS, VELOCITY, art)], seed=SEED)
                    curved = inst.render([NoteEvent(p, 0.1, SECONDS, VELOCITY, art, expr=CURVE)], seed=SEED)
                except Exception:  # noqa: BLE001  (a key that is not mapped, or not in this articulation)
                    continue
                n = min(len(plain), len(curved))
                mid, late = slice(int(0.9 * sr), int(1.5 * sr)), slice(int(2.3 * sr), min(n, int(3.0 * sr)))
                follows.append(round(db(curved[late]) - db(plain[late]), 1))
                holds.append(round(db(plain[late]) - db(plain[mid]), 1))
                pitches.append(p)
                break
        ok = bool(follows) and all(f <= FOLLOWS_DB for f in follows) \
            and all(HOLDS_DB[0] <= h <= HOLDS_DB[1] for h in holds)
        out[art] = {"held": ok, "follows_db": follows, "holds_db": holds, "pitch": pitches}
    return out


def write(instruments: dict) -> None:
    lines = ["{", f' "about": {json.dumps(ABOUT)},', ' "instruments": {']
    items = sorted(instruments.items())
    for i, (k, v) in enumerate(items):
        lines.append(f"  {json.dumps(k)}: {json.dumps(v)}" + ("," if i < len(items) - 1 else ""))
    lines += [" }", "}"]
    TABLE.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    table.cache_clear()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--update", action="store_true", help="measure and rewrite held.json")
    ap.add_argument("--only", nargs="*", default=[], help="with --update: only these instrument ids")
    ap.add_argument("--check", action="store_true", help="exit 1 if held.json does not cover every instrument")
    a = ap.parse_args()
    if a.update:
        if str(MUSIC) not in sys.path:
            sys.path.insert(0, str(MUSIC))
        from core.registry import available
        unknown = [i for i in a.only if i not in available()]
        if unknown:
            print(f"no such instrument: {unknown}")
            return 1
        data = dict(table()) if a.only else {}
        for iid in a.only or sorted(available()):
            data[iid] = measure(iid)
            print(f"{iid:<20} " + "  ".join(f"{k}{'' if v['held'] else ' (not held)'}" for k, v in data[iid].items()),
                  flush=True)
        write(data)
        print(f"wrote {TABLE.name}: {len(data)} instruments")
        return 0
    if a.check:
        bad = missing()
        for b in bad:
            print(b)
        print("held.json covers every instrument" if not bad else
              f"{len(bad)} differences: python music/compose/held.py --update --only <ids>")
        return 1 if bad else 0
    for iid, row in sorted(table().items()):
        yes = [k for k, v in row.items() if v["held"]]
        no = [k for k, v in row.items() if not v["held"]]
        print(f"{iid:<20} held: {', '.join(yes) or '-':<40} not held: {', '.join(no) or '-'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
