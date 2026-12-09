"""Tests for the procedural choir. Plain script: exits 1 on any failure, writes test_results.json.

    python music/instruments/choir/test_choir.py

1. core.testkit.standard_battery, complete (pitch, loudness calibration and spread, dynamics, headroom, DC,
   clicks, release, determinism, playability), with pitch_method="yin": the mean pitch through the vibrato
   from a YIN track. (The default spectral-peak method is invalid for a vibrato ensemble: the peak lands on
   a vibrato sideband or one detuned singer, measured up to 35 cents off with every f0 trajectory in tune.)
   Extra release checks: three pitches per articulation, the ensemble on a 50 ms envelope and ONE singer on
   a 10 ms envelope (the 10 ms envelope of 8 unison singers carries +-4 dB of choral beating).
2. Pitch, measured two more ways, both +-5 cents at every 5th semitone of every articulation:
   a. ensemble (8 singers) without vibrato: power-weighted mean frequency of harmonics 1..3;
   b. one singer with full vibrato, drift and jitter: time-mean of the instantaneous f0 (Hilbert phase of
      the band-passed fundamental) = the mean pitch through the vibrato.
3. Choir-specific: vibrato rate/depth/onset, spectral tilt and singer's formant vs dynamic, breathiness
   (HNR) vs dynamic, formant positions (LPC) per part and vowel, hum darker than "ah", stereo width
   (inter-channel correlation), legato (no re-attack, glide time), vowel morph without clicks, part ranges
   enforced, no aliasing, no clicks in a long passage, seeds give different (not robotic) repetitions,
   render speed.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402

from core import SR  # noqa: E402
from core.analysis import (click_score, find_clicks, lufs_momentary_max, measure_f0,  # noqa: E402
                           release_report, spectral_centroid)
from core.events import NoteEvent  # noqa: E402
from core.instrument import PlayabilityError  # noqa: E402
from core.testkit import Report, standard_battery  # noqa: E402
from core.theory import midi_to_hz, midi_to_name  # noqa: E402

import choir_analysis as CA  # noqa: E402
from choir_data import FORMANTS, PARTS  # noqa: E402
from instrument import Choir  # noqa: E402

ARTS = ["aah", "ooh", "mmm", "legato"]


def probes(lo, hi, step=5):
    ps = list(range(int(lo), int(hi) + 1, step))
    if ps[-1] != hi:
        ps.append(int(hi))
    return ps


def main():
    rep = Report("choir")
    inst = Choir()

    # ---- 1. contract battery ---------------------------------------------------------------------------
    standard_battery(rep, inst, pitched=ARTS, sustained=ARTS, reference_art="aah", pitch_method="yin")
    solo = Choir(singers=1)
    for art in ARTS:
        lo, hi = inst.ranges[art]
        p = int(np.clip(int(round((40 + 83) / 2)), lo, hi))
        worst50 = worst_solo = 0.0
        end = -999.0
        for k, pp in enumerate((p - 10, p, p + 7)):
            y = inst.render([NoteEvent(pp, 0.0, 1.0, 100, art)], seed=7 + k)
            r = release_report(y, 1.0)
            end = max(end, r["end_level_dbfs"])
            worst50 = max(worst50, r["max_rise_db"], CA.release_rise_db(y, 1.0))
            y1 = solo.render([NoteEvent(pp, 0.0, 1.0, 100, art)], seed=7 + k)
            worst_solo = max(worst_solo, release_report(y1, 1.0, win=0.01)["max_rise_db"])
        rep.check(f"release {art} x3 pitches: tail reaches silence", round(end, 1), end < -70, "end < -70 dBFS")
        rep.check(f"release {art} x3 pitches: no re-swell (ensemble)", round(worst50, 2), worst50 < 4.0, "rise < 4 dB",
                  "core.release_report (50 ms) and choir_analysis.release_rise_db")
        rep.check(f"release {art} x3 pitches: no re-swell (one singer, 10 ms)", round(worst_solo, 2), worst_solo < 4.0, "rise < 4 dB")

    # ---- 2. pitch --------------------------------------------------------------------------------------
    novib = Choir(vibrato=0)
    worst_a = worst_b = worst_info = 0.0
    worst_core = 0.0
    for art in ARTS:
        lo, hi = inst.ranges[art]
        for p in probes(lo, hi):
            f = midi_to_hz(p)
            y = novib.render([NoteEvent(p, 0.0, 2.0, 96, art)], seed=1)
            ca = CA.mean_pitch(y, f, 0.15, 2.0)
            worst_a = max(worst_a, abs(ca))
            rep.check(f"pitch ensemble {art} {midi_to_name(p)}", round(ca, 2), abs(ca) <= 5.0, "|c|<=5", "no vibrato, 8 singers")
            y1 = solo.render([NoteEvent(p, 0.0, 2.0, 96, art)], seed=1)
            t, c, _ = CA.f0_track(y1, f)
            sel = (t > 0.15) & (t < 2.0)
            cb = float(np.mean(c[sel]))
            worst_b = max(worst_b, abs(cb))
            rep.check(f"pitch vibrato mean {art} {midi_to_name(p)}", round(cb, 2), abs(cb) <= 5.0, "|c|<=5", "1 singer, full vibrato")
            if art == "aah":
                yv = inst.render([NoteEvent(p, 0.0, 2.0, 96, art)], seed=1)
                worst_info = max(worst_info, abs(CA.mean_pitch(yv, f, 0.15, 2.0)))
                worst_core = max(worst_core, abs(measure_f0(yv, f, 0.12, 2.0)["cents"]))
    rep.info("pitch worst |cents| ensemble (no vibrato)", round(worst_a, 2))
    rep.info("pitch worst |cents| vibrato time-mean (1 singer)", round(worst_b, 2))
    rep.info("pitch worst |cents| full ensemble, power centroid", round(worst_info, 2),
             "biased by formant-induced AM of the vibrato: perceptual pitch follows the time-mean")
    rep.info("pitch worst |cents| core.measure_f0 (FFT peak)", round(worst_core, 2), "invalid for vibrato ensembles")

    # ---- 3. vibrato (single singer: rate, depth, delayed onset) -------------------------------------
    rates, depths = [], []
    for k, (part, p) in enumerate((("B", 48), ("T", 57), ("A", 64), ("S", 72), ("S", 79))):
        y = solo.render([NoteEvent(p, 0.0, 3.0, 96, "aah", params={"part": part})], seed=20 + k)
        t, c, _ = CA.f0_track(y, midi_to_hz(p))
        v = CA.vibrato(t, c, 1.2, 2.9)
        early = CA.vibrato(t, c, 0.05, 0.3)["depth_cents"]
        rates.append(v["rate_hz"])
        depths.append(v["depth_cents"])
        rep.check(f"vibrato rate {part} {midi_to_name(p)}", round(v["rate_hz"], 2), 4.5 <= v["rate_hz"] <= 6.5, "4.5..6.5 Hz")
        rep.check(f"vibrato depth {part} {midi_to_name(p)}", round(v["depth_cents"], 1), 15 <= v["depth_cents"] <= 60, "15..60 cents peak")
        rep.check(f"vibrato delayed onset {part}", round(early, 1), early < 0.6 * v["depth_cents"], "first 0.3 s < 60% of steady depth")
    ye = inst.render([NoteEvent(57, 0.0, 3.0, 96, "aah")], seed=5)
    t, c, _ = CA.f0_track(ye, midi_to_hz(57))
    rep.info("vibrato depth ensemble (cents, H1 track)", round(CA.vibrato(t, c, 1.2, 2.9)["depth_cents"], 1),
             "8 singers with independent vibrato average out")

    # ---- 4. timbre vs dynamic: alpha ratio, singer's formant, HNR --------------------------------------
    for part, p in (("T", 55), ("A", 64)):
        ys = inst.render([NoteEvent(p, 0.0, 2.5, 30, "aah", params={"part": part})], seed=8)
        yl = inst.render([NoteEvent(p, 0.0, 2.5, 120, "aah", params={"part": part})], seed=8)
        a_s, a_l = CA.alpha_ratio(ys[24000:]), CA.alpha_ratio(yl[24000:])
        rep.check(f"brightness ff-pp alpha ratio {part}", round(a_l - a_s, 1), a_l - a_s >= 8.0, ">= 8 dB",
                  f"pp {a_s:.1f} / ff {a_l:.1f}")
        sf_s, sf_l = CA.singer_formant_db(ys[24000:]), CA.singer_formant_db(yl[24000:])
        rep.check(f"singer's formant grows with dynamic {part}", round(sf_l - sf_s, 1), sf_l - sf_s >= 5.0, ">= 5 dB",
                  f"pp {sf_s:.1f} / ff {sf_l:.1f} dB re LTAS max")
    # breathiness is heard where the noise competes: 2-5 kHz (below, the strong low partials dominate)
    clean = Choir(singers=1, variation=0, vibrato=0)
    h, hf = {}, {}
    for vel in (30, 120):
        y = clean.render([NoteEvent(57, 0.0, 2.0, vel, "aah", params={"part": "T"})], seed=9)
        h[vel] = CA.hnr_db(y, midi_to_hz(57), fmin=2000.0, fmax=5000.0)
        hf[vel] = CA.hnr_db(y, midi_to_hz(57))
    rep.check("breathier when soft: HNR 2-5 kHz ff - pp", round(h[120] - h[30], 1), h[120] - h[30] >= 10.0, ">= 10 dB",
              f"pp {h[30]:.1f} / ff {h[120]:.1f} dB")
    rep.check("HNR 2-5 kHz pp (breathy)", round(h[30], 1), h[30] <= 10.0, "<= 10 dB")
    rep.check("HNR 2-5 kHz ff (clear)", round(h[120], 1), h[120] >= 15.0, ">= 15 dB")
    rep.info("HNR full band (to 5 kHz) pp / ff", f"{hf[30]:.1f} / {hf[120]:.1f}")

    # ---- 5. formants F1, F2 (LPC, 6 kHz band, on a noise-excited render: the same filters, no harmonic bias)
    noise = Choir(vibrato=0, voiced=0.0, breath=6.0)
    for part, p in (("B", 45), ("T", 52), ("A", 57), ("S", 60)):
        for vow in ("a", "u"):
            y = noise.render([NoteEvent(p, 0.0, 2.5, 96, "aah", params={"part": part, "vowel": vow})], seed=10)
            fm = CA.lpc_formants(y, 0.3, 2.4, fs=6000, order=10, nmax=2, preemph=0.5)
            tgt = FORMANTS[part][vow][0]
            # designed F1: the jaw opens a little with the dynamic; F1 is tuned just above f0 when f0 is high
            f1t = ((tgt[0] * (0.96 + 0.07 * 96 / 127)) ** 4 + (1.12 * midi_to_hz(p)) ** 4) ** 0.25
            e1 = fm[0][0] / f1t - 1 if fm else 9
            e2 = fm[1][0] / tgt[1] - 1 if fm else 9
            rep.check(f"formant F1 {part} '{vow}'", round(fm[0][0] if fm else 0, 0), abs(e1) <= 0.12, f"{f1t:.0f} +-12%")
            rep.check(f"formant F2 {part} '{vow}'", round(fm[1][0] if fm else 0, 0), abs(e2) <= 0.12, f"{tgt[1]:.0f} +-12%")

    # ---- 6. hum is dark; ooh darker than aah ------------------------------------------------------------
    for p in (50, 62, 72):
        ca = spectral_centroid(inst.render([NoteEvent(p, 0.0, 2.0, 80, "aah")], seed=12))
        co = spectral_centroid(inst.render([NoteEvent(p, 0.0, 2.0, 80, "ooh")], seed=12))
        cm = spectral_centroid(inst.render([NoteEvent(p, 0.0, 2.0, 80, "mmm")], seed=12))
        rep.check(f"vowel colour centroid mmm < ooh < aah {midi_to_name(p)}", round(cm, 0), cm < co < ca, "Hz",
                  f"mmm {cm:.0f} / ooh {co:.0f} / aah {ca:.0f}")

    # ---- 7. stereo: a choir is wide, but mono-compatible -------------------------------------------------
    chord = [NoteEvent(p, 0.0, 3.0, 90, "aah") for p in (45, 57, 62, 69)]
    y = inst.render(chord, seed=13)
    ic = CA.icc(y[24000:144000])
    rep.check("inter-channel correlation (SATB chord)", round(ic["full"], 2), 0.15 <= ic["full"] <= 0.85, "0.15..0.85",
              " ".join(f"{k}:{v:.2f}" for k, v in ic.items() if k != "full"))
    L, R = y[24000:144000, 0], y[24000:144000, 1]
    mono_loss = 10 * np.log10(np.mean((0.5 * (L + R)) ** 2) / (0.5 * (np.mean(L ** 2) + np.mean(R ** 2))))
    rep.check("mono fold-down loss", round(mono_loss, 2), mono_loss > -4.0, "> -4 dB")

    # ---- 8. legato: no re-attack, glide time ------------------------------------------------------------
    seq = [NoteEvent(57, 0.3, 1.2, 90, "legato"), NoteEvent(62, 1.5, 1.2, 90, "legato")]
    dips = []
    for sd in range(14, 18):   # mean of 4 renders: a single render also carries the choral beating
        m = inst.render(seq, seed=sd).mean(axis=1)
        w = int(0.05 * SR)     # 50 ms: the 10 ms envelope carries the choral beating (+-4 dB) of the sustain
        env = 20 * np.log10(np.sqrt(np.convolve(m ** 2, np.ones(w) / w, "same")) + 1e-12)
        j = int(1.5 * SR)
        around = np.median(np.concatenate([env[j - int(0.4 * SR):j - int(0.15 * SR)], env[j + int(0.15 * SR):j + int(0.4 * SR)]]))
        dips.append(around - env[j - int(0.08 * SR):j + int(0.08 * SR)].min())
    dip = float(np.mean(dips))
    rep.check("legato: no re-attack (mean level dip at junction)", round(dip, 2), dip < 4.0, "< 4 dB",
              f"max of 4 renders {max(dips):.1f} dB (a sung slur dips a little as partials leave the formants)")
    yg = Choir(vibrato=0).render(seq, seed=14)
    t, c, _ = CA.f0_track(yg, midi_to_hz(57), harmonic=1)
    t2, c2, _ = CA.f0_track(yg, midi_to_hz(62), harmonic=1)
    # glide: time from 10% to 90% of the 5-semitone step, on whichever band-pass sees the current note
    track = np.where(t < 1.5, c, c2 + 500.0)
    sel = (t > 1.2) & (t < 1.8)
    tt, cc = t[sel], np.convolve(track[sel], np.ones(5) / 5, "same")
    try:
        t10 = tt[np.nonzero(cc > 50)[0][0]]
        t90 = tt[np.nonzero(cc > 450)[0][0]]
        glide = (t90 - t10) * 1000
    except IndexError:
        glide = -1
    rep.check("legato glide time 10-90 %", round(glide, 0), 30 <= glide <= 160, "30..160 ms")
    for name, evs in (("aah->ooh slur", [NoteEvent(60, 0.2, 1.0, 90, "aah", params={"legato": True}),
                                         NoteEvent(62, 1.2, 1.0, 90, "ooh", params={"legato": True})]),
                      ("vowel morph o->a", [NoteEvent(60, 0.2, 2.0, 90, "aah", params={"vowel": [[0, "o"], [0.8, "o"], [1.2, "a"]]})])):
        y = inst.render(evs, seed=15)
        sc = max(click_score(y, t) for t in (1.0, 1.1, 1.2, 1.3))
        rep.check(f"no click in {name}", round(sc, 2), sc < 12.0, "< 12 dB")

    # ---- 9. ranges enforced ---------------------------------------------------------------------------
    for desc, ev in (("bass above E4", NoteEvent(66, 0, 1, 90, "aah", params={"part": "B"})),
                     ("soprano below C4", NoteEvent(57, 0, 1, 90, "aah", params={"part": "S"})),
                     ("hum above G5", NoteEvent(81, 0, 1, 90, "mmm")),
                     ("unknown vowel", NoteEvent(60, 0, 1, 90, "aah", params={"vowel": "x"})),
                     ("below E2", NoteEvent(39, 0, 1, 90, "ooh"))):
        try:
            inst.render([ev])
            rep.check(f"rejected: {desc}", False, False, "PlayabilityError")
        except PlayabilityError:
            rep.check(f"rejected: {desc}", True, True, "PlayabilityError")
    nine = [NoteEvent(48 + 3 * k, 0, 1, 90, "aah") for k in range(9)]
    try:
        inst.render(nine)
        rep.check("rejected: 9 simultaneous notes", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check("rejected: 9 simultaneous notes", True, True, "PlayabilityError")

    # ---- 10. aliasing: highest soprano ff, harmonic vs. inharmonic energy above 5 kHz ------------------
    y = Choir(singers=1, variation=0, vibrato=0, breath=0).render([NoteEvent(83, 0, 2.0, 127, "aah")], seed=16)
    f0 = midi_to_hz(83)
    seg = y[24000:96000].mean(axis=1)
    P = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2
    fr = np.fft.rfftfreq(len(seg), 1 / SR)
    band = fr > 5000
    k = fr[band] / f0
    harm = np.abs(k - np.round(k)) < 0.03
    ratio = 10 * np.log10(P[band][harm].sum() / (P[band][~harm].sum() + 1e-30))
    rep.check("no aliasing: harmonic/inharmonic energy > 5 kHz (B5 ff)", round(ratio, 1), ratio > 40.0, "> 40 dB")
    above = 10 * np.log10(P[fr > 20000].sum() / P.sum())
    rep.check("energy above 20 kHz (B5 ff)", round(above, 1), above < -90.0, "< -90 dB")

    # ---- 11. long passage: no clicks; not robotic; speed --------------------------------------------
    rng = np.random.default_rng(3)
    evs = []
    lines = {"S": 72, "A": 65, "T": 57, "B": 48}
    for part, base in lines.items():
        t = 0.0
        p = base
        while t < 30.0:
            d = float(rng.choice([0.625, 1.25, 2.5]))
            leg = bool(rng.random() < 0.6)
            lo, hi, _ = PARTS[part]
            p = int(np.clip(p + rng.integers(-3, 4), lo + 2, hi - 2))
            art = str(rng.choice(["aah", "ooh"])) if not leg else "legato"
            evs.append(NoteEvent(p, t, d, float(rng.integers(50, 115)), art, params={"part": part}))
            t += d
        # a divisi line on top of every part (8 voices)
        evs.append(NoteEvent(base + 4, 0.0, 30.0, 70, "ooh", params={"part": part},
                             expr=[[0, 0.4], [15, 1.0], [30, 0.5]]))
    t0 = time.time()
    y = inst.render(evs, seed=17)
    dt = time.time() - t0
    rep.check("render speed: 30 s of 8-voice writing", round(dt, 2), dt < 22.5, "< 22.5 s (2 min < 90 s)")
    cl = find_clicks(y)
    rep.check("no clicks in a 30 s 8-voice passage", len(cl), len(cl) == 0, "0", str(cl[:3]))
    pk = 20 * np.log10(np.abs(y).max())
    rep.info("30 s passage peak dBFS", round(pk, 2))
    a = inst.render([NoteEvent(60, 0.0, 1.5, 90, "aah"), NoteEvent(60, 2.0, 1.5, 90, "aah")], seed=18)
    s1, s2 = a[int(0.2 * SR):int(1.4 * SR), 0], a[int(2.2 * SR):int(3.4 * SR), 0]
    corr = float(np.sum(s1 * s2) / np.sqrt(np.sum(s1 ** 2) * np.sum(s2 ** 2)))
    rep.check("repeated note is not a copy (correlation)", round(corr, 3), abs(corr) < 0.5, "|r| < 0.5")
    la, lb = lufs_momentary_max(a[:int(1.9 * SR)]), lufs_momentary_max(a[int(1.9 * SR):])
    rep.check("repeated note level consistent", round(abs(la - lb), 2), abs(la - lb) < 2.0, "< 2 dB")

    rep.finish(HERE / "test_results.json")


if __name__ == "__main__":
    main()
