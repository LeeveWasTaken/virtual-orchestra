"""Tests of the viola section. Run from the repo root:  python music/instruments/violas/test_violas.py

core.testkit.standard_battery (contract section 5) plus viola-specific checks:
  * pitch of every articulation with a vibrato-robust estimator (f0_centroid) at every 5 semitones
  * loudness consistency chromatically across the whole range (C string to A string and above)
  * long held notes (30 s, far beyond the recordings): no pulsing, no clicks at the splices
  * legato: no level hole or bump at junctions, the glide lands in tune
  * dynamics change timbre (spectral centroid rises with velocity) for every bowed articulation
  * spiccato ostinato is not machine-gunned (consecutive strokes differ), marcato really accents
  * determinism of a mixed passage, render speed of 2 minutes of dense 3-part writing
Writes test_results.json; exits 1 on any failure.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402

from core import SR, SEC_PER_BEAT  # noqa: E402
from core.analysis import (find_clicks, loudness_curve, lufs_momentary_max, measure_f0, peak_db,  # noqa: E402
                           spectral_centroid)
from core.events import NoteEvent  # noqa: E402
from core.testkit import Report, standard_battery  # noqa: E402
from core.theory import midi_to_hz, midi_to_name  # noqa: E402

from instrument import Violas  # noqa: E402
from violas_calib import f0_centroid  # noqa: E402

SHORT = ("staccato", "pizzicato")


def robust_cents(y: np.ndarray, pitch: float, art: str) -> float:
    t0, t1 = (0.03, 0.6) if art in SHORT else (0.12, 2.0)
    m = y.astype(np.float64).mean(axis=1)
    return f0_centroid(m[int(t0 * SR):int(t1 * SR)], midi_to_hz(pitch))


def main() -> None:
    rep = Report("violas")
    inst = Violas()

    # -- 1. the contract battery. Pitch of the bowed articulations with the core's YIN meter (mean pitch through
    #    vibrato; the spectral peak latches onto vibrato/tremolo sidebands: README "Pitch measurement").
    #    Spiccato and pizzicato are decaying strokes: YIN's frame average weights their noisy tail like the
    #    stroke, so they are measured below with the energy-weighted centroid instead.
    standard_battery(rep, inst, pitched=["sustain", "legato", "marcato", "tremolo"], pitch_method="yin",
                     sustained=["sustain", "legato", "tremolo", "marcato"], reference_art="sustain")

    # -- 2. strokes: pitch with the centroid estimator (check); every articulation: the other meters (info) -----
    worst = {}
    for art in inst.ranges:
        lo, hi = inst.ranges[art]
        t0, t1 = (0.03, 0.6) if art in SHORT else (0.12, 2.0)
        ps = list(range(lo, hi + 1, 5)) + ([hi] if (hi - lo) % 5 else [])
        for p in ps:
            y = inst.render([NoteEvent(p, 0.0, 2.0, 96, art)], seed=1)
            c = robust_cents(y, p, art)
            worst[art] = max(worst.get(art, 0.0), abs(c))
            sp = round(measure_f0(y, midi_to_hz(p), t0=t0, t1=t1)["cents"], 2)
            if art in SHORT:
                rep.check(f"pitch(centroid) {art} {midi_to_name(p)}", round(c, 2), abs(c) <= 5.0, "|c|<=5")
                yn = measure_f0(y, midi_to_hz(p), t0=t0, t1=t1, method="yin")["cents"]
                rep.info(f"pitch(yin, spectral) {art} {midi_to_name(p)}", f"{yn:.2f}, {sp:.2f}", "info only")
            else:
                rep.info(f"pitch(centroid, spectral) {art} {midi_to_name(p)}", f"{c:.2f}, {sp:.2f}", "info only")
    for art, w in worst.items():
        rep.info(f"pitch(centroid) worst {art}", round(w, 2))

    # -- 3. loudness, chromatic, every articulation (legato = the sustain samples, not repeated) -------------
    for art in [a for a in inst.ranges if a != "legato"]:
        lo, hi = inst.ranges[art]
        vals = []
        for p in range(lo, hi + 1):
            y = inst.render([NoteEvent(p, 0.0, 2.0, 96, art)], seed=2)
            vals.append(lufs_momentary_max(y))
        v = np.array(vals)
        lim = 4.0
        rep.check(f"chromatic loudness spread {art}", round(float(v.max() - v.min()), 2), v.max() - v.min() <= lim,
                  f"<= {lim} dB", f"median {np.median(v):.1f} LUFS(M), min {midi_to_name(lo + int(v.argmin()))} max {midi_to_name(lo + int(v.argmax()))}")
        # C string (C3-B3) vs A string region (A4-A5): the brief asks for even loudness across the strings
        c_str = v[:12].mean()
        a_str = v[69 - lo:82 - lo].mean()
        if art in ("sustain", "tremolo", "staccato", "pizzicato"):
            rep.check(f"C string vs A string {art}", round(float(a_str - c_str), 2), abs(a_str - c_str) <= 2.0, "|diff| <= 2 dB")

    # -- 4. long held notes: no pulsing, no clicks ----------------------------------------------------------
    for art in ("sustain", "tremolo"):
        for p in (48, 55, 62, 69, 76, 86):
            dur = 30.0
            y = inst.render([NoteEvent(p, 0.0, dur, 90, art)], seed=5)
            t, lk = loudness_curve(y, 0.4, 0.05)
            sel = (t > 2.0) & (t < dur - 0.5)
            k = int(1.0 / 0.05)
            sm = np.convolve(lk[sel], np.ones(k) / k, mode="valid")        # 1 s smoothed loudness
            dev = float(np.max(np.abs(sm - np.median(sm))))
            rep.check(f"long {art} {midi_to_name(p)} 30 s: slow level deviation", round(dev, 2), dev <= 2.5, "<= 2.5 dB",
                      "1 s smoothed loudness vs its median, 2 s..end")
            nat = sel & (t < 6.0)
            ext = sel & (t > 12.0)
            s_nat, s_ext = float(np.std(lk[nat])), float(np.std(lk[ext]))
            rep.check(f"long {art} {midi_to_name(p)}: extension fluctuation vs recording", round(s_ext - s_nat, 2),
                      s_ext - s_nat <= 1.0, "std(ext) - std(rec) <= 1 dB", f"std rec {s_nat:.2f} ext {s_ext:.2f}")
            # periodicity: autocorrelation of the loudness curve in the extension (a loop would show a peak)
            x = lk[ext] - lk[ext].mean()
            ac = np.correlate(x, x, "full")[len(x) - 1:]
            ac = ac / (ac[0] + 1e-12)
            lag0 = int(1.5 / 0.05)
            pk = float(ac[lag0:len(x) // 2].max())
            rep.check(f"long {art} {midi_to_name(p)}: no periodic pulse", round(pk, 3), pk < 0.5, "envelope autocorr (1.5 s+) < 0.5")
            cl = [c for c in find_clicks(y[: int(dur * SR)]) if c[0] > 0.1]
            rep.check(f"long {art} {midi_to_name(p)}: clicks", len(cl), len(cl) == 0, "0", str(cl[:3]))

    # -- 5. legato: junction level continuity + glide lands in tune ------------------------------------------
    # Level: mean power of the transition (J-0.02..J+0.18 s) against the 250 ms before and after it. Averaging
    # over 200+ ms keeps the ensemble's own vibrato/bow flutter (+-3 dB in 20-60 ms windows) out of the verdict.
    for (a, b) in ((62, 69), (69, 65), (55, 57), (74, 62), (50, 52), (79, 76)):
        J = 1.2
        seq = [NoteEvent(a, 0.2, 1.0, 90, "legato"), NoteEvent(b, J, 1.6, 90, "legato")]
        y = inst.render(seq, seed=8)
        m = y.astype(np.float64).mean(axis=1)
        def seg_db(t0, t1):
            return 10 * np.log10(np.mean(m[int(t0 * SR):int(t1 * SR)] ** 2) + 1e-20)
        before, trans, after = seg_db(J - 0.30, J - 0.05), seg_db(J - 0.02, J + 0.18), seg_db(J + 0.25, J + 0.50)
        dip, bump = float(0.5 * (before + after) - trans), float(trans - max(before, after))
        rep.check(f"legato {midi_to_name(a)}->{midi_to_name(b)}: no hole", round(dip, 2), dip <= 3.0, "dip <= 3 dB",
                  f"before {before:.1f} transition {trans:.1f} after {after:.1f}")
        rep.check(f"legato {midi_to_name(a)}->{midi_to_name(b)}: no bump", round(bump, 2), bump <= 3.0, "bump <= 3 dB")
        c = f0_centroid(m[int(1.5 * SR):int(2.7 * SR)], midi_to_hz(b))
        rep.check(f"legato {midi_to_name(a)}->{midi_to_name(b)}: lands in tune", round(c, 2), abs(c) <= 5.0, "|c|<=5")
        cl = [x for x in find_clicks(y) if 0.15 < x[0] < 3.0]
        rep.check(f"legato {midi_to_name(a)}->{midi_to_name(b)}: clicks", len(cl), len(cl) == 0, "0", str(cl[:3]))

    # -- 6. dynamics change timbre --------------------------------------------------------------------------
    for art in ("sustain", "tremolo", "marcato", "staccato", "pizzicato"):
        lo, hi = inst.ranges[art]
        win = 0.25 if art in SHORT else 2.0          # strokes: the attack, where their brightness is heard
        cen = {}
        for vel in (30, 64, 100, 127):
            cs = []
            for p in (55, 62, 69, 76):
                y = inst.render([NoteEvent(p, 0.0, 2.0, vel, art)], seed=3)
                cs.append(spectral_centroid(y[: int(win * SR)]))
            cen[vel] = float(np.mean(cs))
        ratio = cen[127] / cen[30]
        mono = all(cen[a] <= cen[b] * 1.03 for a, b in ((30, 64), (64, 100), (100, 127)))
        rep.check(f"timbre {art}: centroid ff/pp", round(ratio, 3), ratio >= 1.2, ">= 1.2",
                  f"first {win} s: " + " ".join(f"v{k}:{v:.0f}" for k, v in cen.items()))
        rep.check(f"timbre {art}: brighter with each dynamic step", mono, mono, "monotonic (3% tol.)")

    # -- 6b. timbre evenness across the keyboard (zone boundaries must not change the instrument's colour) ----
    from violas_calib import hf_tilt_db
    for art in ("sustain", "tremolo"):
        lo, hi = inst.ranges[art]
        ps = np.arange(lo, hi + 1)
        tl = np.array([hf_tilt_db(inst.render([NoteEvent(int(p), 0.0, 2.5, 96, art)], seed=2)[int(0.3 * SR):int(2.5 * SR)],
                                  midi_to_hz(p)) for p in ps])
        dev = tl - np.polyval(np.polyfit(ps, tl, 2), ps)
        rms = float(np.sqrt(np.mean(dev ** 2)))
        jump = float(np.abs(np.diff(tl)).max())
        rep.check(f"timbre evenness {art}: brightness rms deviation from trend", round(rms, 2), rms <= 2.5, "<= 2.5 dB",
                  "upper partials vs partials 1-2, chromatic, vel 96")
        rep.check(f"timbre evenness {art}: largest jump between neighbours", round(jump, 2), jump <= 7.0, "<= 7 dB",
                  f"at {midi_to_name(int(ps[int(np.argmax(np.abs(np.diff(tl))))]))}")

    # -- 7. spiccato ostinato: consecutive strokes differ (round robin + neighbour roots) ---------------------
    step = SEC_PER_BEAT / 2
    evs = [NoteEvent(50, 0.1 + k * step, step * 0.5, 100, "staccato") for k in range(8)]
    y = inst.render(evs, seed=9).astype(np.float64).mean(axis=1)
    segs = [y[int((0.1 + k * step) * SR): int((0.1 + k * step) * SR) + int(0.2 * SR)] for k in range(8)]
    cors = [float(np.dot(segs[k], segs[k + 1]) / (np.linalg.norm(segs[k]) * np.linalg.norm(segs[k + 1]) + 1e-12)) for k in range(7)]
    rep.check("spiccato: consecutive strokes differ", round(max(cors), 3), max(cors) < 0.98, "max corr < 0.98")
    lv = [10 * np.log10(np.mean(s ** 2)) for s in segs]
    rep.check("spiccato ostinato: even strokes", round(float(np.max(lv) - np.min(lv)), 2), np.max(lv) - np.min(lv) <= 3.0, "<= 3 dB")

    # -- 8. marcato: accented head, then a body like the sustain; headroom of every articulation ------------
    accs, bodies, tps = [], [], []
    for p in range(48, 89, 2):
        ym = inst.render([NoteEvent(p, 0.0, 2.0, 100, "marcato")], seed=4)
        ys = inst.render([NoteEvent(p, 0.0, 2.0, 100, "sustain")], seed=4)
        t, lm = loudness_curve(ym, 0.1, 0.01)
        _, ls = loudness_curve(ys, 0.1, 0.01)
        head = t < 0.3
        accs.append(float(lm[head].max() - np.median(lm[(t > 0.8) & (t < 1.8)])))
        bodies.append(float(np.median(lm[(t > 0.8) & (t < 1.8)]) - np.median(ls[(t > 0.8) & (t < 1.8)])))
        tps.append(float(t[np.argmax(np.where(head, lm, -200))]))
    accs, bodies, tps = np.array(accs), np.array(bodies), np.array(tps)
    rep.check("marcato: accent over its own body (median)", round(float(np.median(accs)), 2), np.median(accs) >= 3.0, ">= 3 dB",
              f"min {accs.min():.1f} max {accs.max():.1f} (100 ms loudness)")
    rep.check("marcato: weakest accent", round(float(accs.min()), 2), accs.min() >= 1.5, ">= 1.5 dB")
    rep.check("marcato: body level vs sustain (median)", round(float(np.median(bodies)), 2), abs(np.median(bodies)) <= 1.5, "+-1.5 dB")
    rep.check("marcato: head peaks early (median)", round(float(np.median(tps)), 3), np.median(tps) <= 0.14, "<= 0.14 s")
    rep.check("marcato: head peaks early (worst)", round(float(tps.max()), 3), tps.max() <= 0.22, "<= 0.22 s",
              "100 ms loudness peak; the C string speaks slower")
    for art in inst.ranges:
        lo, hi = inst.ranges[art]
        pk = max(peak_db(inst.render([NoteEvent(p, 0.0, 1.5, 127, art)], seed=4)) for p in range(lo, hi + 1, 2))
        rep.check(f"headroom {art}: single note vel 127", round(pk, 2), pk <= -3.0, "<= -3 dBFS", "every 2nd semitone")

    # -- 9. determinism of a mixed passage, and render speed ---------------------------------------------------
    rng = np.random.default_rng(3)
    evs = []
    t = 0.0
    arts = ["sustain", "legato", "staccato", "pizzicato", "tremolo", "marcato"]
    while t < 120.0:
        for v in range(3):
            art = arts[int(rng.integers(0, len(arts)))]
            base = (50, 57, 64)[v]
            if art in ("staccato", "pizzicato"):
                for k in range(4):
                    evs.append(NoteEvent(base + int(rng.integers(0, 8)), t + k * step, step * 0.8, 70 + int(rng.integers(0, 50)), art))
            else:
                L = 4 * step
                evs.append(NoteEvent(base + int(rng.integers(0, 8)), t, L - 0.01, 60 + int(rng.integers(0, 60)), art))
        t += 4 * step
    evs.append(NoteEvent(57, 120.0, 12.0, 90, "sustain"))
    t0 = time.time()
    a = inst.render(evs, seed=21)
    dt = time.time() - t0
    b = inst.render(evs, seed=21)
    rep.check("deterministic mixed 2-minute passage", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))
    rep.check("render time, 2 min dense 3-part", round(dt, 2), dt < 30.0, "< 30 s", f"{len(evs)} notes")
    pk = peak_db(a)
    rep.check("dense passage peak", round(pk, 2), pk < -1.0, "< -1 dBFS")
    c = inst.render(evs, seed=22)
    rep.check("different seed -> different variation", not np.array_equal(a, c), not np.array_equal(a, c))

    rep.finish(HERE / "test_results.json")


if __name__ == "__main__":
    main()
