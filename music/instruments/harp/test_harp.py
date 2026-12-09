"""Harp tests: the standard battery + harp-specific checks. Exits 1 on any failure.

    python music/instruments/harp/test_harp.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np
from scipy import signal

from core import SR, SEC_PER_BEAT
from core.analysis import (loudness_curve, lufs_momentary_max, measure_f0, peak_db, release_report, spectral_centroid,
                           true_peak_db)
from core.dsp import pan_stereo
from core.events import NoteEvent
from core.instrument import PlayabilityError
from core.testkit import Report, standard_battery
from core.theory import D_HARMONIC_MINOR, midi_to_hz, midi_to_name, scale_notes

from instrument import Harp


def env_db(y: np.ndarray, win: float = 0.01) -> np.ndarray:
    m = y.mean(axis=1) if y.ndim == 2 else y
    w = int(win * SR)
    nf = len(m) // w
    return 20 * np.log10(np.sqrt((m[: nf * w].reshape(nf, w) ** 2).mean(axis=1)) + 1e-12)


def time_to_drop(y: np.ndarray, drop_db: float) -> float:
    e = env_db(y)
    i = int(np.argmax(e))
    below = np.nonzero(e[i:] < e[i] - drop_db)[0]
    return float(below[0] * 0.01) if len(below) else float("inf")


def centroid(y: np.ndarray, t0: float, t1: float) -> float:
    return spectral_centroid(y[int(t0 * SR):int(t1 * SR)])


def partial_db(y: np.ndarray, f: float, t0: float = 0.1, t1: float = 1.0) -> float:
    m = y.mean(1)[int(t0 * SR):int(t1 * SR)]
    sp = np.abs(np.fft.rfft(m * np.hanning(len(m)), 1 << 18))
    fr = np.fft.rfftfreq(1 << 18, 1 / SR)
    lo, hi = np.searchsorted(fr, f * 0.98), np.searchsorted(fr, f * 1.02)
    return float(20 * np.log10(sp[lo:hi].max() + 1e-12))


def onsets_hf(y: np.ndarray) -> np.ndarray:
    """Pluck onsets from the HF (>3 kHz) energy flux, 1 ms frames: times of local flux maxima."""
    sos = signal.butter(4, 3000, "high", fs=SR, output="sos")
    h = signal.sosfilt(sos, y.mean(axis=1))
    w = int(0.001 * SR)
    nf = len(h) // w
    e = 10 * np.log10((h[: nf * w].reshape(nf, w) ** 2).mean(axis=1) + 1e-14)
    flux = np.maximum(e[3:] - e[:-3], 0.0)
    pk, _ = signal.find_peaks(flux, height=8.0, distance=20)
    return (pk + 3) * w / SR


def main() -> None:
    rep = Report("harp")
    h = Harp()

    # ---- the contract battery -----------------------------------------------------------------------
    # EXCEPTION (argued in README, 'Headroom'): the battery's max-polyphony check (8 notes at velocity 127 must
    # peak < -1 dBFS) cannot hold together with the -20 LUFS per-note reference for an 8-voice plucked
    # instrument (8 incoherent plucks at vel 127 sum to about -7 LUFS; a pluck's peak-to-loudness ratio is
    # 12..15 dB). It is skipped here and replaced by the explicit headroom checks below.
    # pitch: the default spectral method (plucked strings have no vibrato; it handles their inharmonicity)
    standard_battery(rep, h, pitched=["sustain", "staccato", "harmonic"], sustained=["sustain"], reference_art="sustain",
                     skip=("clipping",), pitch_method="spectral")

    # ---- headroom (replaces the battery's clipping block, see above) ---------------------------------------
    worst = max(peak_db(h.render([NoteEvent(p, 0.0, 1.5, 127, "sustain")], seed=4)) for p in range(24, 104, 5))
    rep.check("peak ff single note, every 5th semitone", round(worst, 2), worst <= -3.0, "<= -3 dBFS (contract)")
    mid = 64
    chord = [mid - 12, mid - 5, mid, mid + 4, mid + 7, mid + 12, mid + 16, mid + 19]
    evs = [NoteEvent(q, 0.0, 2.0, 127, "sustain") for q in chord]
    evs += [NoteEvent(q, 2.5 + 0.2 * k, 0.15, 127, "sustain") for k, q in enumerate(chord * 2)]
    y = h.render(evs, seed=4)
    tp, lm = true_peak_db(y), lufs_momentary_max(y)
    rep.check("8-note chord vel 127 (battery events): true peak", round(tp, 2), tp <= 9.0, "<= +9 dBTP (argued exception; float, no clipping)",
              f"LUFS-M {lm:.1f}")
    rep.check("8-note chord vel 127: peak-to-loudness", round(tp - lm, 2), tp - lm <= 16.0, "<= 16 dB (no coherent stacking)")
    y = h.render([NoteEvent(q, 0.0, 2.0, 96, "sustain") for q in (50, 57, 62, 65)], seed=4)
    rep.check("4-note chord vel 96: true peak", round(true_peak_db(y), 2), true_peak_db(y) < -1.0, "< -1 dBTP")

    # ---- loudness after the mixer's narrowing (pan -0.65, width 0.5): mono-compatibility across the range
    lo, hi = h.ranges["sustain"]
    vals = []
    for p in range(lo, hi + 1, 3):
        y = h.render([NoteEvent(p, 0.0, 2.0, 96, "sustain")], seed=2)
        vals.append(lufs_momentary_max(pan_stereo(y, -0.65, 0.5)))
    v = np.array(vals)
    rep.check("loudness spread after mixer narrowing (w 0.5)", round(float(v.max() - v.min()), 2), v.max() - v.min() <= 3.0, "<= 3 dB",
              f"min {v.min():.1f} max {v.max():.1f}")

    # ---- staccato / harmonic level consistency across their ranges (vel 96) ---------------------------
    for art, lim in (("staccato", 4.0), ("harmonic", 3.0)):
        a, b = h.ranges[art]
        vv = np.array([lufs_momentary_max(h.render([NoteEvent(p, 0.0, 1.0, 96, art)], seed=2)) for p in range(a, b + 1, 3)])
        rep.check(f"loudness spread {art}", round(float(vv.max() - vv.min()), 2), vv.max() - vv.min() <= lim, f"<= {lim} dB",
                  f"median {np.median(vv):.1f} LUFS")

    # ---- round robin: repeated notes are not identical, but even ----------------------------------------
    p = 62
    rr_ev = [NoteEvent(p, 0.3 * k, 0.25, 96, "sustain") for k in range(8)]
    y = h.render(rr_ev, seed=3)
    heads, lv = [], []
    for e in rr_ev:
        i0 = int(e.start * SR)
        heads.append(y[i0:i0 + int(0.04 * SR)].mean(axis=1))
        lv.append(float(loudness_curve(y[i0:i0 + int(0.1 * SR)], 0.1, 0.01)[1].max()))
    cors = [float(np.corrcoef(heads[k], heads[k + 1])[0, 1]) for k in range(len(heads) - 1)]
    rep.check("round robin: consecutive repeats differ", round(max(cors), 4), max(cors) < 0.995, "max corr < 0.995")
    rep.check("round robin: repeat loudness spread (K-weighted 100 ms)", round(float(max(lv) - min(lv)), 2), max(lv) - min(lv) <= 2.0, "<= 2 dB")

    # ---- re-plucked string chokes the previous vibration: fast repeats do not pile up --------------------
    rpt_ev = [NoteEvent(57, 0.12 * k, 0.5, 96, "sustain") for k in range(16)]
    rpt = h.render(rpt_ev, seed=4)
    free = np.zeros_like(rpt)          # counterfactual: every pluck rendered alone, so nothing chokes
    for k, e in enumerate(rpt_ev):
        yk = h.render([NoteEvent(57, 0.0, 0.5, 96, "sustain")], seed=40 + k)
        i0 = int(round(e.start * SR))
        n_ = min(len(yk), len(free) - i0)
        free[i0:i0 + n_] += yk[:n_]
    gain = lufs_momentary_max(free) - lufs_momentary_max(rpt)
    rep.check("fast repeated notes: re-pluck chokes the string", round(gain, 2), gain >= 2.5, ">= 2.5 dB below a free pile-up",
              f"one pluck {lufs_momentary_max(h.render([NoteEvent(57, 0.0, 2.0, 96)], seed=4)):.1f}, train {lufs_momentary_max(rpt):.1f} LUFS")

    # ---- fast run (32nd notes, 'glissando'): timing evenness, headroom, speed -----------------------------
    sc = scale_notes(50, 86, D_HARMONIC_MINOR)
    seq = sc + sc[-2::-1]
    dt = SEC_PER_BEAT / 8
    run = [NoteEvent(q, 0.2 + k * dt, 0.55, 90, "sustain") for k, q in enumerate(seq)]
    t0 = time.time()
    y = h.render(run, seed=5)
    el_run = time.time() - t0
    # (a) timing: every run pitch alone (2 seeds = different takes); onset from the HF flux vs written start
    errs, l100 = [], []
    for q in sorted(set(seq)):
        for sd in (1, 2):
            yi = h.render([NoteEvent(q, 0.2, 0.55, 90, "sustain")], seed=sd)
            di = onsets_hf(yi)
            if len(di):
                errs.append((di[np.argmin(np.abs(di - 0.2))] - 0.2) * 1000)
            l100.append(float(loudness_curve(yi[int(0.2 * SR):], 0.1, 0.005)[1].max()))
    errs = np.array(errs)
    rep.check("fast run notes: onset timing scatter (std)", round(float(errs.std()), 2), errs.std() <= 2.0, "<= 2 ms",
              f"mean {errs.mean():+.2f} ms, worst {np.abs(errs).max():.1f} ms (the HF transient leads the main rise)")
    rep.check("fast run notes: worst onset error", round(float(np.abs(errs).max()), 2), np.abs(errs).max() <= 8.0, "<= 8 ms")
    l100 = np.array(l100).reshape(-1, 2).mean(axis=1)
    # evenness = no jumps between neighbouring strings and no zig-zag around the (smooth) register trend; the
    # 400 ms loudness is flat over the range, so peaky top strings carry ~2..3 dB more attack than the bass
    step = float(np.abs(np.diff(l100)).max())
    xs = np.arange(len(l100))
    dev = float((l100 - np.polyval(np.polyfit(xs, l100, 1), xs)).std())
    rep.check("fast run notes: attack loudness step between neighbours", round(step, 2), step <= 1.5, "<= 1.5 dB (100 ms window)",
              f"range over 3 octaves {l100.max() - l100.min():.2f} dB")
    rep.check("fast run notes: attack loudness deviation from register trend", round(dev, 2), dev <= 1.0, "std <= 1 dB")
    # (b) in context: each pluck still stands out of the ringing strings (HF energy after vs before the onset)
    sos = signal.butter(4, 3000, "high", fs=SR, output="sos")
    hf = signal.sosfilt(sos, y.mean(axis=1)) ** 2
    prom = []
    for e in run:
        i = int(e.start * SR)
        a_ = hf[i - int(0.001 * SR): i + int(0.02 * SR)].mean()
        b_ = hf[i - int(0.021 * SR): i - int(0.001 * SR)].mean()
        prom.append(10 * np.log10((a_ + 1e-20) / (b_ + 1e-20)))
    prom = np.array(prom)
    # descending, a lower string's attack is partly masked by the brighter tail of the string just above it
    rep.check("fast run in context: median pluck HF rise", round(float(np.median(prom)), 2), np.median(prom) >= 3.0, ">= 3 dB",
              f"min {prom.min():.1f} dB")
    rep.check("fast run in context: plucks that stand out", round(float((prom >= 1.0).mean()), 3), (prom >= 1.0).mean() >= 0.85,
              ">= 85 % rise >= 1 dB")
    rep.check("fast run: true peak", round(true_peak_db(y), 2), true_peak_db(y) < 0.0, "< 0 dBTP", f"LUFS-M {lufs_momentary_max(y):.1f}")
    rep.info("fast run render time (s)", round(el_run, 2))

    # ---- long resonant low strings, short top strings ------------------------------------------------------
    y = h.render([NoteEvent(36, 0.0, 12.0, 96, "sustain")], seed=6)
    t30 = time_to_drop(y, 30)
    rep.check("C2 left to ring: time to -30 dB", round(t30, 2), t30 >= 4.0, ">= 4 s")
    y = h.render([NoteEvent(24, 0.0, 12.0, 96, "sustain")], seed=6)
    t30 = time_to_drop(y, 30)
    rep.check("C1 left to ring: time to -30 dB", round(t30, 2), t30 >= 4.0, ">= 4 s")
    y = h.render([NoteEvent(96, 0.0, 6.0, 96, "sustain")], seed=6)
    t30 = time_to_drop(y, 30)
    rep.check("C7 left to ring: time to -30 dB", round(t30, 2), t30 <= 1.5, "<= 1.5 s")

    y = h.render([NoteEvent(24, 0.0, 30.0, 96, "sustain")], seed=6)
    rest = float(np.abs(y[int(26.0 * SR):]).max())
    rep.check("C1 held 30 s (past the recording): clean silence at the end", rest, rest < 1e-6, "|x| < 1e-6 after 26 s",
              f"ring heard for {np.nonzero(np.abs(y.mean(1)) > 1e-5)[0][-1] / SR:.1f} s")

    # ---- damping: duration = when the hand stops the string ------------------------------------------------
    for p in (24, 36, 48, 84):
        y = h.render([NoteEvent(p, 0.0, 1.0, 100, "sustain")], seed=7)
        r = release_report(y, 1.0)        # core 50 ms windows (no low-note ripple)
        rep.check(f"damping {midi_to_name(p)}: drop 0.5 s after note-off", round(r["drop_0_5s_db"], 1), r["drop_0_5s_db"] >= 40.0, ">= 40 dB")
        rep.check(f"damping {midi_to_name(p)}: no re-swell", round(r["max_rise_db"], 2), r["max_rise_db"] < 4.0, "rise < 4 dB",
                  f"t60 {r['t60_s']} s, end {r['end_level_dbfs']:.0f} dBFS")

    # ---- the palm stops the upper partials first: the tone darkens while it is damped ------------------------
    def cen(y, a, b):
        seg = y[int(a * SR):int(b * SR)].mean(1)
        sp = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2
        fr = np.fft.rfftfreq(len(seg), 1 / SR)
        return float((fr * sp).sum() / (sp.sum() + 1e-30))
    for p in (45, 62):
        r = np.mean([cen(y_, 1.07, 1.11) / cen(y_, 0.94, 0.98)
                     for y_ in (h.render([NoteEvent(p, 0.0, 1.0, 96)], seed=sd) for sd in (1, 2, 3))])
        rep.check(f"damping darkens {midi_to_name(p)}: centroid 70-110 ms after note-off / before", round(float(r), 3), r <= 0.88, "<= 0.88")

    # ---- soft takes ring as long as loud ones (tail splice) ------------------------------------------------
    def t45(y):
        m = y.mean(1); w = 12000; nf = len(m) // w
        e = 20 * np.log10(np.sqrt((m[: nf * w].reshape(nf, w) ** 2).mean(1)) + 1e-12)
        i = int(np.argmax(e)); b = np.nonzero(e[i:] < e[i] - 45)[0]
        return b[0] * 0.25 if len(b) else len(e) * 0.25
    rats = []
    for z in h.zones:
        if not z.splice:
            continue
        sib = next(q for q in h.zones if q.zid == z.splice[0])
        a = t45(h.render([NoteEvent(z.nominal, 0.0, 25.0, 64, params={"_zone": z.zid})], seed=1))
        b = t45(h.render([NoteEvent(z.nominal, 0.0, 25.0, 64, params={"_zone": sib.zid})], seed=1))
        rats.append(a / b)
    rep.check("soft takes ring as long as loud ones (worst ratio of ring times)", round(float(min(rats)), 2), min(rats) >= 0.7,
              ">= 0.7", f"{len(rats)} spliced takes, median {np.median(rats):.2f}")

    # ---- etouffe: short and darker -------------------------------------------------------------------------
    ys = h.render([NoteEvent(50, 0.0, 1.0, 96, "sustain")], seed=8)
    ye = h.render([NoteEvent(50, 0.0, 1.0, 96, "staccato")], seed=8)
    t40 = time_to_drop(ye, 40)
    rep.check("etouffe D3: time to -40 dB", round(t40, 3), t40 <= 0.35, "<= 0.35 s")
    ce, cs = centroid(ye, 0.0, 0.12), centroid(ys, 0.0, 0.12)
    rep.check("etouffe darker than sustain (centroid ratio)", round(ce / cs, 3), ce / cs <= 0.9, "<= 0.9")

    sos = signal.butter(4, 3000, "high", fs=SR, output="sos")
    # ---- harmonic: pure and softly attacked --------------------------------------------------------------
    p = 72
    yh = h.render([NoteEvent(p, 0.0, 2.0, 96, "harmonic")], seed=9)
    ysu = h.render([NoteEvent(p, 0.0, 2.0, 96, "sustain")], seed=9)
    f0 = midi_to_hz(p)
    h2 = partial_db(yh, 2 * f0) - partial_db(yh, f0)
    h2s = partial_db(ysu, 2 * f0) - partial_db(ysu, f0)
    rep.check("harmonic C5: 2nd partial below fundamental", round(h2, 1), h2 <= -15.0, "<= -15 dB", f"sustain pluck: {h2s:.1f} dB")

    def attack_hf_db(y):
        i0 = int(np.argmax(np.abs(y.mean(1)) > 0.05 * np.abs(y.mean(1)).max()))
        seg = y[max(0, i0 - int(0.002 * SR)): i0 + int(0.03 * SR)].mean(1)
        return 10 * np.log10(np.mean(signal.sosfilt(sos, seg) ** 2) / np.mean(seg ** 2) + 1e-20)
    ah, ap_ = attack_hf_db(yh), attack_hf_db(ysu)
    rep.check("harmonic onset softer than a pluck (HF share of the first 30 ms)", round(ah - ap_, 1), ah <= ap_ - 15.0, "<= pluck - 15 dB",
              f"harmonic {ah:.1f} dB, pluck {ap_:.1f} dB")

    # ---- dynamics change timbre ---------------------------------------------------------------------------
    for p in (43, 62, 79):
        c = [centroid(h.render([NoteEvent(p, 0.0, 1.0, v, "sustain")], seed=10), 0.0, 0.3) for v in (30, 64, 96, 120)]
        ok = c[3] / c[0] >= 1.15 and all(np.diff(c) > -0.03 * c[0])
        rep.check(f"timbre vs velocity {midi_to_name(p)}: centroid v120/v30", round(c[3] / c[0], 3), ok, ">= 1.15, ~monotone",
                  " / ".join(f"{x:.0f}" for x in c) + " Hz")

    # ---- playability -------------------------------------------------------------------------------------------
    def rejected(evs):
        try:
            h.render(evs)
            return False
        except PlayabilityError:
            return True
    rep.check("9 simultaneous notes rejected", rejected([NoteEvent(48 + 2 * k, 0.0, 1.0, 90) for k in range(9)]), True)
    rep.check("8 simultaneous notes accepted", not rejected([NoteEvent(48 + 2 * k, 0.0, 1.0, 90) for k in range(8)]), True)
    rep.check("etouffe above C6 rejected", rejected([NoteEvent(90, 0.0, 0.5, 90, "staccato")]), True)
    rep.check("harmonic below G3 rejected", rejected([NoteEvent(50, 0.0, 0.5, 90, "harmonic")]), True)
    rep.check("unknown articulation rejected", rejected([NoteEvent(60, 0.0, 0.5, 90, "tremolo")]), True)

    # ---- speed: 2 minutes of dense part-writing ------------------------------------------------------------------
    rng = np.random.default_rng(0)
    evs = []
    chords = [[38, 45, 50, 53, 57, 62, 65, 69], [43, 50, 55, 58, 62, 67, 70, 74], [45, 52, 57, 61, 64, 69, 73, 76]]
    t = 0.0
    k = 0
    while t < 120.0:
        ch = chords[(k // 16) % 3]
        evs.append(NoteEvent(ch[k % 8], t, SEC_PER_BEAT * 2 - 0.01, float(70 + rng.integers(0, 30)), "sustain"))
        t += SEC_PER_BEAT / 4
        k += 1
    h2_ = Harp()     # cold caches: honest timing
    t0 = time.time()
    y = h2_.render(evs, seed=0)
    el = time.time() - t0
    rep.check("render 2 min of 16th-note arpeggios (cold)", round(el, 2), el < 30.0, "< 30 s", f"{len(evs)} notes")
    rep.check("arpeggios: true peak", round(true_peak_db(y), 2), true_peak_db(y) < -1.0, "< -1 dBTP")
    rep.info("arpeggios: LUFS momentary max", round(lufs_momentary_max(y), 2))

    rep.finish(Path(__file__).parent / "test_results.json")


if __name__ == "__main__":
    main()
