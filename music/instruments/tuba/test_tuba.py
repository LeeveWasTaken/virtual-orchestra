"""Tuba tests: core.testkit.standard_battery + tuba-specific checks. Exits 1 on any failure.

    python music/instruments/tuba/test_tuba.py

Explicit exception (argued in README.md, "Staccato pitch"): the battery's pitch check is run for sustain,
legato and marcato; staccato pitch is checked below with measure_f0's harmonic estimate (partials 2-4,
same core function, same +-5 cents), because on 0.3 s low notes the fundamental estimate is biased by
the recording room's low modes. Both estimates are reported for every staccato probe.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np
from scipy import signal

from core import SR
from core.analysis import (click_score, find_clicks, lufs_momentary_max, measure_f0, peak_db, release_report,
                           spectral_centroid)
from core.dsp import to_mono
from core.events import NoteEvent as N
from core.instrument import PlayabilityError
from core.testkit import Report, standard_battery
from core.theory import midi_to_hz, midi_to_name

from instrument import Tuba
from tuba_calib import acf_track, harmonic_sum_f0
from tuba_dsp import exciter


def band_db(y, lo, hi):
    f, p = signal.welch(to_mono(np.asarray(y, dtype=np.float64)), SR, nperseg=16384)
    return float(10 * np.log10(p[(f >= lo) & (f < hi)].sum() / (p.sum() + 1e-30) + 1e-30))


def main() -> None:
    rep = Report("tuba")
    inst = Tuba()
    t_start = time.time()

    # ---- the contract battery ---------------------------------------------------------------------------
    standard_battery(rep, inst, pitched=["sustain", "legato", "marcato"], sustained=["sustain", "legato"],
                     reference_art="sustain")

    # ---- staccato pitch (harmonic estimate, every usable take via several seeds) ---------------------------
    worst_h = 0.0
    for p in list(range(26, 66, 5)) + [65]:
        for vel in (96, 45):
            cs, fs = [], []
            for seed in range(4):
                y = inst.render([N(p, 0.0, 0.5, vel, "staccato")], seed=seed)
                m = measure_f0(y, midi_to_hz(p), t0=0.03, t1=0.6)
                c = m["cents_harmonic"] if np.isfinite(m["cents_harmonic"]) else m["cents"]
                cs.append(c)
                fs.append(m["cents"])
            w = float(max(cs, key=abs))
            worst_h = max(worst_h, abs(w))
            rep.check(f"pitch staccato {midi_to_name(p)} v{vel} (harmonic, 4 seeds)", round(w, 2), abs(w) <= 5.0, "|c|<=5",
                      f"fundamental est. {min(fs):+.1f}..{max(fs):+.1f} c")
    rep.info("pitch staccato worst |cents| (harmonic)", round(worst_h, 2))

    # ---- low register: contract estimate (fundamental) and waveform period checked, harmonic reported ------
    for p in (26, 28, 29, 31, 33, 34, 36, 38):
        y = inst.render([N(p, 0.0, 2.0, 96, "sustain")], seed=1)
        my = to_mono(y.astype(np.float64))
        m = measure_f0(y, midi_to_hz(p), t0=0.12, t1=2.0)
        _, _, pc = acf_track(my, midi_to_hz(p), 0.12, 2.0, win=1.0, hop=0.25, smooth=1)
        per = float(np.mean(pc))
        hs = 1200 * np.log2(harmonic_sum_f0(my, midi_to_hz(p), 0.12, 2.0) / midi_to_hz(p))
        worst = max(abs(m["cents"]), abs(per))
        rep.check(f"low pitch {midi_to_name(p)}: fundamental + period", round(worst, 2), worst <= 5.0, "|c|<=5",
                  f"fund {m['cents']:+.1f} (h1 {m['fundamental_rel_db']:+.0f} dB) period {per:+.1f} | info: harm(2-4) "
                  f"{m['cents_harmonic']:+.1f} harmsum(1-8) {hs:+.1f}")
    # independent cross-check with core YIN (mean pitch of the track) on sustain across the range
    wy = 0.0
    for p in list(range(26, 66, 5)) + [65]:
        y = inst.render([N(p, 0.0, 2.0, 96, "sustain")], seed=1)
        wy = max(wy, abs(measure_f0(y, midi_to_hz(p), t0=0.12, t1=2.0, method="yin")["cents"]))
    rep.check("pitch sustain, core YIN cross-check (worst of 9 probes)", round(wy, 2), wy <= 5.0, "|c|<=5")
    # long low D pedal: pitch stable over 8 s (drift flattening of the wobbly F1 pedal take): waveform period
    y = inst.render([N(26, 0.0, 8.0, 100, "sustain")], seed=1)
    _, _, pc = acf_track(to_mono(y.astype(np.float64)), midi_to_hz(26), 0.2, 8.0, win=1.0, hop=0.5, smooth=1)
    hc = [measure_f0(y, midi_to_hz(26), t0=t, t1=t + 1.0)["cents_harmonic"] for t in np.arange(0.2, 7.0, 0.5)]
    mx = float(np.max(np.abs(pc)))
    rep.check("D1 pedal 8 s: every 1 s window in tune (period)", round(mx, 2), mx <= 5.0, "|c|<=5",
              f"range {np.max(pc) - np.min(pc):.1f} c; harmonic estimate range {np.max(hc) - np.min(hc):.1f} c")

    # ---- loudness consistency of the other articulations -------------------------------------------------------
    for art, target in (("staccato", None), ("marcato", None)):
        vals = {}
        for p in range(26, 66, 3):
            vals[midi_to_name(p)] = lufs_momentary_max(inst.render([N(p, 0.0, 2.0, 96, art)], seed=2))
        v = np.array(list(vals.values()))
        rep.check(f"loudness spread {art}", round(float(v.max() - v.min()), 2), v.max() - v.min() <= 6.0, "<= 6 dB",
                  f"min {min(vals, key=vals.get)} {v.min():.1f} / max {max(vals, key=vals.get)} {v.max():.1f} / median {np.median(v):.1f}")

    # ---- headroom: every articulation, every 3 semitones, velocity 127 ---------------------------------------------
    worst = (-99.0, "")
    for art in inst.ranges:
        for p in range(26, 66, 3):
            y = inst.render([N(p, 0.0, 1.5, 127, art)], seed=4)
            pk = peak_db(y)
            if pk > worst[0]:
                worst = (pk, f"{art} {midi_to_name(p)}")
    rep.check("peak vel127 any articulation/pitch", round(worst[0], 2), worst[0] <= -3.0, "<= -3 dBFS", worst[1])

    # ---- dynamics change timbre: centroid and 300-1500 Hz share rise with velocity --------------------------------
    # required centroid ratio vel30 -> vel127: 1.4, except at the top (Bb3 and up) where the recordings
    # themselves brighten little (Bb3 sustain v1 -> v3: 239 -> 303 Hz = 1.27; D4 staccato v1 -> v2: 1.13)
    for p in (26, 34, 38, 46, 53, 58, 62):
        need = 1.25 if p >= 58 else 1.4
        cents, mids, lvls = [], [], []
        for v in (30, 64, 96, 127):
            y = inst.render([N(p, 0.0, 2.0, v, "sustain")], seed=3)
            seg = y[int(0.3 * SR): int(2.0 * SR)]
            cents.append(spectral_centroid(seg))
            mids.append(band_db(seg, 300, 1500))
            lvls.append(lufs_momentary_max(y))
        mono = all(b > a for a, b in zip(cents, cents[1:]))
        rep.check(f"timbre {midi_to_name(p)}: centroid rises with velocity", round(cents[-1] / cents[0], 2),
                  mono and cents[-1] / cents[0] >= need, f"monotone, ratio >= {need}",
                  "centroid " + "/".join(f"{c:.0f}" for c in cents) + " Hz; 300-1500 Hz share "
                  + "/".join(f"{m:.1f}" for m in mids) + " dB; LUFS " + "/".join(f"{l:.1f}" for l in lvls))
        rep.check(f"timbre {midi_to_name(p)}: 300-1500 Hz share rises pp->ff", round(mids[-1] - mids[0], 2), mids[-1] - mids[0] >= 4.0, ">= 4 dB")
    # crescendo on one held note morphs continuously: the largest 100 ms level step (after the attack) may not
    # exceed the take's own steadiness at constant velocity (largest step at vel 64 / 110) + the crescendo's
    # slope (~0.6 dB per 100 ms) + 0.5 dB, i.e. the layer crossfades add no jumps
    def steps_db(y):
        m = to_mono(y.astype(np.float64))
        w = int(0.1 * SR)
        e = 20 * np.log10(np.sqrt((m[: len(m) // w * w].reshape(-1, w) ** 2).mean(1)) + 1e-12)[4:55]
        return np.abs(np.diff(e)), e

    for p in (29, 41, 53):
        y = inst.render([N(p, 0.0, 6.0, 127, "sustain", expr=[[0, 0.15], [5.5, 1.0], [6.0, 1.0]])], seed=3)
        st, e = steps_db(y)
        nat = max(float(steps_db(inst.render([N(p, 0.0, 6.0, v, "sustain")], seed=3))[0].max()) for v in (64, 110))
        jump = float(st.max())
        lim = nat + 0.6 + 0.5
        c0, c1 = spectral_centroid(y[int(0.4 * SR):int(1.4 * SR)]), spectral_centroid(y[int(4.5 * SR):int(5.5 * SR)])
        rep.check(f"crescendo {midi_to_name(p)} pp->ff: no level jumps", round(jump, 2), jump <= lim, f"<= {lim:.2f} dB",
                  f"constant-velocity steadiness {nat:.2f} dB; range {e.max() - e.min():.1f} dB, centroid {c0:.0f} -> {c1:.0f} Hz")

    # ---- band balance in the bass: real fundamental without low-mid mud ------------------------------------------------
    for p in (26, 33, 38, 45, 50):
        for v in (64, 110):
            y = inst.render([N(p, 0.0, 2.0, v, "sustain")], seed=5)
            seg = y[int(0.3 * SR): int(2.0 * SR)]
            rep.info(f"bands {midi_to_name(p)} v{v}: 30-80 / 80-150 / 150-400 / 400-1500 Hz (dB share)",
                     " / ".join(f"{band_db(seg, a, b):.1f}" for a, b in ((30, 80), (80, 150), (150, 400), (400, 1500))))

    # ---- clicks: legato junctions over many intervals, loop seams, marcato crossfade, repeated notes ------------------
    worst_leg = (0.0, "")
    for p, q in ((38, 41), (41, 38), (34, 46), (46, 34), (50, 52), (29, 33), (60, 65), (55, 50)):
        y = inst.render([N(p, 0.2, 0.8, 96, "legato"), N(q, 1.0, 0.8, 96, "legato")], seed=6)
        sc = click_score(y, 1.0)
        sc = max(sc, click_score(y, 1.03), click_score(y, 1.06))
        if sc > worst_leg[0]:
            worst_leg = (sc, f"{midi_to_name(p)}->{midi_to_name(q)}")
    rep.check("click legato junctions (8 intervals, worst)", round(worst_leg[0], 2), worst_leg[0] < 12.0, "< 12 dB", worst_leg[1])
    nclick = []
    for p in (26, 34, 39, 46, 50, 53, 58, 62):
        y = inst.render([N(p, 0.0, 12.0, 90, "sustain")], seed=7)
        seam = find_clicks(y[int(0.3 * SR): int(12.0 * SR)])
        if seam:
            nclick.append(f"{midi_to_name(p)}@{seam[0][0] + 0.3:.2f}s")
        m = to_mono(y.astype(np.float64))[int(0.5 * SR): int(11.5 * SR)]
        w = int(0.05 * SR)
        e = 20 * np.log10(np.sqrt((m[: len(m) // w * w].reshape(-1, w) ** 2).mean(1)) + 1e-12)
        dip = float(np.median(e) - e.min())
        rep.check(f"12 s {midi_to_name(p)}: loop seams, level dip", round(dip, 2), dip <= 6.0, "<= 6 dB under median")
    rep.check("12 s notes: isolated clicks (find_clicks)", len(nclick), not nclick, "0", ", ".join(nclick))
    y = inst.render([N(46, 0.0, 1.5, 110, "marcato")], seed=8)
    sc = max(click_score(y, t) for t in (0.075, 0.09, 0.11, 0.13, 0.145))
    rep.check("marcato attack crossfade: no click", round(sc, 2), sc < 12.0, "< 12 dB")
    seq = [N(38, 0.625 * k, 0.6, 100, "sustain") for k in range(8)]
    y = inst.render(seq, seed=9)
    cl = find_clicks(y)
    rep.check("repeated D2 quarters: no clicks", len(cl), not cl, "0")
    # repeated notes are not identical (alternating neighbouring roots + per-note variation)
    a = y[: int(0.6 * SR)].astype(np.float64)
    b = y[int(0.625 * SR): int(0.625 * SR) + len(a)].astype(np.float64)
    corr = float(np.sum(a * b) / np.sqrt(np.sum(a * a) * np.sum(b * b)))
    rep.check("repeated notes differ (waveform correlation)", round(corr, 3), corr < 0.9, "< 0.9")

    # ---- free note endings follow the recorded ones: time to -20 / -40 dB after note-off vs the median time
    # from the takes' own endings (player stops, Mid-mic room) measured from where they fall 3 dB
    import json as _json
    from core.paths import library
    from core.samples import load_sample

    def fall_times(m, i_start, ref):
        w = int(0.01 * SR)
        nf = len(m) // w
        e = 20 * np.log10(np.sqrt((m[: nf * w].reshape(nf, w) ** 2).mean(1)) + 1e-12)
        out = []
        for dd in (20, 40):
            k = np.nonzero(e[i_start:] < ref - dd)[0]
            out.append(k[0] * 0.01 if len(k) else np.nan)
        return out, e

    cal = _json.loads((HERE / "calibration.json").read_text(encoding="utf-8"))
    nat = []
    for z in cal["sustain"]:
        m = to_mono(load_sample(library("vsco2ce") / z["file"]).astype(np.float64))
        _, e = fall_times(m, 0, 0.0)
        i0 = int(z["sus_end"] / 0.01)
        ref = float(np.median(e[max(0, i0 - 60): i0 - 10]))
        k = np.nonzero(e[i0 - 60:] < ref - 3)[0]
        st = i0 - 60 + (k[0] if len(k) else 0)
        nat.append(fall_times(m, st, ref)[0])
    nat = np.nanmedian(np.array(nat), 0)
    for p in (29, 41, 58):
        y = inst.render([N(p, 0.0, 2.0, 90, "sustain")], seed=1)
        m = to_mono(y.astype(np.float64))
        _, e = fall_times(m, 0, 0.0)
        ref = float(np.median(e[140:195]))
        (t20, t40), _ = fall_times(m, 200, ref)
        ok = abs(t20 / nat[0] - 1) <= 0.4 and abs(t40 / nat[1] - 1) <= 0.4
        rep.check(f"release {midi_to_name(p)}: shape like the recorded endings", round(t20, 2), ok,
                  f"-20 dB at {nat[0]:.2f} s, -40 dB at {nat[1]:.2f} s (+-40%)", f"-40 dB at {t40:.2f} s")

    # ---- the fundamental is continuous across the low register (no weight hole below C#2) ---------------------
    h1 = {}
    for p in range(26, 42):
        y = inst.render([N(p, 0.0, 2.0, 96, "sustain")], seed=1)
        h1[p] = measure_f0(y, midi_to_hz(p), t0=0.12, t1=2.0)["fundamental_rel_db"]
    jump = max(abs(h1[p + 1] - h1[p]) for p in range(26, 41))
    rep.check("fundamental level continuous D1..F2 (max step between semitones)", round(jump, 2), jump <= 6.0, "<= 6 dB",
              "h1 rel. strongest: " + " ".join(f"{midi_to_name(p)} {h1[p]:+.0f}" for p in range(26, 42, 3)))

    # ---- staccato / marcato releases ------------------------------------------------------------------------------------
    for art in ("staccato", "marcato"):
        y = inst.render([N(46, 0.0, 0.3 if art == "staccato" else 1.0, 100, art)], seed=7)
        r = release_report(y, 0.3 if art == "staccato" else 1.0)
        rep.check(f"release {art}: tail reaches silence", round(r["end_level_dbfs"], 1), r["end_level_dbfs"] < -70, "end < -70 dBFS")
        rep.check(f"release {art}: no re-swell", round(r["max_rise_db"], 2), r["max_rise_db"] < 4.0, "rise < 4 dB")
    # staccato length follows the written duration (16th shorter than 8th)
    l16 = inst.render([N(46, 0.0, 0.156, 100, "staccato")], seed=1)
    l8 = inst.render([N(46, 0.0, 0.3125, 100, "staccato")], seed=1)

    def dur_above(y, thr=-30):
        e = 20 * np.log10(np.abs(to_mono(y.astype(np.float64))) + 1e-9)
        k = np.nonzero(e > e.max() + thr)[0]
        return (k[-1] - k[0]) / SR

    rep.check("staccato 16th shorter than 8th", round(dur_above(l16), 3), dur_above(l16) < dur_above(l8) - 0.05, "< 8th - 50 ms",
              f"8th {dur_above(l8):.3f} s")

    # ---- legato glide lands on pitch ------------------------------------------------------------------------------------
    y = inst.render([N(41, 0.0, 1.0, 96, "legato"), N(46, 1.0, 1.5, 96, "legato")], seed=1)
    m = measure_f0(y, midi_to_hz(46), t0=1.15, t1=2.4)
    rep.check("legato F2->Bb2: second note in tune", round(m["cents"], 2), abs(m["cents"]) <= 5.0, "|c|<=5")

    # ---- monophonic line: hair overlaps accepted, real chords rejected -----------------------------------------------------
    ok = not inst.problems([N(38, 0.0, 1.03, 90), N(41, 1.0, 1.0, 90)])
    rep.check("30 ms overlap accepted (humanised line)", ok, ok, "no problems")
    try:
        inst.render([N(38, 0.0, 1.5, 90), N(45, 1.0, 1.0, 90)])
        rep.check("500 ms overlap (two notes) rejected", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check("500 ms overlap (two notes) rejected", True, True, "PlayabilityError")

    # ---- exciter is band-limited (no aliasing): a pure tone yields only its harmonics -------------------------------------
    f0 = 523.25
    t = np.arange(int(1.0 * SR)) / SR
    x = np.stack([np.sin(2 * np.pi * f0 * t)] * 2, axis=1) * 0.3
    def inharmonic_db(sig):
        sp = np.abs(np.fft.rfft(to_mono(sig) * signal.windows.blackmanharris(len(sig)))) ** 2
        fr = np.fft.rfftfreq(len(sig), 1 / SR)
        harm = np.zeros(len(fr), dtype=bool)
        for k in range(1, int(24000 / f0) + 1):
            harm |= np.abs(fr - k * f0) < 8.0
        return float(10 * np.log10(sp[~harm & (fr > 30)].sum() / sp.sum()))

    inh = inharmonic_db(exciter(x, np.full(len(x), 1.0))[int(0.2 * SR):])
    floor = inharmonic_db(x[int(0.2 * SR):])
    rep.check("exciter: non-harmonic (aliased) energy, drive 1", round(inh, 1), inh < -80.0 and inh < floor + 1.0,
              "< -80 dB and within 1 dB of the clean sine", f"clean sine (analysis floor) {floor:.1f} dB")

    # ---- speed + headroom: 2 minutes of dense part-writing (eighth notes, all articulations, vel 50..126) ----------
    rng = np.random.default_rng(0)
    line = [38, 41, 45, 50, 46, 43, 41, 38, 33, 36, 38, 26, 29, 31, 34, 57, 62, 55]
    arts = ["sustain", "legato", "staccato", "marcato"]
    evs, tcur, k = [], 0.0, 0
    while tcur < 120.0:
        art = arts[(k // 6) % 4]
        evs.append(N(line[(k * 7) % len(line)], tcur, 0.3125 * (0.5 if art == "staccato" else 1.0),
                     int(rng.integers(50, 127)), art))
        tcur += 0.3125
        k += 1
    fresh = Tuba()
    t0 = time.time()
    y = fresh.render(evs, seed=3)
    dt = time.time() - t0
    rep.check("render 120 s dense line (cold instrument)", round(dt, 2), dt < 30.0, "< 30 s", f"{len(evs)} notes")
    rep.check("dense line: peak", round(peak_db(y), 2), peak_db(y) <= -3.0, "<= -3 dBFS")
    rep.check("dense line: safety guard never needed", fresh.guard_hits + inst.guard_hits, fresh.guard_hits + inst.guard_hits == 0, "0 notes")
    rep.info("total test time (s)", round(time.time() - t_start, 1))
    rep.finish(HERE / "test_results.json")


if __name__ == "__main__":
    main()
