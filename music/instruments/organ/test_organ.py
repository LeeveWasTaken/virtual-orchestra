"""Tests for the organ (manuals `organ`, pedal `organ_pedal`). Run from the repo root:

    python music/instruments/organ/test_organ.py          # exit 0 = pass; writes test_results.json

Standard battery (core.testkit) for both ids, then organ-specific checks: registrations, swell box, pipe speech
(chiff kept), steady loops for 30 s notes, release into the room's own decay, noise build-up in 10-note chords,
headroom, legato, the pedal's 32', speed.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
from scipy import signal

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
from core.analysis import (click_score, find_clicks, lufs_integrated, lufs_momentary_max, measure_f0,  # noqa: E402
                           peak_db, release_report, spectral_centroid, true_peak_db)
from core.events import NoteEvent  # noqa: E402
from core.testkit import Report, standard_battery  # noqa: E402
from core.theory import midi_to_hz, midi_to_name  # noqa: E402

import instrument as I  # noqa: E402
import organ_prep as P  # noqa: E402

N = NoteEvent


def env_db(y, win=0.05, hop=0.01):
    return P.env_db(y, win, hop)


def band_db(y, lo, hi, t0, t1):
    m = y[int(t0 * SR): int(t1 * SR)].mean(axis=1)
    f, p = signal.welch(m, SR, nperseg=8192)
    sel = (f >= lo) & (f < hi)
    return float(10 * np.log10(p[sel].sum() * (f[1] - f[0]) + 1e-30))


def inharmonic_db(y, f0, t0, t1):
    """Share of the energy (dB) that lies between the partials k*f0 (+-25 Hz) in [t0, t1] (100 ms+ window):
    the noise of the pipe's speech (chiff) shows up here; a steady pipe tone has almost none."""
    m = y[int(t0 * SR): int(t1 * SR)].mean(axis=1)
    m = (m - m.mean()) * np.hanning(len(m))
    n = 1 << int(np.ceil(np.log2(len(m) * 4)))
    pw = np.abs(np.fft.rfft(m, n)) ** 2
    f = np.fft.rfftfreq(n, 1 / SR)
    k = np.round(f / f0)
    near = (np.abs(f - k * f0) <= 25.0) & (k >= 1)
    sel = (f > 40) & (f < 16000)
    return float(10 * np.log10(pw[sel & ~near].sum() / (pw[sel].sum() + 1e-30) + 1e-30))


def prefixed_battery(rep: Report, inst, prefix: str, **kw):
    k = len(rep.rows)
    standard_battery(rep, inst, **kw)
    for r in rep.rows[k:]:
        r["check"] = prefix + r["check"]


