"""Tests for core.timemap (tempo and metre maps). Exits 1 on failure.

    python music/tests/test_timemap.py        (or: python music/vo.py test engine)
"""
from __future__ import annotations

import math
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import SEC_PER_BAR, SEC_PER_BEAT  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.timemap import MetreMap, TempoMap, default_beat_qn, events_to_seconds, timeline  # noqa: E402

results: list[tuple[str, bool, str]] = []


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


def close(a, b, tol=1e-9):
    assert abs(a - b) <= tol, f"{a} != {b} (tol {tol})"


@test
def constant_tempo_at_96_bpm():
    t = TempoMap.constant(96)
    close(t.seconds(1.0), SEC_PER_BEAT)
    close(t.seconds(4.0), SEC_PER_BAR)
    close(t.seconds(176.0), 110.0)            # 44 bars
    close(t.qn_at(70.0), 112.0, 1e-9)         # bar 29


@test
def unit_conversion():
    t = TempoMap.constant(108, unit=2.0)      # Beethoven 5/I: half note = 108
    close(t.qpm_at(0), 216.0)
    close(t.seconds(4.0), 4.0 * 60 / 216)     # two bars of 2/4
    t2 = TempoMap.constant(92, unit=0.5)      # 5/II: eighth = 92
    close(t2.seconds(1.5), 3 * 60 / 92)       # one bar of 3/8 = 3 eighths


@test
def tempo_changes_and_ramps():
    t = TempoMap().tempo(0, 120).tempo(8, 60)            # 8 qn at 120, then 60
    close(t.seconds(8), 4.0)
    close(t.seconds(10), 6.0)
    r = TempoMap().tempo(0, 60, ramp=True).tempo(4, 120)  # accelerando 60 -> 120 over 4 qn
    expect = 60.0 / 15.0 * math.log(2.0)                  # integral of 60/(60+15q) dq from 0 to 4
    close(r.seconds(4), expect, 1e-12)
    close(r.qpm_at(2), 90.0)
    close(r.seconds(5), expect + 0.5)                     # 120 qpm after the ramp
    for s in (0.3, 1.7, expect, expect + 0.2):
        close(r.seconds(r.qn_at(s)), s, 1e-9)


@test
def fermata_stretches_and_pauses():
    # Beethoven 5/I bars 1-2: three eighths and a half-note fermata at half = 108
    t = TempoMap.constant(108, unit=2.0).fermata(1.5, 2.0, factor=2.0, pause=0.25)
    q = 60 / 216
    close(t.seconds(1.5), 1.5 * q)
    close(t.seconds(3.5, "end"), 1.5 * q + 2 * 2.0 * q)          # the held note lasts twice as long
    close(t.seconds(3.5, "start"), 1.5 * q + 4.0 * q + 0.25)     # the next note waits for the pause
    close(t.seconds(4.5) - t.seconds(3.5), q)                    # tempo resumes
    # a note that ends at the fermata's end does not include the pause; one that starts there does
    ev = events_to_seconds([NoteEvent(67, 1.5, 2.0), NoteEvent(65, 3.5, 0.5)], t)
    close(ev[0].duration, 4 * q)
    close(ev[1].start - (ev[0].start + ev[0].duration), 0.25)
    close(t.qn_at(t.seconds(3.5, "end") + 0.1), 3.5, 1e-6)      # inside the pause: the clock waits at qn 3.5


@test
def expression_follows_tempo():
    t = TempoMap().tempo(0, 120).tempo(2, 60)
    e = events_to_seconds([NoteEvent(60, 0, 4, expr=[[0, 0.2], [2, 1.0], [4, 0.5]])], t)[0]
    assert e.expr == [[0.0, 0.2], [1.0, 1.0], [3.0, 0.5]], e.expr
    close(e.duration, 3.0)


@test
def metres_and_bars():
    m = MetreMap([(1, 2, 4), (10, 3, 8), (12, 6, 8)])
    bars = m.bars(2 * 9 + 1.5 * 2 + 3.0 * 2)
    assert [b.num for b in bars] == [2] * 9 + [3, 3, 6, 6]
    assert bars[9].qn == 18.0 and bars[11].qn == 21.0
    assert default_beat_qn(3, 8) == 0.5 and default_beat_qn(6, 8) == 1.5 and default_beat_qn(2, 2) == 2.0
    assert m.bar_beat(0.0, bars) == (1, 1, 0.0)
    assert m.bar_beat(18.75, bars)[:2] == (10, 2)       # 3/8 counted in eighths
    assert m.bar_beat(22.5, bars)[:2] == (12, 2)        # 6/8 counted in dotted quarters


@test
def pickup_bar():
    m = MetreMap.common(4, 4, pickup_qn=1.0)            # one-beat anacrusis
    bars = m.bars(9.0)
    assert bars[0].n == 0 and bars[0].length_qn == 1.0 and bars[1].n == 1 and bars[1].qn == 1.0
    assert m.bar_beat(0.0, bars)[:2] == (0, 4)          # the pickup is the fourth beat
    assert m.bar_beat(1.0, bars)[:2] == (1, 1)


@test
def timeline_tables():
    t = TempoMap.constant(96)
    tl = timeline(t, MetreMap.common(4, 4), 176.0)
    assert len(tl["bars"]["t"]) == 44 and len(tl["beats"]["t"]) == 176
    close(tl["bars"]["t"][28], 70.0)
    close(tl["end"], 110.0)
    t2 = TempoMap.constant(108, unit=2.0).fermata(1.5, 2.0)
    tl2 = timeline(t2, MetreMap.common(2, 4), 8.0)
    assert tl2["bars"]["sig"] == ["2/4"] * 4
    assert all(b > a for a, b in zip(tl2["beats"]["t"], tl2["beats"]["t"][1:])), "beats strictly increasing"


@test
def round_trip_dict():
    t = TempoMap().tempo(0, 100).tempo(8, 50, ramp=True).tempo(16, 80).fermata(20, 1)
    u = TempoMap.from_dict(t.to_dict())
    for q in (0, 3, 9.5, 17, 20.5, 21, 30):
        close(t.seconds(q), u.seconds(q))


if __name__ == "__main__":
    bad = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(bad)}/{len(results)} tests pass")
    sys.exit(1 if bad else 0)
