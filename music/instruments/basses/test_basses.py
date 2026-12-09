"""Tests for the contrabass section. Run from the repo root:  python music/instruments/basses/test_basses.py
Exits 1 on any failure; writes test_results.json next to this file."""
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
from core.analysis import (band_balance, find_clicks, lufs_momentary_max, measure_f0, peak_db, release_report,
                           spectral_centroid)
from core.events import NoteEvent
from core.instrument import PlayabilityError
from core.testkit import Report, standard_battery
from core.theory import midi_to_hz, midi_to_name

from basses_calib import estimate_f0
from instrument import Basses

SHORT = ("staccato", "pizzicato")


def env_db(y: np.ndarray, win: float = 0.1) -> np.ndarray:
    m = y.mean(axis=1).astype(np.float64)
    w = int(win * SR)
    nf = len(m) // w
    return 10 * np.log10((m[: nf * w].reshape(nf, w) ** 2).mean(axis=1) + 1e-20)


def hf_ratio_db(y: np.ndarray, t0: float, t1: float) -> float:
    """Brightness: energy above 1 kHz (upper partials, bow noise) relative to the total."""
    m = y[int(t0 * SR):int(t1 * SR)].mean(axis=1)
    f, p = signal.welch(m, SR, nperseg=8192)
    return float(10 * np.log10(p[f >= 1000].sum() / p.sum()))