def main():
    rep = Report("organ")
    t_all = time.time()
    org, ped = I.Organ(), I.OrganPedal()

    # ---------------------------------------------------------------- 1. standard battery, both ids
    t = time.time()
    prefixed_battery(rep, org, "", pitched=["sustain", "legato"])
    rep.info("time: battery organ (s)", round(time.time() - t, 1))
    t = time.time()
    # pedal pitch meter: YIN (mean period of the whole waveform). The 16' pipes sound with the 8' and 4' of the same
    # key, tuned up to 10 cents apart, and the 16' partial is a cluster of beating lines (C1: -7 / +7.5 / +21 cents);
    # the spectral meter reads that one pipe, not the note. Spectral values are kept as info rows below.
    prefixed_battery(rep, ped, "pedal: ", pitched=["sustain", "legato"], pitch_method="yin")
    rep.info("time: battery pedal (s)", round(time.time() - t, 1))
    for p in (24, 29, 34, 38, 39, 44, 49, 54):
        y = ped.render([N(p, 0, 2.0, 96)], seed=1)
        m = measure_f0(y, midi_to_hz(p), t0=0.12, t1=2.0)
        rep.info(f"pedal: spectral 16' partial alone {midi_to_name(p)} (cents)", round(m["cents"], 2), "info: one pipe of the note")

    # ---------------------------------------------------------------- 2. full registration (manuals) and blends
    worst = 0.0
    levels = {}
    for p in range(36, 97, 5):
        y = org.render([N(p, 0, 2.0, 96, params={"registration": "full"})], seed=1)
        m = measure_f0(y, midi_to_hz(p), t0=0.12, t1=2.0, method="yin")
        worst = max(worst, abs(m["cents"]))
        rep.check(f"full: pitch (yin) {midi_to_name(p)}", round(m["cents"], 2), abs(m["cents"]) <= 5.0, "|c|<=5")
    rep.info("full: pitch worst |cents| (yin)", round(worst, 2))
    for p in range(36, 97, 3):
        y = org.render([N(p, 0, 2.0, 96, params={"registration": "full"})], seed=2)
        levels[p] = lufs_momentary_max(y)
    v = np.array(list(levels.values()))
    rep.check("full: loudness spread (every 3 semitones)", round(float(v.max() - v.min()), 2), v.max() - v.min() <= 6.0, "<= 6 dB")
    rep.check("full: level vel96 (median)", round(float(np.median(v)), 2), abs(np.median(v) - (-20 + I.FULL_OFFSET_DB)) <= 1.0,
              f"{-20 + I.FULL_OFFSET_DB} +-1 LUFS", "full sits FULL_OFFSET_DB over soft")
    p = 62
    ys = org.render([N(p, 0, 2.0, 96)], seed=2)
    yf = org.render([N(p, 0, 2.0, 96, params={"registration": "full"})], seed=2)
    diffs = []
    for p2 in range(38, 92, 6):
        a = org.render([N(p2, 0, 6.0, 96)], seed=2)
        b = org.render([N(p2, 0, 6.0, 96, params={"registration": "full"})], seed=2)
        c = org.render([N(p2, 0, 6.0, 96, params={"registration": 0.5})], seed=2)
        la, lb_, lc = lufs_integrated(a), lufs_integrated(b), lufs_integrated(c)
        diffs.append(lc - 10 * np.log10(0.5 * (10 ** (la / 10) + 10 ** (lb_ / 10))))
    diffs = np.array(diffs)
    rep.check("blend 0.5: level vs the equal-power mean (6 s notes, 9 pitches), mean", round(float(diffs.mean()), 2),
              abs(diffs.mean()) <= 1.0, "+-1 dB", f"worst {diffs[np.argmax(np.abs(diffs))]:+.2f} dB")
    rep.check("blend 0.5: worst pitch", round(float(np.max(np.abs(diffs))), 2), np.max(np.abs(diffs)) <= 2.0, "<= 2 dB")
    cs, cf = spectral_centroid(ys[: 2 * SR]), spectral_centroid(yf[: 2 * SR])
    rep.check("full vs soft: brightness (centroid ratio, D4)", round(cf / cs, 2), cf / cs >= 1.5, ">= 1.5", f"{cs:.0f} -> {cf:.0f} Hz")
    for reg in ("soft", "full"):
        for p in (45, 62, 81):
            a = org.render([N(p, 0, 2.0, 30, params={"registration": reg})], seed=3)
            b = org.render([N(p, 0, 2.0, 120, params={"registration": reg})], seed=3)
            dr = lufs_momentary_max(b) - lufs_momentary_max(a)
            cr = spectral_centroid(b[: 2 * SR]) / spectral_centroid(a[: 2 * SR])
            rep.check(f"swell {reg} {midi_to_name(p)}: level vel30->120", round(dr, 2), dr >= 10.0, ">= 10 dB")
            rep.check(f"swell {reg} {midi_to_name(p)}: centroid ratio vel120/vel30", round(cr, 2),
                      cr >= (1.3 if reg == "full" else 0.98), ">= 1.3" if reg == "full" else "info (near-sine flute)")
    # expr crescendo on a held note (swell opening): monotone, no dip
    y = org.render([N(62, 0, 6.0, 127, expr=[[0, 0.15], [5.0, 1.0], [6.0, 1.0]], params={"registration": "full"})], seed=3)
    tt, e = env_db(y, 0.4, 0.1)
    seg = e[(tt > 0.5) & (tt < 5.0)]
    dip = float(np.max(np.maximum.accumulate(seg) - seg))
    rep.check("swell crescendo (expr 0.15 -> 1, full D4): rise", round(float(seg[-1] - seg[0]), 1), seg[-1] - seg[0] >= 12, ">= 12 dB")
    rep.check("swell crescendo: no dip", round(dip, 2), dip <= 3.0, "<= 3 dB", "the plenum's own slow beating rides on it")

    # ---------------------------------------------------------------- 3. pipe speech (chiff) is kept
    for reg, p in (("soft", 62), ("soft", 74), ("soft", 50), ("full", 62), ("full", 74)):
        y = org.render([N(p, 0, 2.0, 96, params={"registration": reg})], seed=4)
        tt, e = env_db(y, 0.005, 0.001)
        t_on = float(tt[np.argmax(e > e.max() - 40)])
        base = midi_to_hz(p) / (2 if reg == "full" else 1)
        sp = inharmonic_db(y, base, t_on, t_on + 0.10)
        hd = inharmonic_db(y, base, 1.2, 1.3)
        rep.check(f"chiff {reg} {midi_to_name(p)}: noise share in the first 100 ms vs held", round(sp - hd, 1), sp - hd >= 6.0,
                  ">= 6 dB", f"speech {sp:.1f} / held {hd:.1f} dB")
        tt, e = env_db(y, 0.01, 0.002)
        ref = np.median(e[(tt > 0.8) & (tt < 1.8)])
        rep.info(f"speech {reg} {midi_to_name(p)}: time to -6 dB of held level (s)", round(float(tt[np.argmax(e > ref - 6)]), 3))

    # ---------------------------------------------------------------- 4. 30 s notes: steady loops
    seam_excess, seam_abs, cyc_worst, per_min, n_z = -99.0, 0.0, 0.0, 1e9, 0
    rng = np.random.default_rng(0)
    for inst in (org, ped):
        for s_, zs in inst.zones.items():
            for z in zs:
                n_z += 1
                ext = inst._extended(z, int(31 * SR))
                X = inst._x(z).astype(np.float64)
                lp = z["loop"]
                ls, le, lx = int(lp["ls"] * SR), int(lp["le"] * SR), int(lp["xfade"] * SR)
                period = le - ls
                per_min = min(per_min, period / SR)
                w = int(0.25 * SR)
                nat = []
                for q in rng.uniform(1.5, lp["le"] - 0.8, 30):     # the same level step anywhere in the recording
                    i = int(q * SR)
                    nat.append(abs(10 * np.log10(np.mean(X[i + lx: i + lx + w] ** 2) / np.mean(X[i - w: i] ** 2))))
                nat90 = float(np.percentile(nat, 90))
                for k in range(3):
                    sm = le - lx + k * period
                    a = ext[sm - w: sm].astype(np.float64)
                    b = ext[sm + lx: sm + lx + w].astype(np.float64)
                    d = abs(10 * np.log10(np.mean(b ** 2) / np.mean(a ** 2)))
                    seam_abs = max(seam_abs, d)
                    seam_excess = max(seam_excess, d - nat90)
                c0 = ext[ls: le].astype(np.float64)
                c2 = ext[ls + 2 * period: le + 2 * period].astype(np.float64)
                cyc_worst = max(cyc_worst, abs(10 * np.log10(np.mean(c2 ** 2) / np.mean(c0 ** 2))))
    rep.check(f"loops: seam level step minus the recording's own p90 step (all {n_z} zones)", round(seam_excess, 2),
              seam_excess <= 1.0, "<= 1 dB", f"largest seam step {seam_abs:.2f} dB")
    rep.check("loops: level of the 3rd cycle vs the 1st (no drift)", round(cyc_worst, 3), cyc_worst <= 0.01, "<= 0.01 dB")
    rep.check("loops: shortest loop period (s)", round(per_min, 2), per_min >= 4.0, ">= 4 s (no audible pulsing)")
    for reg, chord in (("soft", [50, 53, 57, 62]), ("full", [50, 57, 62, 65, 69, 74])):
        y = org.render([N(p, 0, 30.0, 90, params={"registration": reg}) for p in chord], seed=5)
        clicks = [c for c in find_clicks(y) if 1.0 < c[0] < 29.9]
        rep.check(f"30 s {reg} chord: clicks in the held part", len(clicks), len(clicks) == 0, "0", str(clicks[:3]))
        tt, e = env_db(y, 0.5, 0.25)
        seg = e[(tt > 2.0) & (tt < 29.5)]
        rep.check(f"30 s {reg} chord: slow level range (0.5 s RMS, 2-29.5 s)", round(float(seg.max() - seg.min()), 2),
                  seg.max() - seg.min() <= 3.5, "<= 3.5 dB")
        r = release_report(y, 30.0)
        rep.check(f"30 s {reg} chord: release no re-swell", round(r["max_rise_db"], 2), r["max_rise_db"] < 4.0, "< 4 dB")
    for p, reg in ((38, "soft"), (26, "soft"), (45, "soft"), (38, "full"), (42, "full")):
        y = ped.render([N(p, 0, 30.0, 90, params={"registration": reg})], seed=5)
        tt, e = env_db(y, 0.5, 0.25)
        seg = e[(tt > 2.0) & (tt < 29.5)]
        rep.check(f"pedal: 30 s {midi_to_name(p)} {reg} slow level range", round(float(seg.max() - seg.min()), 2),
                  seg.max() - seg.min() <= 3.5, "<= 3.5 dB")
        clicks = [c for c in find_clicks(y) if 1.0 < c[0] < 29.9]
        rep.check(f"pedal: 30 s {midi_to_name(p)} {reg} clicks", len(clicks), len(clicks) == 0, "0")

    # ---------------------------------------------------------------- 5. release: quick, the room's own decay
    drops, t60s = [], []
    for inst, reg, ps in ((org, "soft", (45, 57, 69, 81)), (org, "full", (45, 57, 69, 81)), (ped, "soft", (26, 38, 45))):
        for p in ps:
            y = inst.render([N(p, 0, 3.0, 96, params={"registration": reg})], seed=7)
            r = release_report(y, 3.0)
            tt, e = env_db(y, 0.05, 0.01)
            ref = np.median(e[(tt > 2.0) & (tt < 2.9)])
            drops.append(ref - e[np.argmin(np.abs(tt - 4.0))])
            t60s.append(r["t60_s"] or 9.9)
    rep.check("release: drop 1 s after note-off (min over 11 notes)", round(float(min(drops)), 1), min(drops) >= 25.0,
              ">= 25 dB (pipes stop; the church decays)")
    rep.check("release: t60 after note-off (max)", round(float(max(t60s)), 2), max(t60s) <= 2.5, "<= 2.5 s (recorded room, no synthetic fade)",
              f"min {min(t60s):.2f}")
    y = org.render([N(62, 0, 0.12, 96)], seed=7)
    r = release_report(y, 0.12)
    rep.check("release: short note (0.12 s) no re-swell", round(r["max_rise_db"], 2), r["max_rise_db"] < 4.0, "< 4 dB")

    # ---------------------------------------------------------------- 6. legato (organ legato = key overlap, no gap)
    for reg in ("soft", "full"):
        seq = [N(62, 0.2, 0.6, 90, "legato", params={"registration": reg}), N(69, 0.8, 0.6, 90, "legato", params={"registration": reg}),
               N(70, 1.4, 0.3, 90, "legato", params={"registration": reg}), N(69, 1.7, 0.8, 90, "legato", params={"registration": reg})]
        y = org.render(seq, seed=8)
        tt, e = env_db(y, 0.03, 0.005)
        worst_gap = 0.0
        worst_click = -99.0
        for tj in (0.8, 1.4, 1.7):
            around = e[(tt > tj - 0.12) & (tt < tj + 0.12)]
            held = np.median(e[(tt > tj - 0.3) & (tt < tj - 0.1)])
            worst_gap = max(worst_gap, float(held - around.min()))
            worst_click = max(worst_click, click_score(y, tj))
        rep.check(f"legato {reg}: dip at the joins", round(worst_gap, 2), worst_gap <= 6.0, "<= 6 dB (no gap)")
        rep.check(f"legato {reg}: click score at the joins", round(worst_click, 2), worst_click < 12.0, "< 12 dB")

    # ---------------------------------------------------------------- 7. noise: no build-up in 10-note soft chords
    chord = [38, 45, 50, 53, 57, 62, 65, 69, 74, 77]
    y1 = org.render([N(50, 0, 5.0, 96)], seed=9)
    y10 = org.render([N(p, 0, 5.0, 96) for p in chord], seed=9)
    lo10, hi10 = band_db(y10, 20, 55, 1.5, 4.5), band_db(y10, 9000, 20000, 1.5, 4.5)
    rep.check("noise: 10-note soft chord, band under the lowest fundamental (20-55 Hz)", round(lo10, 1), lo10 <= -58.0,
              "<= -58 dBFS", f"chord {lufs_momentary_max(y10):.1f} LUFS; without the comb -37.3 (README)")
    rep.check("noise: 10-note soft chord, 9-20 kHz", round(hi10, 1), hi10 <= -90.0, "<= -90 dBFS", "without the comb -81.0 (README)")
    rep.info("noise: single soft note D3, 20-60 Hz / 9-20 kHz (dBFS)", f"{band_db(y1, 20, 60, 1.5, 4.5):.1f} / {band_db(y1, 9000, 20000, 1.5, 4.5):.1f}")
    rep.info("noise: wind/blower noise added", "none", "the recordings carry their own; nothing is added per note or per instrument")

    # ---------------------------------------------------------------- 8. headroom
    for reg in ("soft", "full"):
        y = org.render([N(p, 0, 4.0, 127, params={"registration": reg}) for p in chord], seed=10)
        rep.check(f"headroom: 10-note {reg} chord vel127 peak", round(peak_db(y), 2), peak_db(y) < -1.0, "< -1 dBFS")
        rep.check(f"headroom: 10-note {reg} chord true peak", round(true_peak_db(y), 2), true_peak_db(y) < -0.5, "< -0.5 dBTP")
        rep.info(f"headroom: leveller gain reduction, 10-note {reg} vel127 (dB)", round(org.last_gain_reduction_db, 2))
    y = org.render([N(p, 0, 4.0, 90) for p in (50, 53, 57, 62, 65)], seed=10)
    rep.check("headroom: 5-note soft chord vel90 untouched by the leveller", round(org.last_gain_reduction_db, 2),
              org.last_gain_reduction_db == 0.0, "0 dB", f"peak {peak_db(y):.1f} dBFS")
    y = org.render([N(p, 0, 4.0, 110, params={"registration": "full"}) for p in (50, 57, 62, 65)], seed=10)
    rep.info("headroom: 4-note full chord vel110 leveller (dB)", round(org.last_gain_reduction_db, 2), f"peak {peak_db(y):.1f} dBFS")

    # ---------------------------------------------------------------- 9. pedal: registrations and the 32'
    for p in (26, 38):
        a = ped.render([N(p, 0, 2.0, 96)], seed=11)
        b = ped.render([N(p, 0, 2.0, 96, params={"registration": "full"})], seed=11)
        ca, cb = spectral_centroid(a[: 2 * SR]), spectral_centroid(b[: 2 * SR])
        rep.check(f"pedal {midi_to_name(p)}: full vs soft brightness (centroid ratio)", round(cb / ca, 2), cb / ca >= 2.0, ">= 2",
                  f"{ca:.0f} -> {cb:.0f} Hz")
        rep.info(f"pedal {midi_to_name(p)} soft: energy below 2.5 x f(16') (share, dB)",
                 round(band_db(a, 20, 2.5 * midi_to_hz(p), 0.5, 2.0) - band_db(a, 20, 20000, 0.5, 2.0), 2))
    pk_worst, lv = -99.0, []
    for p in range(24, 56, 3):
        y = ped.render([N(p, 0, 2.0, 96, params={"registration": "full"})], seed=2)
        lv.append(lufs_momentary_max(y))
        y = ped.render([N(p, 0, 1.5, 127, params={"registration": "full"})], seed=2)
        pk_worst = max(pk_worst, peak_db(y))
    lv = np.array(lv)
    rep.check("pedal full: loudness spread", round(float(np.ptp(lv)), 2), np.ptp(lv) <= 6.0, "<= 6 dB")
    rep.check("pedal full: level vel96 (median)", round(float(np.median(lv)), 2),
              abs(np.median(lv) - (-20 + I.PEDAL_FULL_OFFSET_DB)) <= 1.0, f"{-20 + I.PEDAL_FULL_OFFSET_DB} +-1 LUFS")
    rep.check("pedal full: single note vel127 peak (worst over the range)", round(pk_worst, 2), pk_worst <= -3.0, "<= -3 dBFS")
    pk_worst = -99.0
    for p in range(36, 97, 6):
        y = org.render([N(p, 0, 1.5, 127, params={"registration": "full"})], seed=2)
        pk_worst = max(pk_worst, peak_db(y))
    rep.check("full: single note vel127 peak (worst over the range)", round(pk_worst, 2), pk_worst <= -3.0, "<= -3 dBFS")
    import organ_sub32
    for p in (26, 31, 38):
        a = ped.render([N(p, 0, 4.0, 96)], seed=12)
        b = ped.render([N(p, 0, 4.0, 96, params={"sub32": 1.0})], seed=12)
        f32 = midi_to_hz(p) / 2
        rep.info(f"32' {midi_to_name(p)} (f32 {f32:.1f} Hz): band 16-60 Hz without -> with (dBFS)",
                 f"{band_db(a, 16, 60, 1, 3.5):.1f} -> {band_db(b, 16, 60, 1, 3.5):.1f}")
        sub = organ_sub32.sub32(ped, N(p, 0, 4.0, 96), 4.0, int(7.6 * SR), None, 1.0)
        rep.check(f"32' {midi_to_name(p)}: mono", float(np.max(np.abs(sub[:, 0] - sub[:, 1]))), np.array_equal(sub[:, 0], sub[:, 1]), "L == R")
        tot = band_db(sub, 1, 24000, 1, 3.5)
        hi = band_db(sub, 120, 24000, 1, 3.5) - tot
        rep.check(f"32' {midi_to_name(p)}: energy above 120 Hz (dB of the 32')", round(hi, 1), hi <= -20.0, "<= -20 dB")
        lo = band_db(sub, 1, 20, 1, 3.5) - tot
        rep.check(f"32' {midi_to_name(p)}: energy below 20 Hz (dB of the 32')", round(lo, 1), lo <= -10.0, "<= -10 dB (no infrasonic boom)")
        rep.check(f"32' {midi_to_name(p)}: ends in silence", round(peak_db(sub[-int(0.02 * SR):]), 1), peak_db(sub[-int(0.02 * SR):]) < -100, "< -100 dBFS")
        y = ped.render([N(p, 0, 2.0, 127, params={"sub32": 1.0, "registration": "full"})], seed=12)
        rep.check(f"32' {midi_to_name(p)}: peak vel127 full + 32'", round(peak_db(y), 2), peak_db(y) <= -3.0, "<= -3 dBFS")

    # ---------------------------------------------------------------- 10. interface details, speed
    a = org.render([N(62, 0, 1.0, 96, params={"registration": "full"})], seed=1)
    b = org.render([N(62, 0, 1.0, 96, params={"registration": 1.0})], seed=1)
    rep.check('registration "full" == 1.0', bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))
    rep.check("tail fits (render ends in digital silence)", round(peak_db(a[-int(0.05 * SR):]), 1), peak_db(a[-int(0.05 * SR):]) < -100,
              "< -100 dBFS", f"tail {org.tail} s")
    # the longest release any note can have: recorded release length / the slowest playback step of its zone
    worst, where = 0.0, ""
    for inst, paths in ((org, (("soft", ""), ("full", ""))), (ped, (("pedal", "soft"), ("pedal", "")))):
        lo, hi = inst.ranges["sustain"]
        for s_, path in paths:
            for p in range(int(lo), int(hi) + 1):
                z = inst.zone_for(s_, p, None, path)
                root = z["root_soft"] if path == "soft" else z["root"]
                step = 2.0 ** ((p - root) / 12.0)
                rl = (z["tail_end"] - (z["rel"] - I.REL_SEARCH[0])) / step + I.REL_XFADE
                if rl > worst:
                    worst, where = rl, f"{inst.id} {s_}{'/' + path if path else ''} {midi_to_name(p)}"
    rep.check("tail: longest possible release (s)", round(worst, 2), worst < min(org.tail, ped.tail) - 0.2,
              f"< tail - 0.2 ({org.tail} s)", where)
    y = org.render([N(62, 0, 4.0, 110, expr=[[0.0, 1.0], [3.5, 0.0], [4.0, 0.0]])], seed=1)
    tt, e = env_db(y, 0.05, 0.01)
    lv_end = float(e[np.argmin(np.abs(tt - 3.6))])
    rep.check("diminuendo al niente (expr 1 -> 0): level at the end of the fade", round(lv_end, 1), lv_end < -70, "< -70 dBFS")
    rep.check("diminuendo: clicks", len(find_clicks(y)), len(find_clicks(y)) == 0, "0")
    t = time.time()
    evs = []
    for k in range(12):
        evs += [N(p, k * 2.5, 2.5, 80, params={"registration": "soft" if k < 8 else "full"}) for p in (50, 53, 57, 62, 65, 69)]
    org.render(evs, seed=13)
    evp = [N(26 if k % 2 == 0 else 38, k * 2.5, 2.5, 90) for k in range(12)]
    ped.render(evp, seed=13)
    el = time.time() - t
    rep.check("speed: 30 s of 6-note chords + pedal (s)", round(el, 1), el < 20.0, "< 20 s")
    rep.info("time: whole test (s)", round(time.time() - t_all, 1))
    rep.finish(HERE / "test_results.json")


if __name__ == "__main__":
    main()
