"""Tests for the mallets folder: core.testkit.standard_battery on every id + instrument-specific checks.

    python music/instruments/mallets/test_mallets.py               # all six ids
    python music/instruments/mallets/test_mallets.py marimba       # one

Battery: xylophone and marimba like timpani (pitched=["hit"], sustained=["hit", "roll"], reference "hit");
vibraphone pitched and sustained = hit, sustain, bowed (reference "sustain": the pedalled note).
Own checks: pitch at EVERY semitone for every mallet and both round-robin bars, the -20 LUFS reference and the
range consistency for every mallet at every semitone, dynamics and timbre per mallet, mallet hardness order,
round robin, roll evenness / stroke rate / roll-vs-hit level / crescendo rolls / ring-out pitch, clicks in
phrases, limiter idle, polyphony and params rejected, speed; vibraphone damper, natural ring, motor depth and
shared phase, bowed steadiness, loop seams and swell.
steel_pan: pitch at every semitone for every round-robin position at four velocities, the velocity table (no step
down), headroom of every pad and take, takes alternate, rolls (as above) and the double-stop roll, the stereo
image. hand_chimes: pitch and level at every semitone, the velocity table, the natural ring of each register
against the recorded one, the damper, a repeated chime, both channels in phase and centred. wine_glasses: pitch
at every semitone for both fingers, the velocity table, the wavering (depth at waver 0 / default / 1, its rate
against the recording's), a tone that holds (40 s, loop seams), the attack, the ring after the finger leaves and
the damped stop, a glass rubbed again, the mono sum, a swell.
Writes test_results.json (all reports, when all six ran) and exits 1 on any failure.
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
from scipy import ndimage, signal

from core import SR
from core.analysis import (click_score, find_clicks, loudness_curve, lufs_momentary_max, measure_f0, peak_db, release_report,
                           spectral_centroid, true_peak_db)
from core.events import NoteEvent
from core.instrument import PlayabilityError
from core.testkit import Report, standard_battery
from core.theory import midi_to_hz, midi_to_name

import instrument as mallets

N = NoteEvent
IDS = ["xylophone", "marimba", "vibraphone", "steel_pan", "hand_chimes", "wine_glasses"]
VELS = (16, 32, 48, 64, 80, 96, 112, 127)


# ------------------------------------------------------------------------------------------ measures
def centroid_early(y, t1=0.25):
    return spectral_centroid(y[: int(t1 * SR)])


def upper_share_db(y, f0, t1=0.25):
    """Energy above 1.6 x f0 (the upper partials and the mallet contact) re the whole, first 0.25 s, dB."""
    m = np.asarray(y[: int(t1 * SR)], dtype=np.float64).mean(axis=1)
    f, P = signal.welch(m, SR, nperseg=4096)
    return float(10 * np.log10(P[f >= 1.6 * f0].sum() / (P.sum() + 1e-30) + 1e-30))


def stroke_onsets(y, f0, t0, t1, nominal, over=2.0):
    """Stroke onsets between t0 and t1 (s): spectral flux (mean positive log-magnitude change per STFT frame,
    1024 / hop 128, bins above 1.3 x f0) above its 0.5 s running median + 2 dB, peaks at least 0.45 x the
    nominal stroke interval apart. (A plain HF-envelope rise detector miscounted soft marimba strokes in the low
    register by up to x2: overlapping rings beat; the flux counts F2 rolls at 6, 8 and 20 strokes/s exactly.)
    `over`: the margin above the running median, 2 dB for the bars. The steel pan's takes differ in how sharp
    their attack is (two of B4's four layer-3 takes have a flux of 3.1 against 5.2 for the other two), so its
    strokes are counted with 0.8 dB: every stroke is found (13.0 / 14.5 / 16.2 per second for 13.0 / 14.4 / 16.0)."""
    m = np.asarray(y, dtype=np.float64).mean(axis=1)[int(t0 * SR):int(t1 * SR)]
    hop = 128
    f, _, Z = signal.stft(m, SR, nperseg=1024, noverlap=1024 - hop)
    L = 20 * np.log10(np.abs(Z) + 1e-9)
    d = np.maximum(0.0, np.diff(L[f >= 1.3 * f0], axis=1)).mean(axis=0)
    thr = ndimage.median_filter(d, size=int(0.5 * SR / hop)) + over
    pk, _ = signal.find_peaks(d, height=thr, distance=max(1, int(0.45 / nominal * SR / hop)))
    return t0 + (pk + 1) * hop / SR


def band_mod(y, f0, t0, t1, rate):
    """Modulation of the fundamental band (f0 +-10 %) at `rate` Hz between t0 and t1: (peak-to-peak dB of the
    detrended log envelope, its correlation with a cosine of the shaft phase rate * t)."""
    m = np.asarray(y, dtype=np.float64).mean(axis=1)
    b = signal.sosfiltfilt(signal.butter(3, [f0 / 1.1, f0 * 1.1], "band", fs=SR, output="sos"), m)
    env = np.abs(signal.hilbert(b))[int(t0 * SR):int(t1 * SR)][::48]
    t = (np.arange(len(env)) * 48 + int(t0 * SR)) / SR
    ld = 20 * np.log10(env + 1e-12)
    ld = ld - np.polyval(np.polyfit(t, ld, 2), t)
    ld = signal.sosfiltfilt(signal.butter(2, 3 * rate, fs=SR / 48, output="sos"), ld)
    c = np.cos(2 * np.pi * rate * t)
    return float(np.percentile(ld, 98) - np.percentile(ld, 2)), float(np.corrcoef(ld, c)[0, 1])


def clicks_away_from_onsets(y, onsets, guard=0.012):
    return [(t, ex) for (t, ex) in find_clicks(y) if min(abs(t - o) for o in onsets) > guard]


# ------------------------------------------------------------------------------------------ shared checks
def check_pitch_and_level(rep, inst, art="hit"):
    lo, hi = (int(v) for v in inst.ranges["hit"])
    for m in inst.MALLETS:
        worst, where = 0.0, ""
        lv = {}
        for p in range(lo, hi + 1):
            for rank in (0, 1):
                y = inst.render([N(p, 0.0, 2.0, 96, art, params={"mallet": m, "rank": rank})], seed=9)
                c = measure_f0(y, midi_to_hz(p), t0=0.03, t1=min(0.6, len(y) / SR))["cents"]
                if abs(c) > abs(worst):
                    worst, where = c, f"{midi_to_name(p)} bar rank {rank}"
                if rank == 0:
                    lv[p] = lufs_momentary_max(y)
        rep.check(f"pitch {m} every semitone, both RR bars (worst)", round(worst, 2), abs(worst) <= 5.0, "|c|<=5", where)
        v = np.array(list(lv.values()))
        target = -20.0 + inst.mallet_trim.get(m, 0.0)
        rep.check(f"loudness {m} every semitone vel96: spread", round(float(v.max() - v.min()), 2), v.max() - v.min() <= 6.0,
                  "<= 6 dB", f"min {midi_to_name(min(lv, key=lv.get))} max {midi_to_name(max(lv, key=lv.get))}")
        med = float(np.median(v))
        rep.check(f"reference level {m} vel96 (median)", round(med, 2), abs(med - target) <= 1.0, f"{target:.1f}+-1 LUFS",
                  f"mallet trim {inst.mallet_trim.get(m, 0.0):+.1f} dB")
        mid = (lo + hi) // 2
        ys = inst.render([N(mid, 0.0, 2.0, 30, art, params={"mallet": m})], seed=3)
        yl = inst.render([N(mid, 0.0, 2.0, 120, art, params={"mallet": m})], seed=3)
        dr = lufs_momentary_max(yl) - lufs_momentary_max(ys)
        rep.check(f"dynamics {m} vel30->120", round(dr, 2), dr >= 10.0, ">= 10 dB")
        us, ul = upper_share_db(ys, midi_to_hz(mid)), upper_share_db(yl, midi_to_hz(mid))
        rep.check(f"timbre {m}: upper-partial share vel30 -> vel120 ({midi_to_name(mid)})", round(ul - us, 2), ul - us >= 3.0,
                  ">= +3 dB", f"{us:.1f} -> {ul:.1f} dB; centroid {centroid_early(ys):.0f} -> {centroid_early(yl):.0f} Hz")
    # soft strokes are in tune too (the pp layer)
    worst = max(abs(measure_f0(inst.render([N(p, 0, 2.0, 30, art)], seed=2), midi_to_hz(p), 0.03, 0.6)["cents"])
                for p in range(lo, hi + 1, 2))
    rep.check("pitch vel30 every 2nd semitone (worst)", round(worst, 2), worst <= 5.0, "|c|<=5")


def check_round_robin(rep, inst, art="hit"):
    """Two strokes on one pitch in one render; the second is isolated by subtracting the render of the first
    alone (same seed: the first stroke is sample-identical in both)."""
    lo, hi = inst.ranges["hit"]
    p = int((lo + hi) // 2)
    both = inst.render([N(p, 0.0, 0.5, 96, art), N(p, 0.5, 0.5, 96, art)], seed=1)
    one = inst.render([N(p, 0.0, 0.5, 96, art)], seed=1)
    n = min(len(both), len(one))
    s2 = (both[:n] - one[:n])[int(0.5 * SR):]
    a = one[: int(0.45 * SR)].mean(axis=1)
    b = s2[: int(0.45 * SR)].mean(axis=1)
    rho = float(np.dot(a, b) / np.sqrt(np.dot(a, a) * np.dot(b, b)))
    rep.check("round robin: repeated note uses another bar (waveform corr)", round(rho, 3), rho < 0.98, "< 0.98")
    la, lb = lufs_momentary_max(one), lufs_momentary_max(s2)
    rep.check("round robin: level of the two strokes", round(abs(la - lb), 2), abs(la - lb) <= 1.5, "|dL| <= 1.5 dB")


def check_common(rep, inst, art="hit", idle_vel=100, chord=(-5, 0, 4, 7)):
    lo, hi = (int(v) for v in inst.ranges["hit"])
    mid = (lo + hi) // 2
    nc = len(chord)
    # phrase with repeated notes and a 4-note chord: no clicks away from the onsets
    seq = [N(mid + 2, 0.2 + 0.125 * k, 0.12, 90, art) for k in range(6)]
    seq += [N(p, 1.2 + 0.3125 * k, 0.3, 80, art) for k, p in enumerate([mid, mid + 7, mid + 8, mid + 7, mid + 5, mid + 3, mid + 2, mid - 1, mid])
            if lo <= p <= hi]
    seq += [N(p, 4.5, 1.0, 95, art) for p in (mid + c for c in chord) if lo <= p <= hi]
    y = inst.render(seq, seed=8)
    bad = clicks_away_from_onsets(y, [e.start for e in seq])
    rep.check("clicks away from onsets (repeats, phrase, chord)", len(bad), len(bad) == 0, "0", str(bad[:3]))
    # limiter idle on single notes and ordinary chords
    inst.render([N(mid, 0, 1.5, 127, art)], seed=4)
    rep.check("limiter idle: single note vel127", round(inst.last_gr_db, 2), inst.last_gr_db == 0.0, "0 dB")
    inst.render([N(p, 0, 2.0, idle_vel, art) for p in (mid + c for c in chord) if lo <= p <= hi], seed=4)
    rep.check(f"limiter idle: {nc}-note chord vel{idle_vel}", round(inst.last_gr_db, 2), inst.last_gr_db == 0.0, "0 dB")
    inst.render([N(p, 0, 2.0, 110, art) for p in (mid + c for c in chord) if lo <= p <= hi], seed=4)
    rep.info(f"limiter gain reduction: {nc}-note chord vel110 (dB)", round(inst.last_gr_db, 2), "mallet attacks: 10-16 dB crest")
    # playability: polyphony, unknown mallet
    try:
        inst.render([N(lo + 2 * k, 0, 1.0, 80, art) for k in range(inst.max_polyphony + 1)])
        rep.check(f"{inst.max_polyphony + 1} simultaneous notes rejected", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check(f"{inst.max_polyphony + 1} simultaneous notes rejected", True, True, "PlayabilityError")
    try:
        inst.render([N(mid, 0, 1.0, 80, art, params={"mallet": "brushes"})])
        rep.check("unknown params.mallet rejected", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check("unknown params.mallet rejected", True, True, "PlayabilityError")
    # speed: 60 s of four-voice eighths at 96 bpm
    rng = np.random.default_rng(0)
    ev, t = [], 0.0
    while t < 60.0:
        for v in range(4):
            ev.append(N(int(rng.integers(lo, hi + 1)), t + 0.001 * v, 0.28, 70 + 20 * rng.random(), art))
        t += 0.3125
    t0 = time.time()
    y = inst.render(ev, seed=1, strict=False)
    dt = time.time() - t0
    rep.check(f"render speed: 60 s of 4-voice eighths ({len(ev)} notes)", round(dt, 2), dt < 30.0, "< 30 s")
    rep.check("dense 60 s passage: peak / true peak", f"{peak_db(y):.2f}/{true_peak_db(y):.2f}",
              peak_db(y) < -1.0 and true_peak_db(y) < -0.5, "< -1 dBFS / -0.5 dBTP")


def check_rolls(rep, inst, chord=(-5, 0, 4, 7), over=2.0):
    lo, hi = (int(v) for v in inst.ranges["roll"])
    probes = [lo, (lo + hi) // 2, hi]
    for p in probes:
        y = inst.render([N(p, 0.0, 8.0, 80, "roll")], seed=21)
        _, st = loudness_curve(y[int(1.0 * SR):int(7.5 * SR)], 1.0, 0.25)
        rep.check(f"roll {midi_to_name(p)} 8 s: steady (1 s loudness std)", round(float(np.std(st)), 2), np.std(st) <= 1.0, "<= 1 dB")
        nom = inst.roll_rate(p)
        on = stroke_onsets(y, midi_to_hz(p), 1.0, 7.0, nom, over)
        rate = len(on) / 6.0
        rep.check(f"roll {midi_to_name(p)}: stroke rate (onsets/s)", round(rate, 1), abs(rate / nom - 1) <= 0.2,
                  f"{nom:.1f} +-20 %")
        iv = np.diff(on)
        cv = float(np.std(iv) / np.mean(iv)) if len(iv) > 3 else 0.0
        rep.check(f"roll {midi_to_name(p)}: stroke timing irregularity (CV)", round(cv, 3), 0.02 <= cv <= 0.25,
                  "0.02..0.25 (not machine-exact, not ragged)")
        # ring-out pitch after the roll stops
        y = inst.render([N(p, 0.0, 2.0, 80, "roll")], seed=5)
        ring = min(0.6, 0.15 + 2.5 * 120.0 / midi_to_hz(p))
        c = measure_f0(y, midi_to_hz(p), 2.0 + 0.02, 2.0 + max(0.15, ring))["cents"]
        rep.check(f"roll {midi_to_name(p)}: ring-out pitch", round(c, 2), abs(c) <= 5.0, "|c|<=5")
    # a velocity-96 roll is about as loud as a velocity-96 hit, across the range
    worst = 0.0
    for p in range(lo, hi + 1, 3):
        lr = lufs_momentary_max(inst.render([N(p, 0.0, 2.0, 96, "roll")], seed=2))
        lh = lufs_momentary_max(inst.render([N(p, 0.0, 2.0, 96, "hit")], seed=2))
        worst = max(worst, abs(lr - lh))
    rep.check("roll vs hit loudness at vel96, every 3rd semitone (worst |dL|)", round(worst, 2), worst <= 2.0, "<= 2 dB")
    # crescendo roll pp -> ff via expr: rises smoothly and brightens
    p = (lo + hi) // 2
    y = inst.render([N(p, 0.0, 6.0, 120, "roll", expr=[[0.0, 0.15], [6.0, 1.0]])], seed=3)
    t, lk = loudness_curve(y, 0.5, 0.25)
    sel = (t > 0.4) & (t < 5.8)
    k = lk[sel]
    rise_db = float(k[-3:].mean() - k[:3].mean())
    drops = float(np.max(np.maximum.accumulate(k) - k))
    rep.check("crescendo roll (expr 0.15 -> 1): rise", round(rise_db, 1), rise_db >= 12.0, ">= 12 dB")
    rep.check("crescendo roll: largest dip below the running max", round(drops, 2), drops <= 2.0, "<= 2 dB")
    c0 = spectral_centroid(y[int(0.3 * SR):int(1.3 * SR)])
    c1 = spectral_centroid(y[int(4.7 * SR):int(5.7 * SR)])
    rep.check("crescendo roll brightens (centroid start -> top)", f"{c0:.0f}->{c1:.0f}", c1 >= 1.1 * c0, "x1.1")
    # params.rate
    y = inst.render([N(p, 0.0, 4.0, 80, "roll", params={"rate": 20.0})], seed=4)
    rep.info("roll params.rate pitch", midi_to_name(p))
    r = len(stroke_onsets(y, midi_to_hz(p), 0.5, 3.5, 20.0, over)) / 3.0
    rep.check("roll params.rate = 20: onsets/s", round(r, 1), abs(r / 20.0 - 1) <= 0.2, "20 +-20 %")
    # roll into a hit, determinism, fff headroom
    y = inst.render([N(p, 0.0, 2.0, 70, "roll"), N(p, 2.0, 1.0, 110, "hit")], seed=6)
    bad = clicks_away_from_onsets(y, [0.0, 2.0])
    rep.check("roll into a hit: no clicks away from onsets", len(bad), len(bad) == 0, "0", str(bad[:3]))
    e = [N(p, 0.0, 3.0, 100, "roll", expr=[[0, 0.5], [3, 1.0]])]
    rep.check("roll deterministic (same seed)", bool(np.array_equal(inst.render(e, seed=7), inst.render(e, seed=7))), True)
    y = inst.render([N(q, 0.0, 4.0, 127, "roll") for q in (p + c for c in chord) if lo <= q <= hi], seed=8)
    rep.check(f"fff {len(chord)}-note roll: peak / true peak", f"{peak_db(y):.2f}/{true_peak_db(y):.2f}",
              peak_db(y) < -1.0 and true_peak_db(y) < -0.5, "< -1 dBFS / -0.5 dBTP")


def check_mallet_order(rep, inst, order):
    p = (int(inst.ranges["hit"][0]) + int(inst.ranges["hit"][1])) // 2
    cs = {m: centroid_early(inst.render([N(p, 0.0, 2.0, 96, "hit", params={"mallet": m})], seed=3)) for m in order}
    ok = all(cs[a] > cs[b] for a, b in zip(order[:-1], order[1:]))
    rep.check(f"mallet hardness = brightness ({' > '.join(order)}) at {midi_to_name(p)}",
              " / ".join(f"{cs[m]:.0f}" for m in order), ok, "decreasing centroid")


# ------------------------------------------------------------------------------------------ instruments
def test_xylophone(rep):
    inst = mallets.INSTRUMENTS["xylophone"]()
    standard_battery(rep, inst, pitched=["hit"], sustained=["hit", "roll"], reference_art="hit")
    check_pitch_and_level(rep, inst)
    check_mallet_order(rep, inst, ["hard", "medium", "soft"])
    check_round_robin(rep, inst)
    check_rolls(rep, inst)
    check_common(rep, inst, idle_vel=64)


def test_marimba(rep):
    inst = mallets.INSTRUMENTS["marimba"]()
    standard_battery(rep, inst, pitched=["hit"], sustained=["hit", "roll"], reference_art="hit")
    check_pitch_and_level(rep, inst)
    check_round_robin(rep, inst)
    check_rolls(rep, inst)
    check_common(rep, inst)
    # the low register rings longer than the top (no dampers): time to -40 dB
    t40 = {}
    for p in (41, 68, 96):
        r = release_report(inst.render([N(p, 0.0, 0.1, 96, "hit")], seed=5), 0.05)
        t40[p] = r["t60_s"] or 99.0
    rep.check("hit: decay shortens up the range (T60 F2 > G#4 > C7)", " / ".join(f"{t40[p]:.2f}" for p in t40),
              t40[41] > t40[68] > t40[96], "decreasing")


def test_vibraphone(rep):
    inst = mallets.INSTRUMENTS["vibraphone"]()
    standard_battery(rep, inst, pitched=["hit", "sustain", "bowed"], sustained=["sustain", "hit", "bowed"])
    check_pitch_and_level(rep, inst, art="sustain")
    check_mallet_order(rep, inst, ["hard", "soft"])
    check_round_robin(rep, inst, art="sustain")
    check_common(rep, inst, art="sustain")
    lo, hi = (int(v) for v in inst.ranges["hit"])
    # pedal: damper vs let ring
    for p in (55, 72, 88):
        r = release_report(inst.render([N(p, 0.0, 1.0, 100, "sustain")], seed=7), 1.0)
        rep.check(f"damper {midi_to_name(p)}: drop 0.5 s after note-off", round(r["drop_0_5s_db"], 1), r["drop_0_5s_db"] >= 30, ">= 30 dB")
        r2 = release_report(inst.render([N(p, 0.0, 1.0, 100, "hit")], seed=7), 1.0)
        rep.check(f"pedal down {midi_to_name(p)} (hit): still ringing 0.5 s after note-off", round(r2["drop_0_5s_db"], 1),
                  r2["drop_0_5s_db"] <= 10, "drop <= 10 dB")
    r = release_report(inst.render([N(62, 0.0, 0.2, 96, "hit")], seed=5), 0.05)
    rep.check("hit D4: natural ring T60 (s)", r["t60_s"], (r["t60_s"] or 99) >= 4.0, ">= 4 s")
    # motor: depth and the shared shaft phase
    for p in (60, 74, 86):
        f0 = midi_to_hz(p)
        y = inst.render([N(p, 0.0, 4.0, 96, "sustain", params={"motor": 4.5})], seed=1)
        pp, corr = band_mod(y, f0, 0.6, 3.6, 4.5)
        rep.check(f"motor 4.5 Hz {midi_to_name(p)}: fundamental modulation p-p", round(pp, 1), pp >= 6.0, ">= 6 dB",
                  f"phase corr with the shaft {corr:.2f}")
        rep.check(f"motor {midi_to_name(p)}: follows the shaft phase (corr)", round(corr, 3), corr >= 0.8, ">= 0.8")
        y0 = inst.render([N(p, 0.0, 4.0, 96, "sustain")], seed=1)
        pp0, _ = band_mod(y0, f0, 0.6, 3.6, 4.5)
        rep.check(f"motor off {midi_to_name(p)}: modulation p-p", round(pp0, 1), pp0 <= 2.0, "<= 2 dB")
    y = inst.render([N(67, 0.37, 4.0, 90, "sustain", params={"motor": 3.0}), N(74, 1.13, 3.0, 90, "sustain", params={"motor": 3.0})], seed=2)
    _, c1 = band_mod(y, midi_to_hz(67), 1.5, 3.9, 3.0)
    _, c2 = band_mod(y, midi_to_hz(74), 1.5, 3.9, 3.0)
    rep.check("motor: notes struck at different times pulse together (corr G4 / D5)", f"{c1:.2f}/{c2:.2f}",
              c1 >= 0.7 and c2 >= 0.7, ">= 0.7 each")
    # bowed: steady, seamless loops, swell, range ends in tune
    for p in (57, 69, 88):
        y = inst.render([N(p, 0.0, 10.0, 90, "bowed")], seed=3)
        _, st = loudness_curve(y[int(2.0 * SR):int(9.5 * SR)], 1.0, 0.25)
        rep.check(f"bowed {midi_to_name(p)} 10 s: steady (1 s loudness std)", round(float(np.std(st)), 2), np.std(st) <= 1.5, "<= 1.5 dB")
        cl = [c for c in find_clicks(y) if 0.3 < c[0] < 10.0]
        rep.check(f"bowed {midi_to_name(p)} 10 s: no clicks (loop seams)", len(cl), len(cl) == 0, "0", str(cl[:3]))
    y = inst.render([N(69, 0.0, 6.0, 120, "bowed", expr=[[0, 0.1], [5.0, 1.0], [6.0, 1.0]])], seed=3)
    t, lk = loudness_curve(y, 0.5, 0.25)
    rise_db = float(lk[(t > 4.6) & (t < 5.6)].mean() - lk[(t > 1.0) & (t < 1.6)].mean())
    rep.check("bowed swell (expr 0.1 -> 1, 1.3 s -> 5.1 s): rise", round(rise_db, 1), rise_db >= 10.0, ">= 10 dB",
              "law: 24 dB per unit d below vel 96")
    worst = max(abs(measure_f0(inst.render([N(p, 0, 3.0, 96, "bowed")], seed=1), midi_to_hz(p), 0.8, 3.0)["cents"])
                for p in range(lo, hi + 1))
    rep.check("bowed pitch every semitone F3-F6 (worst)", round(worst, 2), worst <= 5.0, "|c|<=5")
    try:
        inst.render([N(60, 0, 2.0, 80, "bowed"), N(64, 0, 2.0, 80, "bowed"), N(67, 0, 2.0, 80, "bowed")])
        rep.check("3 bowed notes at once rejected", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check("3 bowed notes at once rejected", True, True, "PlayabilityError")


# ------------------------------------------------------------------------------------------ the three new ids
def fund_env_db(y, f0, t0, t1, bw=0.04):
    """Level of the fundamental band over time (dB, 1 kHz steps) for left, right and their mean."""
    y = np.asarray(y, dtype=np.float64)
    sos = signal.butter(3, [f0 * (1 - bw), f0 * (1 + bw)], "band", fs=SR, output="sos")
    out = []
    for sig in (y[:, 0], y[:, 1], y.mean(axis=1)):
        e = np.abs(signal.hilbert(signal.sosfiltfilt(sos, sig)))[int(t0 * SR):int(t1 * SR)][::48]
        out.append(20 * np.log10(e + 1e-9))
    return out


def pp(e):
    return float(np.percentile(e, 98) - np.percentile(e, 2))


def check_velocity_table(rep, inst, art, pitches, ranks=(0,)):
    """Loudness (momentary max, mean of the round-robin positions) at eight velocities for three pitches, and
    at every third velocity for the middle one: it must rise with velocity, with no step down."""
    def level(p, v):
        return float(np.mean([lufs_momentary_max(inst.render([N(p, 0.0, 2.0, v, art, params={"rank": r} if len(ranks) > 1 else {})], seed=3))
                              for r in ranks]))
    for p in pitches:
        row = [level(p, v) for v in VELS]
        st = np.diff(row)
        rep.check(f"velocity table {midi_to_name(p)}: LUFS at vel {'/'.join(str(v) for v in VELS)}", " ".join(f"{v:.1f}" for v in row),
                  st.min() > 0.0, "rising", f"smallest step {st.min():+.2f} dB")
    p = pitches[len(pitches) // 2]
    fine = [level(p, v) for v in range(4, 128, 3)]
    st = np.diff(fine)
    rep.check(f"loudness {midi_to_name(p)} vel 4..127 in steps of 3: smallest step", round(float(st.min()), 3), st.min() > 0.0, "> 0 dB (no step down)",
              f"vel 4 {fine[0]:.1f} -> vel 127 {fine[-1]:.1f} LUFS")


def check_centre(rep, inst, art, pitches, limit=1.0, each=True):
    """Left minus right level of single notes: the instrument sits in the centre."""
    d = {}
    for p in pitches:
        y = np.asarray(inst.render([N(p, 0.0, 1.5, 96, art)], seed=2), dtype=np.float64)
        d[p] = 10 * np.log10(np.sum(y[:, 0] ** 2) / np.sum(y[:, 1] ** 2))
    v = np.array(list(d.values()))
    if each:
        rep.check("stereo: left minus right of every note (worst)", round(float(np.abs(v).max()), 2), np.abs(v).max() <= limit, f"<= {limit} dB",
                  f"at {midi_to_name(max(d, key=lambda k: abs(d[k])))}")
    else:
        rep.info("stereo: left minus right per note (dB, min..max)", f"{v.min():+.1f}..{v.max():+.1f}",
                 f"the pads' places in the pan as recorded; {midi_to_name(min(d, key=d.get))} is the furthest right, {midi_to_name(max(d, key=d.get))} the furthest left")
        rep.check("stereo: mean left minus right over the range", round(float(v.mean()), 2), abs(v.mean()) <= limit, f"|.| <= {limit} dB")


def test_steel_pan(rep):
    inst = mallets.INSTRUMENTS["steel_pan"]()
    standard_battery(rep, inst, pitched=["hit"], sustained=["hit", "roll"], reference_art="hit")
    lo, hi = (int(v) for v in inst.ranges["hit"])
    # pitch and level: every semitone, every position of the round robin (3 x 4 takes repeat after 12 strokes)
    lv = {}
    for vel, ranks in ((96, range(12)), (30, range(4)), (64, range(4)), (120, range(6))):
        worst, where = 0.0, ""
        for p in range(lo, hi + 1):
            for r in ranks:
                y = inst.render([N(p, 0.0, 0.8, vel, "hit", params={"rank": r})], seed=9)
                c = measure_f0(y, midi_to_hz(p), t0=0.03, t1=0.6)["cents"]
                if abs(c) > abs(worst):
                    worst, where = c, f"{midi_to_name(p)} stroke {r}"
                if vel == 96:
                    lv[(p, r)] = lufs_momentary_max(y)
        rep.check(f"pitch vel{vel} every semitone, {len(ranks)} round-robin strokes (worst)", round(worst, 2), abs(worst) <= 5.0, "|c|<=5", where)
    v = np.array(list(lv.values()))
    kmin, kmax = min(lv, key=lv.get), max(lv, key=lv.get)
    rep.check("loudness vel96 every semitone, 12 strokes: spread", round(float(v.max() - v.min()), 2), v.max() - v.min() <= 6.0, "<= 6 dB",
              f"min {midi_to_name(kmin[0])} stroke {kmin[1]}, max {midi_to_name(kmax[0])} stroke {kmax[1]}")
    rep.check("reference level vel96 (median)", round(float(np.median(v)), 2), abs(np.median(v) + 20.0) <= 1.0, "-20+-1 LUFS")
    per = [np.ptp([lv[(p, r)] for r in range(12)]) for p in range(lo, hi + 1)]
    rep.info("loudness vel96: takes of one note differ by (dB, median / worst)", f"{np.median(per):.2f}/{max(per):.2f}")
    # velocity: level and colour
    check_velocity_table(rep, inst, "hit", [lo, 71, hi], ranks=range(4))
    for p in (lo, 71, hi):
        ys = inst.render([N(p, 0.0, 2.0, 30, "hit")], seed=3)
        yl = inst.render([N(p, 0.0, 2.0, 120, "hit")], seed=3)
        us, ul = upper_share_db(ys, midi_to_hz(p)), upper_share_db(yl, midi_to_hz(p))
        rep.check(f"timbre {midi_to_name(p)}: upper-partial share vel30 -> vel120", round(ul - us, 2), ul - us >= 3.0, ">= +3 dB",
                  f"{us:.1f} -> {ul:.1f} dB; centroid {centroid_early(ys):.0f} -> {centroid_early(yl):.0f} Hz")
    # headroom: every pad, every take of the hardest layer
    worst, where = -99.0, ""
    for p in range(lo, hi + 1):
        for r in range(6):
            pk = peak_db(inst.render([N(p, 0.0, 0.5, 127, "hit", params={"rank": r})], seed=4))
            if pk > worst:
                worst, where = pk, f"{midi_to_name(p)} stroke {r}"
    rep.check("peak vel127 single note, every pad and take (worst)", round(worst, 2), worst <= -3.0, "<= -3 dBFS", where)
    # the round robin: three strokes on one pad are three recordings
    p = 67
    ys = [np.asarray(inst.render([N(p, 0.0, 0.5, 96, "hit", params={"rank": r})], seed=1)[: int(0.4 * SR)].mean(axis=1), dtype=np.float64) for r in range(3)]
    rho = max(abs(float(np.dot(ys[a], ys[b]) / np.sqrt(np.dot(ys[a], ys[a]) * np.dot(ys[b], ys[b])))) for a, b in ((0, 1), (1, 2), (0, 2)))
    rep.check("round robin: three strokes on G4 are three takes (largest waveform corr)", round(rho, 3), rho < 0.98, "< 0.98")
    check_round_robin(rep, inst)
    check_rolls(rep, inst, chord=(0, 4), over=0.8)
    # double-stop roll: two rolled notes share the two mallets, the strokes alternate between them
    a, b = 64, 67
    nom = 0.5 * (inst.roll_rate(a) + inst.roll_rate(b))
    y2 = inst.render([N(a, 0.0, 5.0, 80, "roll"), N(b, 0.0, 5.0, 80, "roll")], seed=5)
    y1 = inst.render([N(a, 0.0, 5.0, 80, "roll")], seed=5)
    r2 = len(stroke_onsets(y2, midi_to_hz(a), 1.0, 4.5, nom, 0.8)) / 3.5
    r1 = len(stroke_onsets(y1, midi_to_hz(a), 1.0, 4.5, nom, 0.8)) / 3.5
    rep.check("double-stop roll E4+G4: strokes per second, both notes together", round(r2, 1), abs(r2 / nom - 1) <= 0.25, f"{nom:.1f} +-25 %",
              f"one rolled note alone: {r1:.1f}/s (two mallets cannot play twice as many)")
    l2, l1 = lufs_momentary_max(y2), lufs_momentary_max(y1)
    rep.info("double-stop roll vs one rolled note at the same velocity (dB)", round(l2 - l1, 2), "each note gets every second stroke")
    _, st = loudness_curve(y2[int(1.0 * SR):int(4.5 * SR)], 1.0, 0.25)
    rep.check("double-stop roll: steady (1 s loudness std)", round(float(np.std(st)), 2), np.std(st) <= 1.0, "<= 1 dB")
    check_common(rep, inst, chord=(0, 4))
    check_centre(rep, inst, "hit", range(lo, hi + 1), limit=1.5, each=False)
    # the natural ring: short, and shorter up the range
    t60 = {p: release_report(inst.render([N(p, 0.0, 0.1, 96, "hit")], seed=5), 0.05)["t60_s"] or 99.0 for p in (lo, 71, hi)}
    rep.check("hit: natural ring T60 (C4 / B4 / B5, s)", " / ".join(f"{t60[p]:.2f}" for p in t60), all(0.3 <= t <= 2.5 for t in t60.values()), "0.3..2.5 s each")


def test_hand_chimes(rep):
    inst = mallets.INSTRUMENTS["hand_chimes"]()
    standard_battery(rep, inst, pitched=["hit", "sustain"], sustained=["sustain", "hit"])
    lo, hi = (int(v) for v in inst.ranges["hit"])
    mid = (lo + hi) // 2
    # pitch and level at every semitone (in-between notes are a neighbouring chime shifted up to 2 semitones)
    for vel in (96, 30):
        worst, where, lv = 0.0, "", {}
        for p in range(lo, hi + 1):
            y = inst.render([N(p, 0.0, 2.0, vel, "sustain")], seed=9)
            c = measure_f0(y, midi_to_hz(p), t0=0.03, t1=0.6)["cents"]
            if abs(c) > abs(worst):
                worst, where = c, midi_to_name(p)
            lv[p] = lufs_momentary_max(y)
        rep.check(f"pitch vel{vel} every semitone (worst)", round(worst, 2), abs(worst) <= 5.0, "|c|<=5", where)
        if vel == 96:
            v = np.array(list(lv.values()))
            rep.check("loudness vel96 every semitone: spread", round(float(v.max() - v.min()), 2), v.max() - v.min() <= 6.0, "<= 6 dB")
            rep.check("reference level vel96 (median)", round(float(np.median(v)), 2), abs(np.median(v) + 20.0) <= 1.0, "-20+-1 LUFS")
    shifts = [abs(p - next(iter(inst.choose("default", p, 0)[1].values())).root) for p in range(lo, hi + 1)]
    rep.check("largest shift of a chime (semitones)", round(max(shifts), 2), max(shifts) <= 2.2, "<= 2.2", "A5, A#5 and D6: the recorded A5 and D6 are left out")
    check_velocity_table(rep, inst, "sustain", [lo, mid, hi])
    ys, yl = inst.render([N(mid, 0.0, 2.0, 30, "sustain")], seed=3), inst.render([N(mid, 0.0, 2.0, 120, "sustain")], seed=3)
    us, ul = upper_share_db(ys, midi_to_hz(mid)), upper_share_db(yl, midi_to_hz(mid))
    rep.check(f"timbre: upper-partial share vel30 -> vel120 ({midi_to_name(mid)})", round(ul - us, 2), ul - us >= 3.0, ">= +3 dB", f"{us:.1f} -> {ul:.1f} dB")
    worst, where = -99.0, ""
    for p in range(lo, hi + 1):
        pk = peak_db(inst.render([N(p, 0.0, 0.5, 127, "hit")], seed=4))
        if pk > worst:
            worst, where = pk, midi_to_name(p)
    rep.check("peak vel127 single note, every semitone (worst)", round(worst, 2), worst <= -3.0, "<= -3 dBFS", where)
    # the long natural ring: decay of the fundamental from 1 s to 6 s of a held (let ring) note, against the take's
    cal = json.loads((HERE / "calibration.json").read_text(encoding="utf-8"))["hand_chimes"]["takes"]
    rec = {v["bar"]: v["t60_s"] for v in cal.values() if "excluded" not in v}
    for p in (60, 72, 84, 96):
        y = inst.render([N(p, 0.0, 7.0, 96, "hit")], seed=5)
        e = fund_env_db(y, midi_to_hz(p), 0.2, 6.0)[2]
        below = np.nonzero(e < e[0] - 35.0)[0]              # as the calibration: from 0.2 s until 35 dB down
        e = e[: int(below[0]) if len(below) else len(e)]
        rate = -float(np.polyfit(np.arange(len(e)) / 1000.0, e, 1)[0])
        rep.check(f"hit {midi_to_name(p)}: natural ring T60 (s)", round(60.0 / rate, 1), abs(60.0 / rate / rec[p] - 1) <= 0.25, f"recorded {rec[p]} s +-25 %")
    for p in (60, 78, 96):
        r = release_report(inst.render([N(p, 0.0, 1.0, 100, "sustain")], seed=7), 1.0)
        rep.check(f"damper {midi_to_name(p)}: drop 0.5 s after note-off", round(r["drop_0_5s_db"], 1), r["drop_0_5s_db"] >= 30, ">= 30 dB")
    for p in (60, 78):
        r2 = release_report(inst.render([N(p, 0.0, 1.0, 100, "hit")], seed=7), 1.0)
        rep.check(f"let ring {midi_to_name(p)} (hit): still ringing 0.5 s after note-off", round(r2["drop_0_5s_db"], 1), r2["drop_0_5s_db"] <= 10, "drop <= 10 dB")
    y = inst.render([N(mid, 0.0, 1.0, 100, "sustain", params={"damp": 1.5})], seed=7)
    r = release_report(y, 1.0)
    rep.check("params.damp = 1.5 s: a slow damper (drop 0.5 s after note-off)", round(r["drop_0_5s_db"], 1), 12 <= r["drop_0_5s_db"] <= 30, "12..30 dB")
    # a repeated note: the same chime struck again while it rings (the clapper takes most of the old ring away)
    ev = [N(72, 0.5 * k, 0.4, 96, "hit") for k in range(8)]
    t, lk = loudness_curve(inst.render(ev, seed=2), 0.4, 0.05)
    at = [float(lk[int(np.argmin(np.abs(t - (0.5 * k + 0.3))))]) for k in range(8)]
    rep.check("repeated C5, 8 strokes 0.5 s apart: loudness after each stroke, spread", round(max(at) - min(at), 2), max(at) - min(at) <= 3.0, "<= 3 dB",
              "the old ring and the new stroke add with a random phase: without the contact damping two strokes can cancel or double")
    bad = clicks_away_from_onsets(inst.render(ev, seed=2), [e.start for e in ev], guard=0.04)
    rep.check("repeated C5: no clicks away from the strokes", len(bad), len(bad) == 0, "0", str(bad[:3]))
    # both microphones in phase and level: nothing is lost in mono, every chime sits in the centre
    worst, where = 0.0, ""
    for p in range(lo, hi + 1, 2):
        y = np.asarray(inst.render([N(p, 0.0, 2.0, 96, "hit")], seed=2), dtype=np.float64)[: int(2.0 * SR)]
        loss = 10 * np.log10(np.mean(y.mean(axis=1) ** 2) / np.mean(0.5 * (y[:, 0] ** 2 + y[:, 1] ** 2)))
        if loss < worst:
            worst, where = loss, midi_to_name(p)
    rep.check("mono sum against the two channels' power, every 2nd semitone (worst)", round(worst, 2), worst >= -1.5, ">= -1.5 dB", where)
    check_centre(rep, inst, "hit", range(lo, hi + 1))
    check_common(rep, inst, art="sustain")
    try:
        inst.render([N(lo - 1, 0, 1.0, 80, "hit")])
        rep.check("B3 (below the lowest chime) rejected", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check("B3 (below the lowest chime) rejected", True, True, "PlayabilityError")


def test_wine_glasses(rep):
    inst = mallets.INSTRUMENTS["wine_glasses"]()
    standard_battery(rep, inst, pitched=["sustain"], sustained=["sustain"])
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    mid = (lo + hi) // 2
    cal = json.loads((HERE / "calibration.json").read_text(encoding="utf-8"))["wine_glasses"]
    for finger, vel in (("fast", 96), ("slow", 40)):
        worst, where, lv = 0.0, "", {}
        for p in range(lo, hi + 1):
            y = inst.render([N(p, 0.0, 2.0, vel, "sustain")], seed=9)
            c = measure_f0(y, midi_to_hz(p), t0=0.12, t1=2.0)["cents"]
            if abs(c) > abs(worst):
                worst, where = c, midi_to_name(p)
            lv[p] = lufs_momentary_max(y)
        rep.check(f"pitch vel{vel} ({finger} finger) every semitone (worst)", round(worst, 3), abs(worst) <= 5.0, "|c|<=5", where)
        v = np.array(list(lv.values()))
        rep.check(f"loudness vel{vel} ({finger} finger) every semitone: spread", round(float(v.max() - v.min()), 2), v.max() - v.min() <= 6.0, "<= 6 dB")
        if vel == 96:
            rep.check("reference level vel96 (median)", round(float(np.median(v)), 2), abs(np.median(v) + 20.0) <= 1.0, "-20+-1 LUFS")
    shifts = {p: p - inst.take_for(p, "fast")[0] for p in range(lo, hi + 1)}
    rep.check("largest shift of a glass (semitones)", round(max(abs(v) for v in shifts.values()), 2), max(abs(v) for v in shifts.values()) <= 5.5, "<= 5.5",
              f"{midi_to_name(lo)} {shifts[lo]:+.2f}, {midi_to_name(hi)} {shifts[hi]:+.2f}")
    check_velocity_table(rep, inst, "sustain", [lo, mid, hi])
    ys, yl = inst.render([N(mid, 0.0, 3.0, 30, "sustain")], seed=3), inst.render([N(mid, 0.0, 3.0, 120, "sustain")], seed=3)
    us, ul = upper_share_db(ys[int(0.8 * SR):], midi_to_hz(mid), 2.0), upper_share_db(yl[int(0.8 * SR):], midi_to_hz(mid), 2.0)
    rep.check(f"timbre: overtones and hiss against the tone, vel30 -> vel120 ({midi_to_name(mid)})", round(ul - us, 2), ul - us >= 3.0, ">= +3 dB", f"{us:.1f} -> {ul:.1f} dB")
    # the wavering: its depth (waver 0 / default / 1) and its rate against the recording's
    for p, vel, finger in ((75, 96, "fast"), (86, 96, "fast"), (78, 40, "slow")):
        f0 = midi_to_hz(p)
        y = inst.render([N(p, 0.0, 12.0, vel, "sustain")], seed=5)
        eL, eR, eM = fund_env_db(y, f0, 1.5, 11.5)
        rep.check(f"wavering {midi_to_name(p)} vel{vel} ({finger}): fundamental peak to peak, left / right / mono", f"{pp(eL):.1f}/{pp(eR):.1f}/{pp(eM):.1f}",
                  2.0 <= pp(eL) <= 8.0 and 2.0 <= pp(eR) <= 8.0, "2..8 dB per channel (gentle)")
        fr, P = signal.welch(eL - eL.mean(), 1000.0, nperseg=4096)
        sel = (fr >= 0.3) & (fr <= 12.0)
        cen = float((fr[sel] * P[sel]).sum() / P[sel].sum())
        root, take = inst.take_for(p, finger)
        ref = cal["takes"][take.key]["waver_centroid_hz"] * 2.0 ** ((p - root) / 12.0)
        rep.check(f"wavering {midi_to_name(p)} vel{vel}: rate (Hz, centroid 0.3-12 Hz)", round(cen, 2), abs(cen / ref - 1) <= 0.3, f"recorded {ref:.2f} +-30 %")
    f0 = midi_to_hz(78)
    y = inst.render([N(78, 0.0, 12.0, 96, "sustain", params={"waver": 0.0})], seed=5)
    e0 = pp(fund_env_db(y, f0, 1.5, 11.5)[0])
    y = inst.render([N(78, 0.0, 12.0, 96, "sustain", params={"waver": 1.0})], seed=5)
    e1 = pp(fund_env_db(y, f0, 1.5, 11.5)[0])
    recd = cal["takes"][inst.take_for(78, "fast")[1].key]["waver_pp_db"][0]
    rep.check("params.waver = 0: a still tone (peak to peak)", round(e0, 2), e0 <= 0.5, "<= 0.5 dB")
    rep.check("params.waver = 1: about as deep as recorded (peak to peak)", round(e1, 1), e1 >= 15.0, ">= 15 dB", f"this glass was recorded with {recd} dB")
    worst = abs(measure_f0(y, f0, t0=0.12, t1=6.0)["cents"])
    rep.check("pitch at waver = 1", round(worst, 3), worst <= 5.0, "|c|<=5")
    # a tone that holds: 40 s runs twice round the shortest recording
    for p, vel in ((86, 40), (75, 96)):
        y = inst.render([N(p, 0.0, 40.0, vel, "sustain")], seed=3)
        _, st = loudness_curve(y[int(1.0 * SR):int(39.5 * SR)], 1.0, 0.25)
        rep.check(f"sustain {midi_to_name(p)} vel{vel} 40 s: steady (1 s loudness std)", round(float(np.std(st)), 2), np.std(st) <= 1.0, "<= 1 dB")
        cl = [c for c in find_clicks(y) if 0.5 < c[0] < 40.0]
        rep.check(f"sustain {midi_to_name(p)} 40 s: no clicks (loop seams)", len(cl), len(cl) == 0, "0", str(cl[:3]))
    # the beginning: the tone sings in, slower when soft
    ta = {}
    for vel in (40, 110):
        y = inst.render([N(mid, 0.5, 3.0, vel, "sustain", params={"waver": 0.0})], seed=2)
        e = fund_env_db(y, midi_to_hz(mid), 0.0, 3.4)[2]
        steady = float(np.median(e[2000:3000]))
        ta[vel] = (int(np.argmax(e >= steady - 3.0)) - 500) / 1000.0
        sc = click_score(y, 0.5)
        rep.check(f"attack vel{vel}: no click at the onset (HF score)", round(float(sc), 2), sc < 12.0, "< 12 dB")
    rep.check("attack: time to reach -3 dB of the held level, vel40 / vel110 (s)", f"{ta[40]:.2f}/{ta[110]:.2f}",
              0.1 <= ta[110] < ta[40] <= 0.6, "0.1..0.6 s, slower when soft")
    y = inst.render([N(mid, 0.5, 2.0, 96, "sustain", params={"attack": 1.2, "waver": 0.0})], seed=2)
    e = fund_env_db(y, midi_to_hz(mid), 0.0, 2.4)[2]
    t3 = (int(np.argmax(e >= float(np.median(e[1900:2300])) - 3.0)) - 500) / 1000.0
    rep.check("params.attack = 1.2 s: time to -3 dB (s)", round(t3, 2), 0.6 <= t3 <= 1.2, "0.6..1.2 s")
    # the finger leaves: the glass rings (longer for the low glasses), the hiss stops; params.damp stops the glass
    ring = {}
    for p in (lo, 78, hi):
        y = inst.render([N(p, 0.0, 1.5, 96, "sustain", params={"waver": 0.0})], seed=7)
        e = fund_env_db(y, midi_to_hz(p), 1.6, 2.6)[2]
        ring[p] = 60.0 / -float(np.polyfit(np.arange(len(e)) / 1000.0, e, 1)[0])
    rep.check(f"ring after the finger leaves: T60 {midi_to_name(lo)} / {midi_to_name(78)} / {midi_to_name(hi)} (s)", " / ".join(f"{ring[p]:.2f}" for p in ring),
              ring[lo] > ring[hi] and 1.0 <= ring[hi] and ring[lo] <= 6.0, "falling, 1..6 s", f"measured on the release recordings: {cal['ring_t60']}")
    r = release_report(inst.render([N(78, 0.0, 1.5, 96, "sustain", params={"damp": 0.3})], seed=7), 1.5)
    rep.check("params.damp = 0.3 s: drop 0.5 s after note-off", round(r["drop_0_5s_db"], 1), r["drop_0_5s_db"] >= 30, ">= 30 dB")
    y = np.asarray(inst.render([N(78, 0.0, 1.5, 96, "sustain")], seed=7), dtype=np.float64)
    hp = signal.sosfiltfilt(signal.butter(8, 1.7 * midi_to_hz(78), "high", fs=SR, output="sos"), y.mean(axis=1))
    h0 = 10 * np.log10(np.mean(hp[int(0.8 * SR):int(1.4 * SR)] ** 2) + 1e-30)
    h1 = 10 * np.log10(np.mean(hp[int(2.0 * SR):int(2.5 * SR)] ** 2) + 1e-30)
    rep.check("the hiss stops with the finger: above 1.7 x f0, 0.5-1 s after note-off against before", round(h1 - h0, 1), h1 - h0 <= -30.0, "<= -30 dB")
    # a glass rubbed again while it rings: the finger takes the ring over (no bump, no hole)
    y = inst.render([N(78, 0.0, 1.5, 96, "sustain", params={"waver": 0.0}), N(78, 1.5, 1.5, 96, "sustain", params={"waver": 0.0})], seed=4)
    e = fund_env_db(y, midi_to_hz(78), 1.0, 2.6)[2]
    ref = float(np.median(e[:400]))
    rep.check("rubbed again at note-off: fundamental through the join, lowest / highest re the held level (dB)", f"{e.min() - ref:+.1f}/{e.max() - ref:+.1f}",
              e.min() - ref >= -4.0 and e.max() - ref <= 1.5, ">= -4 / <= +1.5 dB")
    # mono, centre, swell, chords
    y = np.asarray(inst.render([N(p, 0.0, 6.0, 96, "sustain") for p in (72, 76, 79, 84)], seed=6), dtype=np.float64)[int(1.0 * SR):int(6.0 * SR)]
    loss = 10 * np.log10(np.mean(y.mean(axis=1) ** 2) / np.mean(0.5 * (y[:, 0] ** 2 + y[:, 1] ** 2)))
    recl = min(v["mono_loss_db"] for v in cal["takes"].values())
    rep.check("mono sum of a 4-note chord against the two channels' power", round(float(loss), 2), loss >= -0.5, ">= -0.5 dB", f"the recordings lose up to {recl} dB")
    rep.info("limiter gain reduction: 4-note chord vel96 (dB)", round(inst.last_gr_db, 2))
    check_centre(rep, inst, "sustain", range(lo, hi + 1))
    y = inst.render([N(mid, 0.0, 8.0, 120, "sustain", expr=[[0, 0.1], [6.0, 1.0], [8.0, 1.0]])], seed=3)
    t, lk = loudness_curve(y, 0.5, 0.25)
    sel = (t > 0.8) & (t < 6.4)
    k = lk[sel]
    rep.check("swell (expr 0.1 -> 1 over 6 s): rise", round(float(k[-3:].mean() - k[:3].mean()), 1), k[-3:].mean() - k[:3].mean() >= 12.0, ">= 12 dB")
    rep.check("swell: largest dip below the running max", round(float(np.max(np.maximum.accumulate(k) - k)), 2), np.max(np.maximum.accumulate(k) - k) <= 2.0, "<= 2 dB")
    for name, ev in (("5 glasses at once", [N(lo + 2 * k, 0, 1.0, 80, "sustain") for k in range(5)]),
                     ("params.waver = 2", [N(mid, 0, 1.0, 80, "sustain", params={"waver": 2.0})]),
                     ("params.finger = 'thumb'", [N(mid, 0, 1.0, 80, "sustain", params={"finger": "thumb"})]),
                     ("a struck note (no such recording)", [N(mid, 0, 1.0, 80, "hit")])):
        try:
            inst.render(ev)
            rep.check(f"{name} rejected", False, False, "PlayabilityError")
        except PlayabilityError:
            rep.check(f"{name} rejected", True, True, "PlayabilityError")
    e = [N(mid, 0.0, 3.0, 100, "sustain", expr=[[0, 0.5], [3, 1.0]]), N(mid + 4, 1.0, 2.0, 60, "sustain")]
    rep.check("deterministic with expr and two fingers (same seed)", bool(np.array_equal(inst.render(e, seed=7), inst.render(e, seed=7))), True)
    rng = np.random.default_rng(0)
    ev, t = [], 0.0
    while t < 60.0:
        for v in range(2):
            ev.append(N(int(rng.integers(lo, hi + 1)), t + 0.001 * v, 0.9, 60 + 40 * rng.random(), "sustain"))
        t += 1.0
    t0 = time.time()
    y = inst.render(ev, seed=1, strict=False)
    dt = time.time() - t0
    rep.check(f"render speed: 60 s of two-voice notes with their rings ({len(ev)} notes)", round(dt, 2), dt < 30.0, "< 30 s")
    rep.check("dense 60 s passage: peak / true peak", f"{peak_db(y):.2f}/{true_peak_db(y):.2f}", peak_db(y) < -1.0 and true_peak_db(y) < -0.5, "< -1 dBFS / -0.5 dBTP")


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
    print(f"\n== mallets: {total} rows, {fails} failures, {time.time() - t0:.1f}s")
    if set(ids) == set(IDS):
        (HERE / "test_results.json").write_text(json.dumps({"name": "mallets", "failures": fails, "seconds": round(time.time() - t0, 1),
                                                           "reports": reports}, indent=1, default=str), encoding="utf-8", newline="\n")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main(sys.argv[1:] or IDS)
