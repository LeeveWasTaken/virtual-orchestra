"""Tests for the `cellos` instrument. Run from the repo root:

    python music/instruments/cellos/test_cellos.py

Exits 1 on any failure; writes test_results.json next to this file.

Contract exception (argued in README.md, "Pitch measurement"): the battery's pitch step uses
core.analysis.measure_f0, a single spectral-peak picker. On a cello SECTION (several players, vibrato,
tremolo AM, short decaying notes) that peak wanders by +-10..50 cents although the pitch is right; on
synthetic sections with a known mean pitch it errs 6-11 cents RMS (max 12-33), YIN about 1 (check
'estimator validation' below). So the battery runs with skip=("pitch",) and the SAME probes, windows and
+-5 cent tolerance are checked with YIN (cellos_dsp.yin_mean); measure_f0's reading is kept in the report
as info for every probe.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
from core.analysis import (click_score, find_clicks, loudness_curve, lufs_momentary_max, measure_f0,  # noqa: E402
                           peak_db, release_report, spectral_centroid, true_peak_db)
from core.events import NoteEvent  # noqa: E402
from core.instrument import PlayabilityError  # noqa: E402
from core.testkit import Report, standard_battery  # noqa: E402
from core.theory import midi_to_hz, midi_to_name  # noqa: E402
from cellos_dsp import PAT_MAX_LEAD, attack_points, env_db, first_crossing, yin_mean  # noqa: E402
from instrument import INSTRUMENTS  # noqa: E402

SIXTEENTH = 0.625 / 4
FIGURE = [0, 0, 0, 3, 0, 0, 2, 0]           # D D D F D D E D (semitones over D)
LINE_LUFS = {"staccato": -21.0, "pizzicato": -22.0}   # README: a line of eighths at vel 96 (momentary max)


def probes(lo, hi, step=5):
    ps = list(range(int(lo), int(hi) + 1, step))
    if ps[-1] != hi:
        ps.append(int(hi))
    return ps


def hf_onsets(y, grid, sr=SR):
    """Onsets in a dense passage: 1.5-8 kHz band envelope (bow attack noise), per grid point the time the
    envelope rises half-way (in dB) from the local floor before the note to its peak after it."""
    from scipy import signal
    sos = signal.butter(4, [1500, 8000], "band", fs=sr, output="sos")
    h = signal.sosfilt(sos, y.mean(axis=1))
    t, e = env_db(h, 0.002, 0.00025)
    out = []
    for g in grid:
        m0 = (t > g - 0.04) & (t < g - 0.006)
        m1 = (t >= g - 0.006) & (t < g + 0.10)
        floor, pk = e[m0].min(), e[m1].max()
        out.append(first_crossing(t, e, floor + 0.5 * (pk - floor), g - 0.02) - g)
    return np.array(out)


def main():
    rep = Report("cellos")
    t_start = time.time()
    inst = INSTRUMENTS["cellos"]()
    arts = list(inst.ranges)

    # ---- 1. the standard battery (pitch step replaced, see module docstring) -------------------------
    standard_battery(rep, inst, pitched=arts, sustained=["sustain", "legato", "tremolo"], skip=("pitch",))

    # ---- 2. pitch: YIN at the battery's probes, same windows, +-5 cents -------------------------------
    worst = 0.0
    for art in arts:
        lo, hi = inst.ranges[art]
        short = art in ("staccato", "pizzicato")
        for p in probes(lo, hi):
            y = inst.render([NoteEvent(p, 0.0, 2.0, 96, art)], seed=1)
            t0, t1 = (0.03, 0.6) if short else (0.12, 2.0)
            c, sd = yin_mean(y, midi_to_hz(p), t0, t1)
            mf = measure_f0(y, midi_to_hz(p), t0=t0, t1=t1)["cents"]
            worst = max(worst, abs(c))
            rep.check(f"pitch(YIN) {art} {midi_to_name(p)}", round(c, 2), abs(c) <= 5.0, "|c|<=5",
                      f"measure_f0 {mf:+.1f}, YIN spread {sd:.1f}")
    rep.info("pitch(YIN) worst |cents|", round(worst, 2))

    # ---- 3. estimator validation on synthetic sections with known pitch ---------------------------------
    rng = np.random.default_rng(1)
    errs_y, errs_m = [], []
    for k in range(12):
        midi = [38, 45, 50, 57, 64, 71][k % 6]
        f0 = midi_to_hz(midi)
        n = int(2.2 * SR)
        tt = np.arange(n) / SR
        y = np.zeros(n)
        det = rng.normal(0, 8, 8)
        det -= det.mean()
        for pl in range(8):
            cents = det[pl] + rng.uniform(12, 30) * np.sin(2 * np.pi * rng.uniform(4.8, 6.2) * tt + rng.uniform(0, 6.3))
            amp = 1.0 if k % 3 else 0.55 + 0.45 * np.sign(np.sin(2 * np.pi * rng.uniform(7, 10) * tt + rng.uniform(0, 6)))
            ph = 2 * np.pi * np.cumsum(f0 * 2 ** (cents / 1200)) / SR
            for h in range(1, 13):
                y += amp * np.sin(h * ph + rng.uniform(0, 6.3)) / h
        errs_y.append(yin_mean(y, f0, 0.12, 2.0)[0])
        errs_m.append(measure_f0(y, f0, t0=0.12, t1=2.0)["cents"])
    ry, rm = float(np.sqrt(np.mean(np.square(errs_y)))), float(np.sqrt(np.mean(np.square(errs_m))))
    rep.check("estimator validation: YIN RMS error (synthetic sections)", round(ry, 2), ry <= 2.5, "<= 2.5 cents",
              f"max {np.max(np.abs(errs_y)):.1f}")
    rep.info("estimator validation: measure_f0 RMS error", round(rm, 2), f"max {np.max(np.abs(errs_m)):.1f} cents")

    # ---- 4. short articulations: level, consistency, dynamics, headroom, tails ---------------------------
    for art in ("staccato", "pizzicato"):
        lo, hi = inst.ranges[art]
        vals = {}
        for p in probes(lo, hi, 3):
            y = inst.render([NoteEvent(p, 0.0, 0.3125, 96, art)], seed=2)
            vals[midi_to_name(p)] = lufs_momentary_max(y)
        v = np.array(list(vals.values()))
        rep.check(f"loudness spread {art}", round(float(np.ptp(v)), 2), np.ptp(v) <= 6.0, "<= 6 dB",
                  f"min {min(vals, key=vals.get)} {v.min():.1f} / max {max(vals, key=vals.get)} {v.max():.1f}")
        rep.info(f"single-note level {art} vel96 (median)", round(float(np.median(v)), 2), "LUFS(M max)")
        line = [NoteEvent(50 + (0, 0, 3, 0, 2, 0, 0, 0)[k % 8], 0.2 + k * 0.3125, 0.3125, 96, art) for k in range(16)]
        ll = lufs_momentary_max(inst.render(line, seed=2))
        rep.check(f"reference level {art}: line of eighths vel96", round(ll, 2), abs(ll - LINE_LUFS[art]) <= 2.0,
                  f"{LINE_LUFS[art]}+-2 LUFS(M max)", "short notes are calibrated as a running line (README)")
        ys = inst.render([NoteEvent(50, 0.0, 0.3125, 30, art)], seed=3)
        yl = inst.render([NoteEvent(50, 0.0, 0.3125, 120, art)], seed=3)
        dr = lufs_momentary_max(yl) - lufs_momentary_max(ys)
        rep.check(f"dynamic range {art} vel30->vel120", round(dr, 2), dr >= 10.0, ">= 10 dB")
        cr = spectral_centroid(yl) / spectral_centroid(ys)
        rep.check(f"timbre {art}: centroid ratio vel120/vel30 (D3)", round(cr, 2), cr >= 1.2, ">= 1.2")
        for p in (38, 62):
            a_ = spectral_centroid(inst.render([NoteEvent(p, 0.0, 0.3125, 120, art)], seed=3))
            b_ = spectral_centroid(inst.render([NoteEvent(p, 0.0, 0.3125, 30, art)], seed=3))
            rep.info(f"timbre {art}: centroid ratio vel120/vel30 ({midi_to_name(p)})", round(a_ / b_, 2))
        chord = [NoteEvent(p, 0.0, 0.3, 127, art) for p in (45, 52, 57)]
        chord += [NoteEvent(p, 0.5 + 0.16 * k, 0.15, 127, art) for k, p in enumerate((38, 50, 57, 62, 69, 79) * 2)]
        y = inst.render(chord, seed=4)
        rep.check(f"peak ff {art} (chord + run)", round(peak_db(y), 2), peak_db(y) < -1.0, "< -1 dBFS")
        rep.check(f"true peak ff {art}", round(true_peak_db(y), 2), true_peak_db(y) < -0.5, "< -0.5 dBTP")
        y = inst.render([NoteEvent(57, 0.0, 0.3, 100, art)], seed=7)
        r = release_report(y, 0.3)
        rep.check(f"release {art}: tail reaches silence", round(r["end_level_dbfs"], 1), r["end_level_dbfs"] < -70, "end < -70 dBFS")
    timbre_sus = spectral_centroid(inst.render([NoteEvent(57, 0, 2.0, 120, "sustain")], seed=3)) / \
        spectral_centroid(inst.render([NoteEvent(57, 0, 2.0, 30, "sustain")], seed=3))
    rep.check("timbre sustain: centroid ratio vel120/vel30", round(timbre_sus, 2), timbre_sus >= 1.25, ">= 1.25")

    # ---- 5. staccato timing: every sample's onset on the grid -----------------------------------------
    evs = []
    k = 0
    for base in (38, 50, 45, 57, 62):
        for rep_i in range(2):
            for j, s in enumerate(FIGURE):
                vel = (112, 84, 96, 90, 104, 80, 92, 88)[j] - 25 * (rep_i == 1 and base == 45)
                evs.append(NoteEvent(base + s, 0.3 + 0.6 * k, SIXTEENTH, vel, "staccato"))
                k += 1
    y = inst.render(evs, seed=5)
    pats, starts, d6 = [], [], []
    for e in evs:
        ap = attack_points(y, e.start - 0.07, e.start + 0.5)
        pats.append(ap["pat"] - e.start)
        starts.append(ap["energy_start"] - e.start)
        t, en = env_db(y[int((e.start - 0.07) * SR):int((e.start + 0.4) * SR)], 0.010, 0.0005)
        d6.append(first_crossing(t, en, en.max() - 6.0) - 0.07)
    pats, starts, d6 = np.array(pats) * 1000, np.array(starts) * 1000, np.array(d6) * 1000
    rep.check("staccato attack (PAT) on the grid: mean offset", round(float(pats.mean()), 2), abs(pats.mean()) <= 1.5,
              "|ms|<=1.5", f"{len(pats)} notes, all round robins, 5 registers, vel 55..112")
    rep.check("staccato attack (PAT) spread (std)", round(float(pats.std()), 2), pats.std() <= 2.0, "<= 2 ms")
    rep.check("staccato attack (PAT) worst |offset|", round(float(np.abs(pats).max()), 2), np.abs(pats).max() <= 5.0, "<= 5 ms")
    lim = (PAT_MAX_LEAD * 1000 + 3) * 2 ** (3.5 / 12) + 15    # lead stretched by a 3.5-semitone downward shift
    rep.check("staccato energy start (bow scrape) before the grid", round(float(starts.min()), 2),
              -lim <= starts.min() and starts.max() <= 0.5, f">= -{lim:.0f} ms and <= 0",
              f"mean {starts.mean():.1f}, latest {starts.max():.1f} ms")
    rep.info("staccato -6 dB point (10 ms env) after grid: mean / std (ms)", f"{d6.mean():.1f} / {d6.std():.1f}",
             "where the body of the stroke peaks")

    # ---- 6. the ostinato itself: dense sixteenths, even and on the grid ------------------------------------
    grid, ost = [], []
    for bar in range(4):
        for j in range(16):
            t = 0.5 + bar * 2.5 + j * SIXTEENTH
            s = FIGURE[j % 8]
            vel = 108 if j % 4 == 0 else 88
            ost.append(NoteEvent(50 + s, t, SIXTEENTH, vel, "staccato"))
            grid.append(t)
    captured = []
    orig = inst.render_note

    def capture(e, *a, **k):
        buf, off = orig(e, *a, **k)
        captured.append((e, buf.copy(), off))
        return buf, off
    inst.render_note = capture
    y = inst.render(ost, seed=6)
    inst.render_note = orig
    on, lv, vel = [], [], []
    for e, buf, off in captured:            # each note's own audio, exactly as placed in the dense render
        ap = attack_points(buf, 0.0, min(len(buf) / SR, off + 0.4))
        on.append((ap["pat"] - off) * 1000)
        t, en = env_db(buf, 0.002, 0.00025)
        lv.append(en[t < off + 0.25].max())
        vel.append(e.velocity)
    on, lv, vel = np.array(on), np.array(lv), np.array(vel)
    rep.check("ostinato 16ths: attack (PAT) vs grid, worst |offset|", round(float(np.abs(on).max()), 2),
              np.abs(on).max() <= 5.0, "<= 5 ms", f"mean {on.mean():+.2f} std {on.std():.2f} ms, 64 notes, chokes + RR active")
    d = hf_onsets(y, grid) * 1000
    rep.info("ostinato 16ths: HF-band attack detector on the mix, std vs grid (ms)", round(float(d.std()), 2),
             f"mean {d.mean():+.1f} ms; a perceptual proxy, blurred by the previous note's ring")
    s88 = float(lv[vel == 88].std())
    rep.check("ostinato evenness: peak-level std at equal velocity", round(s88, 2), s88 <= 1.6, "<= 1.6 dB",
              f"accent (108) vs 88: {lv[vel == 108].mean() - lv[vel == 88].mean():+.1f} dB")
    clicks = find_clicks(y)
    rep.info("ostinato: isolated HF spikes (find_clicks)", len(clicks), "attacks are expected to register")

    # ---- 7. no machine gun: repeated notes are never the same sample twice in a row -------------------------
    rr = [NoteEvent(50, 0.3 + 0.5 * k, SIXTEENTH, 100, "staccato") for k in range(16)]
    y = inst.render(rr, seed=8)
    L = int(0.21 * SR)
    segs = [y[int((e.start - 0.01) * SR):int((e.start - 0.01) * SR) + L].mean(axis=1) for e in rr]

    def corr(a, b):
        best = 0.0
        for lag in range(-96, 97, 4):
            aa, bb = (a[lag:], b[:len(b) - lag]) if lag >= 0 else (a[:lag], b[-lag:])
            best = max(best, float(np.dot(aa, bb) / (np.linalg.norm(aa) * np.linalg.norm(bb) + 1e-20)))
        return best
    adj = np.array([corr(segs[i], segs[i + 1]) for i in range(len(segs) - 1)])
    rep.check("repeated D3 staccato: adjacent-note waveform correlation max", round(float(adj.max()), 3), adj.max() < 0.97,
              "< 0.97 (never the same sample twice)", f"mean {adj.mean():.2f}")
    distinct = []
    for s in segs:
        if all(corr(s, t) < 0.97 for t in distinct):
            distinct.append(s)
    rep.check("repeated D3 staccato: distinct recordings in 16 notes", len(distinct), len(distinct) >= 4, ">= 4")

    # ---- 8. long sustains: extension without pulsing or clicks ----------------------------------------------
    for p, v in ((50, 96), (45, 50), (64, 110)):
        y = inst.render([NoteEvent(p, 0.0, 20.0, v, "sustain")], seed=9)
        tt, lk = loudness_curve(y, 0.4, 0.05)
        sel = (tt > 1.5) & (tt < 19.5)
        lk = lk[sel]
        nat = lk[tt[sel] < 6.0]
        slow = np.convolve(lk, np.ones(20) / 20, mode="valid")          # 1 s average: swells, not vibrato
        x = slow - slow.mean()
        ac = np.correlate(x, x, "full")[len(x) - 1:] / (x @ x + 1e-20)
        lag = np.arange(len(ac)) * 0.05
        peak_ac = float(ac[(lag >= 1.0) & (lag <= 6.0)].max())
        name = f"20 s sustain {midi_to_name(p)} vel{v}"
        rep.check(f"{name}: slow level range", round(float(np.ptp(slow)), 2), np.ptp(slow) <= 4.0, "<= 4 dB (1 s avg)",
                  f"momentary std {lk.std():.2f} dB (first 6 s: {nat.std():.2f})")
        rep.check(f"{name}: periodicity of level (autocorr 1-6 s)", round(peak_ac, 2), peak_ac < 0.6, "< 0.6 (no loop pulse)")
        nc = len(find_clicks(y[int(0.5 * SR):int(20 * SR)]))
        rep.check(f"{name}: clicks in the held note", nc, nc == 0, "0")

    # ---- 9. legato: junctions smooth for steps, leaps, layer changes ------------------------------------------
    worst_c, worst_jump = 0.0, 0.0
    for seq in ([50, 52, 53, 57, 50], [62, 69, 70, 69, 67], [41, 53, 48, 60, 36], [74, 77, 79, 72, 65]):
        evs = [NoteEvent(p, 0.3 + 0.8 * k, 0.8, (70, 96, 110, 80, 60)[k], "legato") for k, p in enumerate(seq)]
        y = inst.render(evs, seed=10)
        tt, lk = loudness_curve(y, 0.1, 0.01)
        for e in evs[1:]:
            worst_c = max(worst_c, click_score(y, e.start))
            before = lk[(tt > e.start - 0.25) & (tt < e.start - 0.08)].mean()
            during = lk[(tt > e.start - 0.04) & (tt < e.start + 0.06)]
            worst_jump = max(worst_jump, float(np.max(np.abs(during - before))) if len(during) else 0.0)
    rep.check("legato junctions: worst click score", round(worst_c, 2), worst_c < 12.0, "< 12 dB", "20 junctions")
    rep.info("legato junctions: worst level excursion at the join (dB, includes the velocity change)", round(worst_jump, 2))
    # equal velocity: the join must neither dip nor re-accent (50 ms loudness vs the notes on both sides)
    bumps, dips = [], []
    for seq, durs in (([50, 52, 53, 55, 57, 55, 53, 52, 50], [0.3125] * 9),
                      ([62, 69, 70, 69, 67, 65, 64, 61, 62], [1.25, .625, .3125, .3125, .9375, .3125, .625, .625, 2.5]),
                      ([45, 52, 50, 62, 41], [0.8] * 5)):
        t, evs = 0.3, []
        for p, du in zip(seq, durs):
            evs.append(NoteEvent(p, t, du, 90, "legato"))
            t += du
        y = inst.render(evs, seed=3)
        tt, lk = loudness_curve(y, 0.05, 0.005)
        for b in evs[1:]:
            ref = 0.5 * (np.median(lk[(tt > b.start - 0.25) & (tt < b.start - 0.06)]) +
                         np.median(lk[(tt > b.start + 0.15) & (tt < b.start + min(0.3, b.duration))]))
            w = lk[(tt > b.start - 0.03) & (tt < b.start + 0.15)]
            bumps.append(w.max() - ref)
            dips.append(w.min() - ref)
    rep.check("legato joins at equal velocity: worst bump", round(max(bumps), 2), max(bumps) <= 4.5, "<= 4.5 dB (no re-accent)",
              f"mean {np.mean(bumps):+.1f} dB, 21 joins, 50 ms loudness")
    rep.check("legato joins at equal velocity: worst dip", round(min(dips), 2), min(dips) >= -4.5, ">= -4.5 dB (no hole)",
              f"mean {np.mean(dips):+.1f} dB")
    acc = []
    for p in range(36, 80, 3):
        y = inst.render([NoteEvent(p, 0.0, 3.5, 110, "sustain")], seed=2)
        tt, lk = loudness_curve(y, 0.1, 0.01)
        acc.append(lk[tt < 1.0].max() - np.median(lk[(tt > 1.2) & (tt < 3.3)]))
    rep.check("sustain f: start accent over the held level (worst)", round(max(acc), 2), max(acc) <= 3.5, "<= 3.5 dB",
              f"mean {np.mean(acc):.1f} dB, 15 pitches, vel 110, 100 ms loudness")

    # ---- 10. crescendo on one held note: smooth and wide -----------------------------------------------------
    y = inst.render([NoteEvent(57, 0.0, 5.0, 127, "sustain", expr=[[0.0, 0.12], [4.5, 1.0], [5.0, 1.0]])], seed=12)
    tt, lk = loudness_curve(y, 0.4, 0.05)
    sel = (tt > 0.6) & (tt < 4.6)
    slow = np.convolve(lk[sel], np.ones(8) / 8, mode="valid")
    drop = float(np.max(np.maximum.accumulate(slow) - slow))
    rep.check("crescendo pp->ff: rise", round(float(slow[-1] - slow[0]), 2), slow[-1] - slow[0] >= 15, ">= 15 dB")
    rep.check("crescendo pp->ff: no dips", round(drop, 2), drop <= 1.5, "<= 1.5 dB")
    c0 = spectral_centroid(y[int(0.8 * SR):int(1.6 * SR)])
    c1 = spectral_centroid(y[int(4.0 * SR):int(4.8 * SR)])
    rep.check("crescendo: brightens (centroid end/start)", round(c1 / c0, 2), c1 / c0 >= 1.25, ">= 1.25")

    # ---- 10b. every recording starts from silence: no note begins with an edge sharper than its own sound ----
    worst_edge, worst_key = 0.0, ""
    for art in arts:
        if art == "legato":
            continue
        for z in inst.arts[art].zones:
            y = inst.render([NoteEvent(z.nominal, 0.1, 0.4, 110, art, params={"_zone": z.key, "_novar": True})], seed=0)
            m = y.mean(axis=1).astype(np.float64)
            nz = np.nonzero(np.abs(m) > 1e-7)[0]
            if not len(nz):
                continue
            i0 = int(nz[0])
            dd = np.abs(np.diff(m[i0:i0 + int(0.025 * SR)]))
            edge = dd[: int(0.001 * SR)].max() / (np.percentile(dd[int(0.001 * SR):], 99) + 1e-12)
            if edge > worst_edge:
                worst_edge, worst_key = float(edge), z.key
    rep.check("note starts: steepest step in the first ms / the sound's own (p99, next 24 ms)", round(worst_edge, 2),
              worst_edge <= 1.5, "<= 1.5 (no hard edge)", f"all {sum(len(inst.arts[a].zones) for a in arts if a != 'legato')} zones; worst {worst_key}")

    # ---- 11. determinism with round robins and variation; playability ------------------------------------------
    a, b = inst.render(ost[:32], seed=3), inst.render(ost[:32], seed=3)
    c = inst.render(ost[:32], seed=4)
    rep.check("deterministic ostinato (same seed)", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))
    rep.check("seed changes the round-robin draw", bool(not np.array_equal(a, c)), bool(not np.array_equal(a, c)))
    for art in arts:
        lo, hi = inst.ranges[art]
        bad = 0
        for p in (lo - 1, hi + 1):
            try:
                inst.render([NoteEvent(p, 0.0, 0.5, 90, art)])
            except PlayabilityError:
                bad += 1
        rep.check(f"range enforced {art} ({lo}..{hi})", bad, bad == 2, "both ends rejected")
    try:
        inst.render([NoteEvent(p, 0.0, 1.0, 90, "sustain") for p in (48, 52, 55, 60)])
        rep.check("polyphony > 3 rejected", False, False)
    except PlayabilityError:
        rep.check("polyphony > 3 rejected", True, True)

    # ---- 12. speed: 2 minutes of dense part-writing ----------------------------------------------------------
    t0 = time.time()
    dense = []
    for bar in range(48):
        for j in range(16):
            dense.append(NoteEvent(38 + FIGURE[j % 8], bar * 2.5 + j * SIXTEENTH, SIXTEENTH, 100 if j % 4 == 0 else 84, "staccato"))
    inst.render(dense, seed=1)
    t_ost = time.time() - t0
    t0 = time.time()
    chords = []
    for bar in range(48):
        for p in ((50, 57, 62), (46, 53, 62), (45, 52, 61), (50, 57, 65))[bar % 4]:
            chords.append(NoteEvent(p, bar * 2.5, 2.5, 90, "legato"))
    inst.render(chords, seed=1)
    t_ch = time.time() - t0
    rep.check("speed: 120 s of 16th ostinato (768 notes)", round(t_ost, 2), t_ost < 30, "< 30 s")
    rep.check("speed: 120 s of 3-voice legato chords", round(t_ch, 2), t_ch < 30, "< 30 s")

    rep.info("total test time (s)", round(time.time() - t_start, 1))
    rep.finish(HERE / "test_results.json")


if __name__ == "__main__":
    main()