def main():
    rep = Report("basses")
    inst = Basses()

    # ---- the contract battery. Pitch of staccato / pizzicato is checked below with the harmonic method
    #      (README "Pitch of free vibration"): their fundamental partial is pulled by the body resonance.
    standard_battery(rep, inst, pitched=["sustain", "legato", "tremolo"])

    # ---- pitch through vibrato: core YIN (mean pitch of the track), the third method for bowed notes
    worst_y = 0.0
    for art in ("sustain", "tremolo"):
        lo, hi = inst.ranges[art]
        for p in list(range(lo, hi + 1, 5)) + ([hi] if (hi - lo) % 5 else []):
            y = inst.render([NoteEvent(p, 0.0, 2.0, 96, art)], seed=1)
            c = measure_f0(y, midi_to_hz(p), t0=0.12, t1=2.0, method="yin")["cents"]
            worst_y = max(worst_y, abs(c))
            rep.check(f"pitch yin {art} {midi_to_name(p)}", round(c, 2), abs(c) <= 5.0, "|c|<=5")
    rep.info("pitch worst |cents| yin", round(worst_y, 2))

    # ---- pitch. Bowed notes: BOTH methods (fundamental peak above, harmonics 2-4 here). Short notes (free
    #      vibration): harmonics 2-4 below D3, where the body pulls the fundamental mode; the standard
    #      (fundamental peak) method from D3 up, where the fundamental dominates and is what the ear follows.
    worst_h = 0.0
    for art in ("sustain", "tremolo") + SHORT:
        lo, hi = inst.ranges[art]
        for p in list(range(lo, hi + 1, 5)) + ([hi] if (hi - lo) % 5 else []):
            seeds = (1, 2, 3) if art in SHORT else (1,)
            for sd in seeds:
                y = inst.render([NoteEvent(p, 0.0, 2.0, 96, art)], seed=sd)
                t0, t1 = (0.03, 0.6) if art in SHORT else (0.12, 2.0)
                m = measure_f0(y, midi_to_hz(p), t0=t0, t1=t1)
                use_h = art not in SHORT or p < 50
                c = m["cents_harmonic"] if use_h else m["cents"]
                worst_h = max(worst_h, abs(c))
                rep.check(f"pitch {'harmonics 2-4' if use_h else 'fundamental'} {art} {midi_to_name(p)} seed {sd}",
                          round(c, 2), abs(c) <= 5.0, "|c|<=5",
                          f"other method {(m['cents'] if use_h else m['cents_harmonic']):+.1f} c "
                          f"({m['method']}, fund {m['fundamental_rel_db']:+.1f} dB)")
    rep.info("pitch worst |cents| (methods above)", round(worst_h, 2))

    # ---- fundamental energy at the bottom (must be felt, not swamped by 100-300 Hz) -----------------------
    for p in (28, 31, 33, 38):
        y = inst.render([NoteEvent(p, 0.0, 3.0, 96, "sustain")], seed=2)
        est = estimate_f0(y, midi_to_hz(p), 0.5, 2.8)
        fr = est["partials_db"][0]
        bb = band_balance(y[int(0.3 * SR):int(2.9 * SR)])
        rep.check(f"fundamental level {midi_to_name(p)} (re strongest partial)", round(fr, 1), fr >= -12.0, ">= -12 dB",
                  f"bands sub {bb['sub']:.1f} low {bb['low']:.1f} low-mid {bb['low_mid']:.1f} mid {bb['mid']:.1f} dB")

    # ---- dynamics change timbre (brightness 400 Hz-4 kHz vs total) and level ----------------------------
    for art in ("sustain", "tremolo") + SHORT:
        t0, t1 = (0.02, 0.5) if art in SHORT else (0.3, 1.8)
        dhs, dls, cs = [], [], []
        for p in (31, 38, 45, 52):      # averaged over the register: one key's recordings can be odd
            ys = inst.render([NoteEvent(p, 0.0, 2.0, 30, art)], seed=3)
            yl = inst.render([NoteEvent(p, 0.0, 2.0, 120, art)], seed=3)
            dhs.append(hf_ratio_db(yl, t0, t1) - hf_ratio_db(ys, t0, t1))
            dls.append(lufs_momentary_max(yl) - lufs_momentary_max(ys))
            cs.append((spectral_centroid(ys[int(t0 * SR):int(t1 * SR)]), spectral_centroid(yl[int(t0 * SR):int(t1 * SR)])))
        dh, dl = float(np.mean(dhs)), float(np.mean(dls))
        rep.check(f"timbre: brightness (>1 kHz) vel120-vel30 {art}", round(dh, 2), dh >= 4.0, ">= +4 dB (mean of 4 keys)",
                  "per key " + " ".join(f"{v:+.1f}" for v in dhs) + "; centroid " +
                  " ".join(f"{a:.0f}->{b:.0f}" for a, b in cs) + " Hz")
        if art != "sustain":
            rep.check(f"dynamic range vel30->vel120 {art}", round(dl, 2), dl >= 10.0, ">= 10 dB (mean of 4 keys)")

    # ---- timbre consistency across the keyboard (adjacent keys, velocity 96, shape only) ----------------
    from basses_timbre import shape_jumps
    for art in ("sustain", "tremolo") + SHORT:
        keys, jp, je = shape_jumps(inst, art)
        rep.check(f"timbre jump adjacent keys {art}: partials 2-6 (mean)", round(float(np.mean(jp)), 2),
                  np.mean(jp) <= 2.0, "<= 2 dB", f"max {np.max(jp):.1f} dB at {midi_to_name(keys[int(np.argmax(jp))])}")
        rep.check(f"timbre jump adjacent keys {art}: partials 2-6 (max)", round(float(np.max(jp)), 2), np.max(jp) <= 5.0, "<= 5 dB")
        rep.check(f"timbre jump adjacent keys {art}: envelope >6 f0 (max)", round(float(np.max(je)), 2), np.max(je) <= 4.0,
                  "<= 4 dB", f"mean {np.mean(je):.1f} dB")

    # ---- loudness consistency of the short articulations (battery covers the sustained ones) --------------
    for art in SHORT:
        lo, hi = inst.ranges[art]
        v = {midi_to_name(p): lufs_momentary_max(inst.render([NoteEvent(p, 0.0, 0.5, 96, art)], seed=2))
             for p in range(lo, hi + 1, 3)}
        a = np.array(list(v.values()))
        rep.check(f"loudness spread {art}", round(float(a.max() - a.min()), 2), a.max() - a.min() <= 6.0, "<= 6 dB",
                  f"min {min(v, key=v.get)} {a.min():.1f} / max {max(v, key=v.get)} {a.max():.1f} LUFS")

    # ---- long pedals: the sustain extension must not pulse --------------------------------------------
    for art, p, vel, params in (("sustain", 38, 70, {}), ("sustain", 28, 50, {"nv": True}), ("tremolo", 38, 60, {})):
        dur = 25.0
        y = inst.render([NoteEvent(p, 0.0, dur, vel, art, params=params)], seed=8)
        e = env_db(y, 0.1)[10:int((dur - 0.5) / 0.1)]
        trend = signal.medfilt(e, 31)
        dev = e - trend
        ac = np.correlate(dev - dev.mean(), dev - dev.mean(), "full")[len(dev) - 1:]
        ac = ac / (ac[0] + 1e-20)
        per = float(ac[5:60].max())                      # 0.5..6 s lags: a loop would show up here
        swing = float(np.percentile(trend, 98) - np.percentile(trend, 2))
        cl = find_clicks(y[int(0.5 * SR):int((dur - 0.3) * SR)])
        name = f"{art}{' nv' if params else ''} {midi_to_name(p)} {dur:.0f}s"
        rep.check(f"pedal {name}: envelope std (100 ms)", round(float(dev.std()), 2), dev.std() <= 1.5, "<= 1.5 dB")
        rep.check(f"pedal {name}: slow swing (3 s median)", round(swing, 2), swing <= 4.0, "<= 4 dB p2-p98")
        rep.check(f"pedal {name}: periodicity (envelope autocorr 0.5-6 s)", round(per, 2), per <= 0.5, "<= 0.5")
        rep.check(f"pedal {name}: clicks", len(cl), len(cl) == 0, "none", str(cl[:3]))

    # ---- partials of a long non-vibrato pedal: the desks' chorus and the extension may not make a partial
    #      wander more than the recordings themselves do (one real player's partials wander 3-5 dB),
    #      and nothing may repeat periodically
    from basses_engine import load_zones, prepared
    f0 = midi_to_hz(38)

    def partial_wander(m, k, a, b):
        bk = signal.sosfiltfilt(signal.butter(4, [(k - 0.2) * f0, (k + 0.2) * f0], "band", fs=SR, output="sos"), m)
        e = 10 * np.log10(np.maximum(signal.sosfiltfilt(signal.butter(2, 10.0, fs=SR, output="sos"), bk ** 2)[::int(0.1 * SR)], 0)
                          + 1e-20)[int(a * 10):int(b * 10)]
        dev = e - signal.medfilt(e, 31)
        ac = np.correlate(dev - dev.mean(), dev - dev.mean(), "full")[len(dev) - 1:]
        return float(dev.std()), float((ac / (ac[0] + 1e-20))[5:60].max())

    # one 20 s render measures a partial's wander to about +-1 dB: everything below is the mean of 3 seeds
    ev = [NoteEvent(38, 0.0, 20.0, 64, "sustain", params={"nv": True})]
    one = Basses(players=1)
    ys = [inst.render(ev, seed=sd).mean(axis=1) for sd in (8, 9, 10)]
    y1s = [one.render(ev, seed=sd).mean(axis=1) for sd in (8, 9, 10)]      # desk 0 alone (its layer mix)
    raw = {k: np.mean([partial_wander(prepared(z).mean(axis=1).astype(np.float64), k, 1.0, 9.0)[0]
                       for z in load_zones() if z.family == "susnv" and z.root == 38]) for k in (2, 3, 4)}
    mw = lambda arr, k, a, b: float(np.mean([partial_wander(m, k, a, b)[0] for m in arr]))
    for k in (2, 3, 4):
        sd = mw(ys, k, 1.0, 19.0)
        per = float(np.max([partial_wander(m, k, 1.0, 19.0)[1] for m in ys]))
        nat, ext = mw(y1s, k, 1.0, 9.0), mw(y1s, k, 10.0, 19.0)      # mostly recordings / all extension
        rep.check(f"pedal D2 nv 20s: partial {k} wander, extension vs natural part (1 desk)", round(ext - nat, 2),
                  ext - nat <= 1.0, "<= +1 dB", f"natural {nat:.1f} dB, extended {ext:.1f} dB; one raw take {raw[k]:.1f} dB")
        if k <= 3:   # partials 1-3 come from desk 0 only: the other desks may not add wander there
            sd1 = mw(y1s, k, 1.0, 19.0)
            rep.check(f"pedal D2 nv 20s: partial {k} wander, 3 desks vs desk 0", round(sd - sd1, 2), sd - sd1 <= 1.0,
                      "<= +1 dB", f"3 desks {sd:.1f} dB, desk 0 alone {sd1:.1f} dB")
        else:        # from the 4th partial up the desks sum: a section's partial is a sum of random phasors
            rep.info(f"pedal D2 nv 20s: partial {k} wander (desk chorus)", round(sd, 2),
                     f"one raw take {raw[k]:.1f} dB; a many-player sum would be ~5.6 dB (Rayleigh)")
        rep.check(f"pedal D2 nv 20s: partial {k} periodicity (worst seed)", round(per, 2), per <= 0.5, "<= 0.5 (autocorr 0.5-6 s)")

    # ---- stereo: centred image, mono-compatible low end (the mixer narrows the basses to width 0.5) -----
    lr, ml = [], []
    for p in range(28, 61, 4):
        y = inst.render([NoteEvent(p, 0.0, 2.0, 96, "sustain")], seed=2)[int(0.3 * SR):int(1.9 * SR)].astype(np.float64)
        lr.append(10 * np.log10(np.mean(y[:, 0] ** 2) / np.mean(y[:, 1] ** 2)))
        lo = signal.sosfilt(signal.butter(4, 250.0, fs=SR, output="sos"), y, axis=0)
        ml.append(10 * np.log10(np.mean(lo.mean(axis=1) ** 2) / np.mean(lo ** 2)))
    rep.check("image balance |L-R| (worst note)", round(float(np.max(np.abs(lr))), 2), np.max(np.abs(lr)) <= 2.0,
              "<= 2 dB", "per note: " + " ".join(f"{v:+.1f}" for v in lr))
    rep.check("low band (<250 Hz) mono loss (worst note)", round(float(np.min(ml)), 2), np.min(ml) >= -1.5,
              ">= -1.5 dB", "per note: " + " ".join(f"{v:+.1f}" for v in ml) +
              " (below 3.5 f0 mono; 3.5 f0..250 Hz comes from the desks panned +-0.25)")

    # ---- release tails of the short articulations ------------------------------------------------------
    for art in SHORT:
        y = inst.render([NoteEvent(40, 0.0, 0.3, 110, art)], seed=7)
        r = release_report(y, 0.3)
        rep.check(f"release {art}: tail reaches silence", round(r["end_level_dbfs"], 1), r["end_level_dbfs"] < -70, "< -70 dBFS")

    # ---- repeated notes are not identical (round robin / desk variation) --------------------------------
    for art in SHORT + ("sustain",):
        y = inst.render([NoteEvent(43, 0.0, 0.4, 96, art), NoteEvent(43, 1.0, 0.4, 96, art)], seed=9)
        a, b = y[:int(0.5 * SR)].astype(np.float64), y[int(1.0 * SR):int(1.5 * SR)].astype(np.float64)
        c = float(np.dot(a.ravel(), b.ravel()) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-20))
        rep.check(f"repeated {art} notes differ (correlation)", round(c, 3), c < 0.98, "< 0.98")

    # ---- legato: a slur is continuous: no hole below the quieter of the two notes at the junction ---------
    seq = [NoteEvent(38, 0.2, 0.8, 90, "legato"), NoteEvent(41, 1.0, 0.8, 90, "legato"), NoteEvent(45, 1.8, 1.0, 90, "legato")]
    y = inst.render(seq, seed=6)
    e = env_db(y, 0.02)
    for t in (1.0, 1.8):
        i = int(t / 0.02)
        before, after = float(np.median(e[i - 12:i - 3])), float(np.median(e[i + 8:i + 18]))
        dip = min(before, after) - float(e[i - 3:i + 8].min())
        rep.check(f"legato junction t={t}: level dip", round(dip, 2), dip <= 4.0, "<= 4 dB",
                  f"levels {before:.1f} -> {after:.1f} dB")

    # ---- range edges ------------------------------------------------------------------------------------
    try:
        inst.render([NoteEvent(27, 0.0, 0.5, 90, "sustain")])
        rep.check("below E1 rejected", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check("below E1 rejected", True, True, "PlayabilityError")

    # ---- speed: 2 minutes of dense two-part writing -------------------------------------------------------
    rng = np.random.default_rng(5)
    evs = []
    t = 0.0
    arts = ["sustain", "legato", "staccato", "pizzicato", "tremolo"]
    while t < 118.0:
        art = arts[int(t / 12) % len(arts)]
        dur = 0.3125 if art in SHORT else 0.625 * rng.integers(1, 4)
        for v in range(2):
            p = int(rng.integers(30, 55)) + (7 if v else 0)
            evs.append(NoteEvent(min(p, 60), t, dur * 0.98 if art != "legato" else dur, int(rng.integers(50, 120)),
                                 art, track=f"b{v}"))
        t += dur
    t0 = time.time()
    y = inst.render(evs, seed=0)
    dt = time.time() - t0
    rep.check("render 2 min dense 2-part (s)", round(dt, 1), dt < 30.0, "< 30 s", f"{len(evs)} notes")
    rep.check("dense render peak", round(peak_db(y), 2), peak_db(y) < -1.0, "< -1 dBFS")

    rep.finish(HERE / "test_results.json")


if __name__ == "__main__":
    main()
