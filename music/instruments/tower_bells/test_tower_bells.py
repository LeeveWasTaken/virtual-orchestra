"""Tests for the tower_bells folder: core.testkit.standard_battery on both ids + instrument-specific checks.

    python music/instruments/tower_bells/test_tower_bells.py                  # both
    python music/instruments/tower_bells/test_tower_bells.py church_bell      # one

Writes test_results.json (when both run) and exits 1 on any failure.

Pitch definitions (README "Pitch"): tubular_bells = f(mode 4) / 2, measured directly on mode 4 (the battery's
own pitch section is skipped for this id: at the strike note itself a tube has no partial, so measure_f0 would
fit modes 4-6 to harmonics 2-4 - that virtual-pitch estimate is reported as info). church_bell = the prime
(= nominal / 2 = 2 x hum), measured by the unmodified battery and here at every semitone, plus nominal and hum.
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
from scipy import signal

from core import SR
from core.analysis import (find_clicks, lufs_momentary_max, measure_f0, peak_db, release_report, spectral_centroid,
                           true_peak_db)
from core.events import NoteEvent
from core.instrument import PlayabilityError
from core.testkit import Report, standard_battery
from core.theory import midi_to_hz, midi_to_name

import instrument as tower


def centroid_early(y, t1=0.25):
    return spectral_centroid(y[: int(t1 * SR)])


def onset_time(y, thr=0.02):
    a = np.abs(y).max(axis=1)
    return int(np.argmax(a > thr * a.max())) / SR


def clicks_away_from_onsets(y, onsets, guard=0.015):
    return [(round(t, 3), round(ex, 1)) for (t, ex) in find_clicks(y) if min(abs(t - o) for o in onsets) > guard]


def band_level_db(y, f_lo, f_hi, t0, t1):
    m = y[int(t0 * SR): int(t1 * SR)].mean(axis=1)
    sos = signal.butter(4, [f_lo, f_hi], "band", fs=SR, output="sos")
    b = signal.sosfilt(sos, m)
    return 10 * np.log10(np.mean(b ** 2) + 1e-30)


def corr(a, b):
    n = min(len(a), len(b))
    a, b = a[:n].ravel(), b[:n].ravel()
    return float(np.sum(a * b) / np.sqrt(np.sum(a * a) * np.sum(b * b) + 1e-30))


def speed(rep, inst, pitches, step, seconds, voices, dur, label, limit=40.0):
    rng = np.random.default_rng(0)
    ev, t, k = [], 0.0, 0
    while t < seconds:
        for v in range(voices):
            p = int(pitches[(k * 3 + v * 2 + int(rng.integers(0, 3))) % len(pitches)])
            ev.append(NoteEvent(p, t + 0.001 * v, dur, 70 + 25 * rng.random(), "hit"))
        t += step
        k += 1
    t0 = time.time()
    inst.render(ev, seed=1, strict=False)
    dt = time.time() - t0
    rep.check(f"render speed: {label} ({len(ev)} notes)", round(dt, 2), dt < limit, f"< {limit:.0f} s")


# ---------------------------------------------------------------------------------------------- tubular bells
def test_tubular_bells(rep):
    from tower_bells_chimes import LOW, HIGH
    inst = tower.INSTRUMENTS["tubular_bells"]()
    standard_battery(rep, inst, pitched=["hit"], skip=("pitch",))

    # pitch: mode 4 at 2 x the strike note, every semitone, three velocities (different takes)
    worst, where, vworst, vwhere = 0.0, "", 0.0, ""
    for p in range(LOW, HIGH + 1):
        for v in (40, 96, 122):
            y = inst.render([NoteEvent(p, 0.0, 2.0, v, "hit")], seed=v)
            m = measure_f0(y, 2 * midi_to_hz(p), t0=0.1, t1=1.5, search_cents=100)
            if abs(m["cents"]) > abs(worst) or m["method"] != "fundamental":
                worst, where = m["cents"] if m["method"] == "fundamental" else 999.0, f"{midi_to_name(p)} v{v} {inst.last_choice[0]}"
            vp = measure_f0(y, midi_to_hz(p), t0=0.03, t1=0.6)["cents"]
            if abs(vp) > abs(vworst):
                vworst, vwhere = vp, f"{midi_to_name(p)} v{v}"
    rep.check("pitch (mode 4 / 2) every semitone x 3 velocities, worst", round(worst, 2), abs(worst) <= 5.0, "|c|<=5", where)
    rep.info("virtual-pitch fit of modes 4-6 (measure_f0 harmonics), worst cents", round(vworst, 1),
             f"{vwhere}; not the tuning reference (README: Pitch)")
    # every take, played at its own tube: tuning and level
    lv = []
    for t in inst.takes:
        y = inst.render([NoteEvent(t.tube, 0.0, 2.0, 96, "hit", params={"take": t.key})], seed=1)
        c = measure_f0(y, 2 * midi_to_hz(t.tube), t0=0.1, t1=1.5, search_cents=100)["cents"]
        lv.append((lufs_momentary_max(y), t.key))
        if abs(c) > 5.0:
            rep.check(f"pitch take {t.key}", round(c, 2), False, "|c|<=5")
    rep.check(f"pitch: all {len(inst.takes)} takes at their own tube within 5 c", True, True)
    vals = np.array([v for v, _ in lv])
    rep.check("loudness spread over every take (own tube, vel 96)", round(float(np.ptp(vals)), 2), np.ptp(vals) <= 4.0,
              "<= 4 dB", f"min {min(lv)[1]} {vals.min():.1f} / max {max(lv)[1]} {vals.max():.1f}")
    # session colouration: TB3 against TB2 on the tubes both recorded (1/3-octave profile, first 1.5 s)
    import warnings
    from tower_bells_chimes import processed, third_octave_profile
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        d0, d1 = [], []
        eq = inst.eq.get("TB3", ())
        for t in inst.takes:
            if t.session != "TB3":
                continue
            refs = [r for r in inst.takes if r.session == "TB2" and r.tube == t.tube]
            if not refs:
                continue
            ref = np.nanmean([third_octave_profile(processed(r.path, r.tube)[0], r.tube) for r in refs], axis=0)
            for e, acc in (((), d0), (eq, d1)):
                d = third_octave_profile(processed(t.path, t.tube, e)[0], t.tube) - ref
                acc.append(np.sqrt(np.nanmean(d ** 2)))
    rep.check("session EQ: TB3 vs TB2 band distance (dB RMS, 11 shared tubes)", round(float(np.mean(d1)), 2),
              np.mean(d1) < np.mean(d0) - 2.0, "at least 2 dB closer", f"without EQ {np.mean(d0):.2f} dB")
    # velocity -> level monotonic, and timbre opens up with velocity
    for p in (62, 69, 76):
        l = [lufs_momentary_max(inst.render([NoteEvent(p, 0, 1.5, v, "hit")], seed=3)) for v in range(16, 128, 12)]
        mono = all(b >= a - 0.75 for a, b in zip(l[:-1], l[1:]))
        rep.check(f"velocity -> level monotonic ({midi_to_name(p)}, vel 16..124)", mono, mono, "steps >= -0.75 dB",
                  " ".join(f"{x:.1f}" for x in l))
        c30 = centroid_early(inst.render([NoteEvent(p, 0, 2.0, 30, "hit")], seed=3))
        c120 = centroid_early(inst.render([NoteEvent(p, 0, 2.0, 120, "hit")], seed=3))
        rep.check(f"timbre: centroid vel120 / vel30 ({midi_to_name(p)})", round(c120 / c30, 3), c120 / c30 >= 1.08, ">= 1.08",
                  f"{c30:.0f} -> {c120:.0f} Hz")
    # brightness is continuous in velocity although the choice moves between takes, layers and sessions
    lo_step, hi_step, where = 9.0, 0.0, ""
    for p in (61, 62, 66, 69, 73, 76):
        cs = np.array([centroid_early(inst.render([NoteEvent(p, 0, 2.0, v, "hit")], seed=5)) for v in range(10, 128, 6)])
        r = cs[1:] / cs[:-1]
        if r.min() < lo_step:
            lo_step, where = float(r.min()), midi_to_name(p)
        hi_step = max(hi_step, float(r.max()))
    rep.check("brightness vs velocity (vel 10..124 step 6, 6 pitches): worst downward step", round(lo_step, 3),
              lo_step >= 0.97, ">= 0.97 (centroid ratio)", where)
    rep.check("brightness vs velocity: largest upward step", round(hi_step, 3), hi_step <= 1.12, "<= 1.12")
    # damper (default): falls at note-off; let ring (damp False): rings and fits the tail; light damper
    for p in (60, 69, 77):
        y = inst.render([NoteEvent(p, 0.0, 1.0, 100, "hit")], seed=7)
        r = release_report(y, 1.0)
        rep.check(f"damper {midi_to_name(p)}: drop 0.5 s after note-off", round(r["drop_0_5s_db"], 1), r["drop_0_5s_db"] >= 30, ">= 30 dB")
        sc = clicks_away_from_onsets(y, [0.0])
        rep.check(f"damper {midi_to_name(p)}: no click", len(sc), len(sc) == 0, "0", str(sc[:3]))
        y = inst.render([NoteEvent(p, 0.0, 0.5, 100, "hit", params={"damp": False})], seed=7)
        r = release_report(y, 0.5)
        rep.check(f"let ring {midi_to_name(p)}: still sounding 2 s after note-off (drop)", round(r["drop_0_5s_db"], 1),
                  band_level_db(y, 1.6 * midi_to_hz(p), 2.4 * midi_to_hz(p), 2.4, 2.6) > band_level_db(y, 1.6 * midi_to_hz(p), 2.4 * midi_to_hz(p), 0.1, 0.3) - 30,
                  "mode 4 at 2.5 s > -30 dB re strike")
        rep.check(f"let ring {midi_to_name(p)}: tail fits (end level)", round(r["end_level_dbfs"], 1), r["end_level_dbfs"] < -70, "< -70 dBFS")
        r2 = release_report(y, 0.5, win=1.5)
        rep.check(f"let ring {midi_to_name(p)}: no re-swell (1.5 s windows)", round(r2["max_rise_db"], 2), r2["max_rise_db"] < 4.0, "< 4 dB")
        rep.info(f"let ring {midi_to_name(p)}: largest rise, 50 ms windows (dB)", round(r["max_rise_db"], 2),
                 "natural beating of the recorded tube (split bending-mode pair)")
        rep.info(f"let ring {midi_to_name(p)}: T60 (s)", r["t60_s"])
    y = inst.render([NoteEvent(69, 0.0, 1.0, 100, "hit", params={"damp": 2.5})], seed=7)
    r = release_report(y, 1.0)
    rep.check("light damper (damp=2.5): 0.5 s drop between 5 and 25 dB", round(r["drop_0_5s_db"], 1), 5 <= r["drop_0_5s_db"] <= 25, "5..25 dB")
    # repeated notes: round robin over real strikes; phrase with re-strikes: no clicks
    y = inst.render([NoteEvent(62, 0.0, 0.6, 96, "hit"), NoteEvent(62, 0.7, 0.6, 96, "hit")], seed=1)
    a, b = y[: int(0.6 * SR)], y[int(0.7 * SR): int(1.3 * SR)]
    rep.check("round robin: repeated D4 differs (corr)", round(corr(a, b), 3), corr(a, b) < 0.98, "< 0.98", " / ".join(inst.last_choice))
    seq = [NoteEvent(62, 0.2 + 0.4 * k, 0.6, 80 + 5 * k, "hit") for k in range(5)]
    seq += [NoteEvent(p, 2.4 + 0.625 * k, 0.55 if k < 3 else 1.2, 90, "hit") for k, p in enumerate([62, 69, 70, 69, 67, 65, 64, 61, 62])]
    y = inst.render(seq, seed=8)
    bad = clicks_away_from_onsets(y, [e.start for e in seq])
    rep.check("clicks away from onsets (re-strikes, damper falls, phrase)", len(bad), len(bad) == 0, "0", str(bad[:3]))
    # chords: struck one after another within 0..25 ms
    y = inst.render([NoteEvent(p, 0.5, 1.0, 100, "hit") for p in (62, 65, 69, 74)], seed=2)
    on = onset_time(y)
    rep.check("chord: first onset at the written time (ms)", round((on - 0.5) * 1000, 2), -0.5 <= (on - 0.5) * 1000 <= 2.0, "0..2 ms")
    # safety limiter idle on single notes and ordinary chords
    for p in range(LOW, HIGH + 1):
        y = inst.render([NoteEvent(p, 0, 1.5, 127, "hit")], seed=4)
        if inst.last_gr_db > 0 or peak_db(y) > -3.0:
            rep.check(f"single note vel127 {midi_to_name(p)}: peak / limiter", round(peak_db(y), 2), False, "<= -3 dBFS, 0 dB GR")
    rep.check("every note vel127: peak <= -3 dBFS and limiter idle", True, True)
    inst.render([NoteEvent(p, 0, 2.0, 100, "hit") for p in (62, 69)], seed=4)
    rep.check("limiter idle: 2-note chord vel100", round(inst.last_gr_db, 2), inst.last_gr_db == 0.0, "0 dB")
    inst.render([NoteEvent(p, 0, 2.0, 127, "hit") for p in (62, 65, 69, 74)], seed=4)
    rep.info("limiter gain reduction: 4-note fff chord (dB)", round(inst.last_gr_db, 2))
    try:
        inst.render([NoteEvent(60 + 3 * k, 0, 1.0, 80, "hit") for k in range(5)])
        rep.check("5 simultaneous notes rejected", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check("5 simultaneous notes rejected", True, True, "PlayabilityError")
    speed(rep, inst, [62, 65, 69, 70, 74, 77, 61, 64], 0.625, 120.0, 2, 0.55, "120 s of 2-voice quarter notes")


# ---------------------------------------------------------------------------------------------- church bell
def test_church_bell(rep):
    from tower_bells_church import LOW, HIGH, MINOR_THIRD
    inst = tower.INSTRUMENTS["church_bell"]()
    standard_battery(rep, inst, pitched=["hit"])
    # prime (strike note), nominal (2x), hum (0.5x) and the minor-third tierce at every semitone
    worst = {"prime": (0.0, ""), "nominal": (0.0, ""), "hum": (0.0, ""), "tierce": (0.0, "")}
    for p in range(LOW, HIGH + 1):
        y = inst.render([NoteEvent(p, 0.0, 1.0, 96, "hit")], seed=p)
        f = midi_to_hz(p)
        for name, ratio, t0, t1 in (("prime", 1.0, 0.03, 0.6), ("nominal", 2.0, 0.03, 0.6), ("hum", 0.5, 0.5, 6.0),
                                    ("tierce", MINOR_THIRD, 0.03, 1.5)):
            c = measure_f0(y, f * ratio, t0=t0, t1=t1, search_cents=60)["cents"]
            if abs(c) > abs(worst[name][0]):
                worst[name] = (c, midi_to_name(p))
    for name, (c, w) in worst.items():
        rep.check(f"{name} every semitone D2-D4 (worst cents)", round(c, 2), abs(c) <= 5.0, "|c|<=5", w)
    # velocity changes brightness (harder strikes excite upper partials more)
    for p in (38, 50, 62):
        c30 = centroid_early(inst.render([NoteEvent(p, 0, 1.0, 30, "hit")], seed=3))
        c120 = centroid_early(inst.render([NoteEvent(p, 0, 1.0, 120, "hit")], seed=3))
        rep.check(f"timbre: centroid vel120 / vel30 ({midi_to_name(p)})", round(c120 / c30, 3), c120 / c30 >= 1.08, ">= 1.08",
                  f"{c30:.0f} -> {c120:.0f} Hz")
        l = [lufs_momentary_max(inst.render([NoteEvent(p, 0, 1.0, v, "hit")], seed=3)) for v in range(16, 128, 12)]
        mono = all(b >= a - 0.5 for a, b in zip(l[:-1], l[1:]))
        rep.check(f"velocity -> level monotonic ({midi_to_name(p)})", mono, mono, "", " ".join(f"{x:.1f}" for x in l))
    # long tail: rings 8+ s, fits in `tail`, no re-swell; the hum outlasts the nominal (the late sound is hum +
    # prime + tierce: the dark minor-third hum of a big bell)
    for p in (38, 50, 62):
        y = inst.render([NoteEvent(p, 0.0, 0.5, 100, "hit")], seed=5)
        r = release_report(y, 0.05)
        rep.check(f"{midi_to_name(p)}: T60 (s)", r["t60_s"], r["t60_s"] is not None and 7.0 <= r["t60_s"] <= 15.5, "7..15.5 s")
        rep.check(f"{midi_to_name(p)}: tail fits (end level)", round(r["end_level_dbfs"], 1), r["end_level_dbfs"] < -70, "< -70 dBFS")
        rep.check(f"{midi_to_name(p)}: no re-swell in the ring", round(r["max_rise_db"], 2), r["max_rise_db"] < 4.0, "< 4 dB")
        f = midi_to_hz(p)
        def lvl(ratio, t0, t1):
            return band_level_db(y, f * ratio * 0.97, f * ratio * 1.03, t0, t1)
        d_hum = (lvl(0.5, 0.1, 0.6) - lvl(0.5, 6.0, 6.5)) / 6.0
        d_nom = (lvl(2.0, 0.1, 0.6) - lvl(2.0, 6.0, 6.5)) / 6.0
        rep.check(f"{midi_to_name(p)}: hum decays slower than nominal (dB/s)", round(d_hum, 2), d_hum < d_nom, "< nominal",
                  f"hum {d_hum:.2f} / nominal {d_nom:.2f} dB/s")
        late = lvl(MINOR_THIRD, 5.0, 6.0) - lvl(2.0, 5.0, 6.0)
        rep.info(f"{midi_to_name(p)}: tierce re nominal at 5-6 s (dB)", round(late, 1))
        # a big bell keeps singing between tolls (one bar = 2.5 s)
        from core.analysis import loudness_curve
        tl, lk = loudness_curve(y, 0.4, 0.05)
        ring = float(lk[np.argmin(np.abs(tl - 2.5))] - lk.max())
        rep.check(f"{midi_to_name(p)}: loudness 2.5 s after the strike re its max", round(ring, 1), ring >= -16.0, ">= -16 dB")
    # strokes differ (swinging bell: hand/backstroke, small per-stroke variation), yet stay level-consistent
    y = inst.render([NoteEvent(50, 0.0, 1.0, 96, "hit"), NoteEvent(50, 5.0, 1.0, 96, "hit")], seed=1)
    a, b = y[: int(2.0 * SR)], y[int(5.0 * SR): int(7.0 * SR)]
    rep.check("hand- vs backstroke differ (corr first 2 s)", round(corr(a, b), 3), corr(a, b) < 0.98, "< 0.98")
    ls = [lufs_momentary_max(inst.render([NoteEvent(50, 0.0, 1.0, 96, "hit")], seed=s)) for s in range(6)]
    rep.check("stroke-to-stroke loudness spread (6 seeds, D3 vel 96)", round(float(np.ptp(ls)), 2), np.ptp(ls) <= 1.5, "<= 1.5 dB")
    # the toll: D3 every 2.5 s, varied velocity, 12 strokes (overlapping rings)
    toll = [NoteEvent(50, 0.3 + 2.5 * k, 2.0, [92, 80, 100, 86, 110, 76][k % 6], "hit") for k in range(12)]
    y = inst.render(toll, seed=2)
    rep.check("toll D3 x12: peak", round(peak_db(y), 2), peak_db(y) < -1.0, "< -1 dBFS", f"limiter {inst.last_gr_db:.2f} dB")
    rep.check("toll D3 x12: true peak", round(true_peak_db(y), 2), true_peak_db(y) < -0.5, "< -0.5 dBTP")
    bad = clicks_away_from_onsets(y, [e.start for e in toll])
    rep.check("toll D3 x12: clicks away from strikes", len(bad), len(bad) == 0, "0", str(bad[:3]))
    for p in range(LOW, HIGH + 1):
        y = inst.render([NoteEvent(p, 0, 1.0, 127, "hit")], seed=4)
        if inst.last_gr_db > 0 or peak_db(y) > -3.0:
            rep.check(f"single bell vel127 {midi_to_name(p)}: peak / limiter", round(peak_db(y), 2), False, "<= -3 dBFS, 0 dB GR")
    rep.check("every bell vel127: peak <= -3 dBFS and limiter idle", True, True)
    inst.render([NoteEvent(p, 0, 1.0, 96, "hit") for p in (38, 45, 50)], seed=4)
    rep.check("limiter idle: 3 bells vel 96 together", round(inst.last_gr_db, 2), inst.last_gr_db == 0.0, "0 dB")
    try:
        inst.render([NoteEvent(40 + 4 * k, 0, 1.0, 80, "hit") for k in range(4)])
        rep.check("4 simultaneous bells rejected", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check("4 simultaneous bells rejected", True, True, "PlayabilityError")
    speed(rep, inst, [38, 45, 50, 53, 57, 62], 2.5, 120.0, 1, 2.4, "120 s toll, one stroke per bar")


def main(ids):
    t0 = time.time()
    reports, ok = [], True
    for i in ids:
        rep = Report(i)
        globals()["test_" + i](rep)
        ok &= rep.finish(None, exit=False)
        reports.append({"name": i, "failures": len(rep.failures), "rows": rep.rows})
    total = sum(len(r["rows"]) for r in reports)
    fails = sum(r["failures"] for r in reports)
    print(f"\n== tower_bells: {total} rows, {fails} failures, {time.time() - t0:.1f}s")
    if set(ids) == {"tubular_bells", "church_bell"}:
        with open(HERE / "test_results.json", "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"name": "tower_bells", "failures": fails, "seconds": round(time.time() - t0, 1),
                                "reports": reports}, indent=1, default=str) + "\n")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main(sys.argv[1:] or ["tubular_bells", "church_bell"])
