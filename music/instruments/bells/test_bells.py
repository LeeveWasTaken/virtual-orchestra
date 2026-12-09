"""Tests for the bells folder: core.testkit.standard_battery on every id + instrument-specific checks.

    python music/instruments/bells/test_bells.py            # all four ids
    python music/instruments/bells/test_bells.py celesta    # one

Writes test_results.json (all reports) and exits 1 on any failure.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np

from core import SR
from core.analysis import (click_score, dc_offset, find_clicks, lufs_momentary_max, measure_f0, peak_db,
                           release_report, spectral_centroid, true_peak_db)
from core.events import NoteEvent
from core.instrument import PlayabilityError
from core.testkit import Report, standard_battery
from core.theory import midi_to_hz, midi_to_name

import instrument as bells


def centroid_early(y, t1=0.25):
    """Brightness of the attack (struck/plucked: the timbre lives in the first ~250 ms)."""
    return spectral_centroid(y[: int(t1 * SR)])


def onset_time(y, thr=0.02):
    a = np.abs(y).max(axis=1)
    return int(np.argmax(a > thr * a.max())) / SR


def chromatic_pitch(rep, inst, art, lo, hi, t0=0.12, t1=1.5, dur=2.0):
    worst, where = 0.0, ""
    for p in range(lo, hi + 1):
        y = inst.render([NoteEvent(p, 0.0, dur, 96, art)], seed=9)
        c = measure_f0(y, midi_to_hz(p), t0=t0, t1=t1)["cents"]
        if abs(c) > abs(worst):
            worst, where = c, midi_to_name(p)
    rep.check(f"pitch {art} every semitone {midi_to_name(lo)}-{midi_to_name(hi)} (worst)", round(worst, 2),
              abs(worst) <= 5.0, "|c|<=5", where)


def clicks_away_from_onsets(y, onsets, guard=0.012):
    hits = find_clicks(y)
    return [(t, ex) for (t, ex) in hits if min(abs(t - o) for o in onsets) > guard]


def speed(rep, inst, art, pitches, step=0.3125, seconds=120.0, voices=4, dur=None):
    rng = np.random.default_rng(0)
    ev = []
    t = 0.0
    k = 0
    while t < seconds:
        for v in range(voices):
            p = int(pitches[(k * 3 + v * 2 + int(rng.integers(0, 3))) % len(pitches)])
            ev.append(NoteEvent(p + 0.0, t + 0.001 * v, dur or step * 0.9, 70 + 20 * rng.random(), art))
        t += step
        k += 1
    t0 = time.time()
    inst.render(ev, seed=1, strict=False)
    dt = time.time() - t0
    rep.check(f"render speed: {seconds:.0f} s of {voices}-voice eighths ({len(ev)} notes)", round(dt, 2), dt < 40.0, "< 40 s")


# ---------------------------------------------------------------------------------------------- celesta
def test_celesta(rep):
    inst = bells.INSTRUMENTS["celesta"]()
    standard_battery(rep, inst, pitched=["sustain", "staccato", "hit"], sustained=["sustain"])
    chromatic_pitch(rep, inst, "sustain", 60, 108)
    # dynamics change timbre (felt hammer): brightness of the first 0.5 s
    c30 = centroid_early(inst.render([NoteEvent(84, 0, 2.0, 30, "sustain")], seed=3))
    c120 = centroid_early(inst.render([NoteEvent(84, 0, 2.0, 120, "sustain")], seed=3))
    rep.check("timbre: centroid vel120 / vel30 (C6)", round(c120 / c30, 3), c120 / c30 >= 1.08, ">= 1.08",
              f"{c30:.0f} -> {c120:.0f} Hz")
    # natural decay (hit = damper up) gets shorter up the range; damper stops the bar quickly
    t60s = {}
    for p in (60, 72, 84, 96, 108):
        y = inst.render([NoteEvent(p, 0.0, 0.2, 100, "hit")], seed=5)
        r = release_report(y, 0.05)
        t60s[p] = r["t60_s"] or 99.0
        rep.check(f"hit {midi_to_name(p)}: natural T60 (s)", round(t60s[p], 2), 0.5 <= t60s[p] <= 4.5, "0.5..4.5 s")
        rep.check(f"hit {midi_to_name(p)}: tail fits (end level)", round(r["end_level_dbfs"], 1), r["end_level_dbfs"] < -70, "< -70 dBFS")
    rep.check("hit: T60 shortens up the range (C4 > C6 > C8)", bool(t60s[60] > t60s[84] > t60s[108]), t60s[60] > t60s[84] > t60s[108])
    for p in (60, 84, 108):
        y = inst.render([NoteEvent(p, 0.0, 1.0, 100, "sustain")], seed=7)
        r = release_report(y, 1.0)
        rep.check(f"damper {midi_to_name(p)}: drop 0.5 s after note-off", round(r["drop_0_5s_db"], 1), r["drop_0_5s_db"] >= 30, ">= 30 dB")
    # repeated key (damper touches at the re-strike) and a dense phrase: no clicks away from the onsets
    seq = [NoteEvent(86, 0.2 + 0.15 * k, 0.4, 90, "sustain") for k in range(6)]
    seq += [NoteEvent(p, 1.4 + 0.3125 * k, 0.29, 80, "sustain") for k, p in enumerate([86, 93, 94, 93, 91, 89, 88, 85, 86])]
    y = inst.render(seq, seed=8)
    bad = clicks_away_from_onsets(y, [e.start for e in seq])
    rep.check("clicks away from onsets (re-strikes + phrase)", len(bad), len(bad) == 0, "0", str(bad[:3]))
    # safety limiter: silent for single notes and ordinary chords, only catches dense fff clusters
    inst.render([NoteEvent(84, 0, 1.5, 127, "sustain")], seed=4)
    rep.check("limiter idle: single note vel127", round(inst.last_gr_db, 2), inst.last_gr_db == 0.0, "0 dB")
    inst.render([NoteEvent(p, 0, 2.0, 100, "sustain") for p in (74, 81, 86, 89)], seed=4)
    rep.check("limiter idle: 4-note chord vel100", round(inst.last_gr_db, 2), inst.last_gr_db == 0.0, "0 dB")
    inst.render([NoteEvent(p, 0, 2.0, 127, "sustain") for p in (72, 79, 84, 88, 91, 96, 100, 103)], seed=4)
    rep.info("limiter gain reduction: 8-note fff chord (dB)", round(inst.last_gr_db, 2), "documented exception handler")
    try:
        inst.render([NoteEvent(60 + 3 * k, 0, 1.0, 80, "sustain") for k in range(9)])
        rep.check("9 simultaneous notes rejected", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check("9 simultaneous notes rejected", True, True, "PlayabilityError")
    # head cell (coin motif) high and quiet: in tune and level-consistent with the reference
    for p in (98, 105, 106):
        y = inst.render([NoteEvent(p, 0, 1.0, 52, "hit")], seed=2)
        c = measure_f0(y, midi_to_hz(p), 0.05, 0.9)["cents"]
        rep.check(f"coin motif {midi_to_name(p)} vel52 hit: pitch", round(c, 2), abs(c) <= 5, "|c|<=5")
    speed(rep, inst, "sustain", [74, 77, 81, 86, 89, 93, 98, 101, 105])


# ---------------------------------------------------------------------------------------------- glockenspiel
def test_glockenspiel(rep):
    inst = bells.INSTRUMENTS["glockenspiel"]()
    standard_battery(rep, inst, pitched=["sustain", "hit"], sustained=["sustain"])
    chromatic_pitch(rep, inst, "sustain", 79, 108, t0=0.08, t1=1.2)
    c30 = centroid_early(inst.render([NoteEvent(93, 0, 2.0, 30, "sustain")], seed=3))
    c120 = centroid_early(inst.render([NoteEvent(93, 0, 2.0, 120, "sustain")], seed=3))
    rep.check("timbre: centroid vel120 / vel30 (A6)", round(c120 / c30, 3), c120 / c30 >= 1.08, ">= 1.08",
              f"{c30:.0f} -> {c120:.0f} Hz")
    lv = [lufs_momentary_max(inst.render([NoteEvent(93, 0, 1.0, v, "sustain")], seed=3)) for v in range(20, 128, 12)]
    mono = all(b >= a - 0.5 for a, b in zip(lv[:-1], lv[1:]))
    rep.check("velocity -> level monotonic (A6, vel 20..116)", mono, mono, "", " ".join(f"{v:.1f}" for v in lv))
    # round robin: the same note twice is not a copy
    y = inst.render([NoteEvent(86, 0.0, 0.5, 90, "sustain"), NoteEvent(86, 0.6, 0.5, 90, "sustain")], seed=1)
    a, b = y[: int(0.5 * SR)], y[int(0.6 * SR): int(1.1 * SR)]
    corr = float(np.sum(a * b) / np.sqrt(np.sum(a * a) * np.sum(b * b)))
    rep.check("round robin: repeated note differs (corr)", round(corr, 3), corr < 0.98, "< 0.98")
    for p in (79, 96, 108):
        y = inst.render([NoteEvent(p, 0.0, 0.3, 110, "hit")], seed=5)
        r = release_report(y, 0.3)
        rep.check(f"hit {midi_to_name(p)}: tail fits", round(r["end_level_dbfs"], 1), r["end_level_dbfs"] < -70, "< -70 dBFS")
        rep.info(f"hit {midi_to_name(p)}: largest rise in the free ring (dB)", round(r["max_rise_db"], 2),
                 "natural beating of the recorded bar (let ring, no note-off release)")
    # mallet asynchrony inside chords stays within 4 ms
    y = inst.render([NoteEvent(p, 0.5, 1.0, 100, "hit") for p in (86, 93, 98)], seed=2)
    on = onset_time(y)
    rep.check("chord onset within 0..4 ms of the written time", round((on - 0.5) * 1000, 2), -0.5 <= (on - 0.5) * 1000 <= 4.5, "ms")
    inst.render([NoteEvent(93, 0, 1.5, 127, "sustain")], seed=4)
    rep.check("limiter idle: single note vel127", round(inst.last_gr_db, 2), inst.last_gr_db == 0.0, "0 dB")
    inst.render([NoteEvent(p, 0, 2.0, 127, "sustain") for p in (81, 86, 89, 93)], seed=4)
    rep.info("limiter gain reduction: 4-note fff chord (dB)", round(inst.last_gr_db, 2))
    seq = [NoteEvent(p, 0.2 + 0.3125 * k, 0.29, 80, "sustain") for k, p in enumerate([86, 93, 94, 93, 98, 105, 106, 105])]
    y = inst.render(seq, seed=8)
    bad = clicks_away_from_onsets(y, [e.start for e in seq])
    rep.check("clicks away from onsets (phrase)", len(bad), len(bad) == 0, "0", str(bad[:3]))
    speed(rep, inst, "sustain", [86, 89, 93, 98, 101, 105, 94, 97], voices=2)


# ---------------------------------------------------------------------------------------------- music box
def test_music_box(rep):
    inst = bells.INSTRUMENTS["music_box"]()
    standard_battery(rep, inst, pitched=["hit"])
    chromatic_pitch(rep, inst, "hit", 72, 108, t0=0.03, t1=0.6)
    c30 = centroid_early(inst.render([NoteEvent(90, 0, 2.0, 30, "hit")], seed=3))
    c120 = centroid_early(inst.render([NoteEvent(90, 0, 2.0, 120, "hit")], seed=3))
    rep.check("timbre: centroid vel120 / vel30 (F#6)", round(c120 / c30, 3), c120 / c30 >= 1.08, ">= 1.08",
              f"{c30:.0f} -> {c120:.0f} Hz")
    for p in (72, 108):
        y = inst.render([NoteEvent(p, 0.0, 0.3, 110, "hit")], seed=5)
        r = release_report(y, 0.3)
        rep.check(f"{midi_to_name(p)}: tail fits", round(r["end_level_dbfs"], 1), r["end_level_dbfs"] < -70, "< -70 dBFS")
        rep.check(f"{midi_to_name(p)}: no re-swell", round(r["max_rise_db"], 2), r["max_rise_db"] < 4.0, "< 4 dB")
    # re-plucked tine (damper wire) and a phrase: no clicks away from the plucks
    seq = [NoteEvent(86, 0.3 + 0.16 * k, 0.15, 90, "hit") for k in range(6)]
    seq += [NoteEvent(p, 1.6 + 0.3125 * k, 0.3, 80, "hit") for k, p in enumerate([86, 93, 94, 93, 91, 89, 88, 85, 86])]
    y = inst.render(seq, seed=8)
    bad = clicks_away_from_onsets(y, [e.start for e in seq], guard=0.02)
    rep.check("clicks away from plucks (re-plucks + phrase)", len(bad), len(bad) == 0, "0", str(bad[:3]))
    # the cylinder's timing wander is small
    devs = []
    for s in range(6):
        y = inst.render([NoteEvent(88, 0.5, 0.5, 100, "hit")], seed=s)
        devs.append((onset_time(y, 0.2) - 0.5) * 1000)
    rep.check("onset wander |max| (ms)", round(float(np.max(np.abs(devs))), 2), np.max(np.abs(devs)) <= 5.0, "<= 5 ms")
    speed(rep, inst, "hit", [74, 77, 81, 86, 89, 93, 98, 101, 105], voices=3)


# ---------------------------------------------------------------------------------------------- coins
def test_coins(rep):
    from bells_coins import KEYMAP, TAKES
    inst = bells.INSTRUMENTS["coins"]()
    standard_battery(rep, inst, pitched=[])
    for key in sorted(KEYMAP):
        lv = []
        for v in (30, 96, 120):
            y = inst.render([NoteEvent(key, 0.0, 2.0, v, "hit")], seed=2)
            lv.append(lufs_momentary_max(y))
        rep.check(f"key {key} level vel96", round(lv[1], 2), abs(lv[1] + 20) <= 3.0, "-20+-3 LUFS(M max)", KEYMAP[key])
        rep.check(f"key {key} dynamic range vel30->120", round(lv[2] - lv[0], 2), lv[2] - lv[0] >= 10, ">= 10 dB")
        ys = inst.render([NoteEvent(key, 0.0, 2.0, 30, "hit")], seed=2)
        yl = inst.render([NoteEvent(key, 0.0, 2.0, 120, "hit")], seed=2)
        cs, cl = spectral_centroid(ys), spectral_centroid(yl)
        rep.check(f"key {key} brighter at vel120", round(cl / cs, 3), cl / cs >= 1.03, ">= 1.03", f"{cs:.0f} -> {cl:.0f} Hz")
        y = inst.render([NoteEvent(key, 0.0, 0.5, 127, "hit")], seed=3)
        rep.check(f"key {key} peak vel127", round(peak_db(y), 2), peak_db(y) <= -3.0, "<= -3 dBFS")
        rep.check(f"key {key} DC", float(np.max(np.abs(dc_offset(y)))), float(np.max(np.abs(dc_offset(y)))) < 1e-3, "< 1e-3")
        r = release_report(y, 0.5)
        rep.check(f"key {key} tail fits", round(r["end_level_dbfs"], 1), r["end_level_dbfs"] < -70, "< -70 dBFS")
        sc = click_score(y, len(y) / SR - 0.03)
        rep.check(f"key {key} no click at buffer end", round(sc, 2), sc < 12, "< 12 dB")
    # the take matches the requested sweep length
    from bells_coins import Coins
    c = Coins()
    rep.check("take for a 0.5 s up-sweep = fastAsc", TAKES[61][c.choose_take(61, 0.5, {})][1][-1],
              c.choose_take(61, 0.5, {}) == 0)
    rep.check("take for a 4.5 s up-sweep = slowAsc", TAKES[61][c.choose_take(61, 4.5, {})][1][-1],
              c.choose_take(61, 4.5, {}) == 2)
    # align=end puts the loudest moment near the event end
    y = inst.render([NoteEvent(60, 1.0, 2.5, 100, "hit", params={"align": "end"})], seed=1)
    from core.analysis import loudness_curve
    t, lk = loudness_curve(y, 0.4, 0.05)
    tpk = float(t[int(np.argmax(lk))])
    rep.check("align=end: loudness peak near event end (s)", round(tpk - 3.5, 2), abs(tpk - 3.5) <= 0.4, "|dt| <= 0.4 s")
    # a short down-sweep (shorter than every take) becomes a partial sweep peaking at the event end
    for dur in (0.5, 1.0):
        y = inst.render([NoteEvent(60, 0.5, dur, 96, "hit")], seed=1)
        t, lk = loudness_curve(y, 0.4, 0.05)
        tp = float(t[int(np.argmax(lk))]) - 0.5
        rep.check(f"key 60 {dur} s sweep: loudest moment at the event end (s)", round(tp - dur, 2), abs(tp - dur) <= 0.25, "|dt| <= 0.25 s")
    # coins tuned: the head cell as single coins
    for p in (98, 105, 106):
        y = inst.render([NoteEvent(62, 0.0, 0.5, 80, "hit", params={"pitches": [p]})], seed=1)
        cc = measure_f0(y, midi_to_hz(p), 0.3, 0.9, search_cents=60)["cents"]     # after the last bounce
        rep.check(f"coin tuned to {midi_to_name(p)}", round(cc, 2), abs(cc) <= 5.0, "|c|<=5")
    try:
        inst.render([NoteEvent(64, 0, 0.5, 80, "hit")])
        rep.check("unmapped key rejected", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check("unmapped key rejected", True, True, "PlayabilityError")
    ev = [NoteEvent(k, 0.2 + 0.5 * i, 0.4, 100, "hit") for i, k in enumerate([60, 61, 62, 63, 62, 62])]
    y = inst.render(ev, seed=4)
    rep.check("6 overlapping strokes: peak", round(peak_db(y), 2), peak_db(y) < -1.0, "< -1 dBFS")
    rep.check("6 overlapping strokes: true peak", round(true_peak_db(y), 2), true_peak_db(y) < -0.5, "< -0.5 dBTP")


def main(ids):
    t0 = time.time()
    reports = []
    ok = True
    for i in ids:
        rep = Report(i)
        globals()["test_" + i](rep)
        ok &= rep.finish(None, exit=False)
        reports.append({"name": i, "failures": len(rep.failures), "rows": rep.rows})
    total = sum(len(r["rows"]) for r in reports)
    fails = sum(r["failures"] for r in reports)
    print(f"\n== bells: {total} rows, {fails} failures, {time.time() - t0:.1f}s")
    if set(ids) == {"celesta", "glockenspiel", "music_box", "coins"}:
        (HERE / "test_results.json").write_text(json.dumps({"name": "bells", "failures": fails, "seconds": round(time.time() - t0, 1),
                                                           "reports": reports}, indent=1, default=str), encoding="utf-8", newline="\n")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main(sys.argv[1:] or ["celesta", "glockenspiel", "music_box", "coins"])
