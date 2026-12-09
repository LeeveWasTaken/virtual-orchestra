"""What each instrument can play, without loading it: a snapshot of every instrument's describe().

Most instruments open their sample library when they are created, so `core.registry.create(id).describe()` needs
the libraries. The interpreter must run without them (it only writes events), so the answers are kept in
instruments.json next to this file:

    python music/perform/instruments.py --update     # needs the sample libraries; rewrites the snapshot
    python music/perform/instruments.py --check      # exits 1 if an instrument no longer matches the snapshot

perform's tests run the check whenever the libraries are present.
"""
from __future__ import annotations

import argparse
import json
import sys
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
MUSIC = HERE.parent
SNAPSHOT = HERE / "instruments.json"
KEYS = ("id", "name", "family", "ranges", "max_polyphony", "tail", "unpitched")


@lru_cache(maxsize=None)
def snapshot() -> dict:
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))["instruments"]


def describe(inst_id: str) -> dict:
    d = snapshot().get(inst_id)
    if d is None:
        raise KeyError(f"no instrument '{inst_id}' in {SNAPSHOT.name} (have {sorted(snapshot())}); "
                       "after adding an instrument run python music/perform/instruments.py --update")
    return d


def live() -> dict:
    if str(MUSIC) not in sys.path:
        sys.path.insert(0, str(MUSIC))
    from core.registry import available, create
    out = {}
    for iid in sorted(available()):
        d = create(iid).describe()
        out[iid] = {k: d[k] for k in KEYS}
    return out


def differences() -> list[str]:
    now, old = live(), snapshot()
    out = [f"{k}: only in the snapshot" for k in old if k not in now]
    out += [f"{k}: not in the snapshot" for k in now if k not in old]
    out += [f"{k}: {old[k]} -> {now[k]}" for k in now if k in old and now[k] != old[k]]
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--update", action="store_true")
    g.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if a.update:
        data = {"about": "describe() of every instrument (python music/perform/instruments.py --update)",
                "instruments": live()}
        lines = ["{", f' "about": {json.dumps(data["about"])},', ' "instruments": {']
        items = list(data["instruments"].items())
        for i, (k, v) in enumerate(items):
            lines.append(f'  {json.dumps(k)}: {json.dumps(v)}' + ("," if i < len(items) - 1 else ""))
        lines += [" }", "}"]
        SNAPSHOT.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        print(f"{SNAPSHOT.name}: {len(items)} instruments")
        return 0
    diff = differences()
    for d in diff:
        print(d)
    print("snapshot matches the instruments" if not diff else f"{len(diff)} differences: run --update")
    return 1 if diff else 0


if __name__ == "__main__":
    sys.exit(main())
