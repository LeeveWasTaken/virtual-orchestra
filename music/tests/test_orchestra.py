"""The orchestra as a whole: every instrument that exists is known everywhere it has to be.

    python music/tests/test_orchestra.py          # exits 1 on failure; needs no sample libraries

An instrument folder is built on its own; when it is merged, four shared places have to learn its ids, or a piece
that uses it fails late (in the mixer) or is balanced by the wrong table (in the performance engine):

  music/mix/stream_config.json       a default seat (pan, width, sends, high-pass) and a stem rule
  music/tools/dynamic_tables.json    its velocity -> loudness table (python music/tools/dynamic_tables.py)
  music/perform/instruments.json     the snapshot of describe() (python music/perform/instruments.py --update)
  music/perform/response.json        how fast it speaks, for instruments with sustain and staccato
                                     (python music/perform/response.py --update --only <id>)
"""
from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

MUSIC = Path(__file__).resolve().parents[1]
for _p in (str(MUSIC), str(MUSIC / "mix")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.registry import available  # noqa: E402

results: list[tuple[str, bool, str]] = []
IDS = sorted(available())


def test(fn):
    try:
        fn()
        results.append((fn.__name__, True, ""))
        print(f"  ok   {fn.__name__}")
    except Exception as e:  # noqa: BLE001
        results.append((fn.__name__, False, f"{type(e).__name__}: {e}"))
        print(f"  FAIL {fn.__name__}: {type(e).__name__}: {e}")
        traceback.print_exc(limit=3)
    return fn


@test
def every_instrument_has_a_default_seat_and_a_stem():
    import mix as M
    import stream_mix as X
    cfg = X.load_config()
    unseated = [i for i in IDS if i not in cfg["instruments"]]
    assert not unseated, f"no default seat in music/mix/stream_config.json: {unseated}"
    for i in IDS:
        s = M.track_settings(cfg, i, i)
        assert -1.0 <= s["pan"] <= 1.0 and 0.0 <= s["width"] <= 1.0 and s["hpf"][0] > 0, (i, s)
    nostem = []
    for i in IDS:
        try:
            assert M.stem_for(cfg, i, i, {}) in cfg["stems"]
        except (SystemExit, AssertionError):
            nostem.append(i)
    assert not nostem, f"no stem rule (stem_of) in music/mix/stream_config.json: {nostem}"


@test
def every_instrument_has_a_loudness_table():
    table = json.loads((MUSIC / "tools" / "dynamic_tables.json").read_text(encoding="utf-8"))["instruments"]
    missing = [i for i in IDS if i not in table]
    assert not missing, f"not in music/tools/dynamic_tables.json (python music/tools/dynamic_tables.py): {missing}"
    gone = [i for i in table if i not in IDS]
    assert not gone, f"in the table but no such instrument: {gone}"


@test
def the_performance_engine_knows_every_instrument():
    snap = json.loads((MUSIC / "perform" / "instruments.json").read_text(encoding="utf-8"))["instruments"]
    missing = [i for i in IDS if i not in snap]
    assert not missing, f"not in music/perform/instruments.json (python music/perform/instruments.py --update): {missing}"
    resp = json.loads((MUSIC / "perform" / "response.json").read_text(encoding="utf-8"))["instruments"]
    need = [i for i in IDS if "sustain" in snap[i]["ranges"] and "staccato" in snap[i]["ranges"] and i not in resp]
    assert not need, f"not in music/perform/response.json (python music/perform/response.py --update --only ...): {need}"


if __name__ == "__main__":
    bad = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(bad)}/{len(results)} tests pass ({len(IDS)} instruments)")
    sys.exit(1 if bad else 0)
