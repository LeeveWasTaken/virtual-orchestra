"""Violins: contract battery + violin-section checks. Plain script, exits 1 on any failure.

    python music/instruments/violins/test_violins.py

Pitch (README "Pitch measurement"): the battery measures sustain, legato, marcato and tremolo with
pitch_method="yin" (core YIN mean through vibrato) at the contract's +-5 cents. The one-shots (staccato,
pizzicato) are measured at the same probes and tolerance with violins_calib.yin_pitch (core YIN track,
energy-gated: their window ends in digital silence). The spectral arg-max is reported as info only: on an
ensemble's 30-50 cent wide partial humps it lands on a random sub-peak.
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
                           peak_db, release_report, true_peak_db)
from core.dsp import to_mono  # noqa: E402
from core.events import NoteEvent as N  # noqa: E402
from core.instrument import PlayabilityError  # noqa: E402
from core.registry import create  # noqa: E402
from core.testkit import Report, _probe_pitches, standard_battery  # noqa: E402
from core.theory import LEITMOTIF, midi_to_hz, midi_to_name  # noqa: E402
from violins_calib import lobe_pitch, yin_pitch  # noqa: E402

SHORT = ("staccato", "pizzicato")


def brightness_db(y: np.ndarray, t0: float, t1: float, f0: float) -> float:
    """Energy above 4 x f0 relative to the total (dB): how much of the sound is upper harmonics."""
    from scipy import signal
    m = to_mono(y.astype(np.float64))[int(t0 * SR): int(t1 * SR)]
    f, p = signal.welch(m, SR, nperseg=8192)
    return float(10 * np.log10(p[f > 4 * f0].sum() / (p.sum() + 1e-30) + 1e-30))


def env_db(y: np.ndarray, win: float = 0.05) -> np.ndarray:
    m = to_mono(y.astype(np.float64))
    w = int(win * SR)
    nf = len(m) // w
    return 10 * np.log10((m[: nf * w].reshape(nf, w) ** 2).mean(axis=1) + 1e-20)


def synthetic_ensemble(offset_cents: float, f0: float = 293.66, players: int = 12, seed: int = 3,
                       kind: str = "sustain") -> np.ndarray:
    """A section-like test tone with a known mean pitch: `players` sawtooth-like voices (harmonics 1/h),
    each detuned N(0, 8 cents) around f0 * 2^(offset/1200) (detunes re-centred so their mean is exact),
    each with its own 5-6 Hz, +-15 cent vibrato, plus a little noise. kind "tremolo": every player's
    amplitude is chopped by its own 8-12 Hz bow strokes; "pluck": 150 ms decay, then digital silence (like
    a cut one-shot). The truth for the estimators is `offset_cents`."""
    rng = np.random.default_rng(seed)
    dur = 0.8 if kind == "pluck" else 2.2
    t = np.arange(int(dur * SR)) / SR
    det = rng.normal(0, 8, players)
    det -= det.mean()
    out = np.zeros_like(t)
    for k in range(players):
        rate = rng.uniform(5.0, 6.2)
        cents = offset_cents + det[k] + 15 * np.sin(2 * np.pi * rate * t + rng.uniform(0, 2 * np.pi))
        ph = 2 * np.pi * np.cumsum(f0 * 2 ** (cents / 1200)) / SR
        sig = sum(np.sin(h * ph + rng.uniform(0, 2 * np.pi)) / h for h in range(1, 9))
        if kind == "tremolo":
            sig *= np.abs(np.sin(np.pi * rng.uniform(8, 12) * t + rng.uniform(0, np.pi))) ** 2
        if kind == "pluck":
            sig *= np.exp(-t / 0.15) * (1 - np.exp(-t / 0.01))
        out += sig
    out += rng.normal(0, 0.02 * np.std(out), len(out))
    if kind == "pluck":
        out[int(0.4 * SR):] = 0.0
    return np.stack([out, out], axis=1) / players * 0.1


def main() -> None:
    rep = Report("violins")
    t_start = time.time()
    inst = create("violins")

    # ---- 1. the contract battery (pitch replaced, see below; strings: >= 15 dB dynamics) -----------------
    standard_battery(rep, inst, pitched=["sustain", "legato", "marcato", "tremolo"],
                     sustained=["sustain", "legato", "tremolo"], reference_art="sustain",
                     min_dyn_range_db=15.0, pitch_method="yin")

    # ---- 2. pitch of the one-shots (gated YIN, +-5 cents) and the estimators on known synthetic sections
    #      The battery above measures the sustained articulations with core YIN. The one-shots end in
    #      digital silence inside the battery's 0.03-0.6 s window, where plain YIN averages arbitrary lags
    #      (a pizzicato read +80 cents), so they use violins_calib.yin_pitch: the same YIN track, averaged
    #      only over frames within 30 dB of the loudest. Lobe centroid and spectral arg-max: info only.
    worst = 0.0
    for art in SHORT:
        lo, hi = inst.ranges[art]
        for p in _probe_pitches(lo, hi, 5):
            y = inst.render([N(p, 0.0, 0.3, 96, art)], seed=1)
            c = yin_pitch(y, midi_to_hz(p), 0.03, 0.6)
            a = measure_f0(y, midi_to_hz(p), t0=0.03, t1=0.6)["cents"]
            lb = lobe_pitch(y, midi_to_hz(p), 0.03, 0.6)
            worst = max(worst, abs(c))
            rep.check(f"pitch {art} {midi_to_name(p)}", round(c, 2), abs(c) <= 5.0, "|c|<=5 (gated YIN)",
                      f"lobe {lb:+.1f}, spectral arg-max {a:+.1f}")
    rep.info("pitch worst |cents| one-shots (gated YIN)", round(worst, 2))
    for kind in ("sustain", "tremolo", "pluck"):
        errs = {"yin": [], "lobe": [], "spectral": []}
        w = (0.03, 0.6) if kind == "pluck" else (0.12, 2.0)
        for off in (-7.0, 0.0, 11.0):
            for sd in (3, 4):
                y = synthetic_ensemble(off, seed=sd, kind=kind)
                errs["yin"].append(abs(yin_pitch(y, 293.66, *w) - off))
                errs["lobe"].append(abs(lobe_pitch(y, 293.66, *w) - off))
                errs["spectral"].append(abs(measure_f0(y, 293.66, t0=w[0], t1=w[1])["cents"] - off))
        e = {k: max(v) for k, v in errs.items()}
        rep.check(f"estimator check: synthetic {kind} section, worst error (gated YIN)", round(e["yin"], 2),
                  e["yin"] <= 2.0, "<= 2 cents", f"lobe {e['lobe']:.1f}, spectral arg-max {e['spectral']:.1f}")

    # ---- 3. loudness of the other articulations: consistent across the range ------------------------
    for art, spread_lim in (("staccato", 6.0), ("pizzicato", 6.0), ("marcato", 6.0)):
        lo, hi = inst.ranges[art]
        vals = {}
        for p in _probe_pitches(lo, hi, 3):
            vals[midi_to_name(p)] = lufs_momentary_max(inst.render([N(p, 0.0, 2.0 if art == "marcato" else 0.3, 96, art)], seed=2))
        v = np.array(list(vals.values()))
        rep.check(f"loudness spread {art}", round(float(v.max() - v.min()), 2), v.max() - v.min() <= spread_lim,
                  f"<= {spread_lim} dB", f"median {np.median(v):.1f} LUFS(M max)")

    # ---- 4. dynamics change timbre (sustain and the one-shots) --------------------------------------
    for art, p, dur in (("sustain", 69, 2.0), ("tremolo", 69, 2.0), ("staccato", 69, 0.3), ("pizzicato", 69, 0.3)):
        ys = inst.render([N(p, 0.0, dur, 30, art)], seed=3)
        yl = inst.render([N(p, 0.0, dur, 120, art)], seed=3)
        t0, t1 = (0.0, 0.4) if art in SHORT else (0.3, 1.9)
        b = brightness_db(yl, t0, t1, midi_to_hz(p)) - brightness_db(ys, t0, t1, midi_to_hz(p))
        dr = lufs_momentary_max(yl) - lufs_momentary_max(ys)
        rep.check(f"timbre: upper-harmonic share vel120 - vel30, {art}", round(b, 2), b >= 3.0, ">= +3 dB",
                  f"level change {dr:.1f} dB")
        if art != "sustain":
            rep.check(f"dynamic range vel30->vel120 {art}", round(dr, 2), dr >= 12.0, ">= 12 dB")

    # ---- 5. headroom of every articulation at max polyphony, vel 127 --------------------------------
    for art in ("tremolo", "marcato", "staccato", "pizzicato", "legato"):
        lo, hi = inst.ranges[art]
        y = inst.render([N(p, 0.0, 1.5, 127, art) for p in (hi - 12, hi - 5, hi)] +
                        [N(p, 0.0, 1.5, 127, art) for p in ()], seed=4)
        y2 = inst.render([N(p, 0.0, 1.5, 127, art) for p in (lo, lo + 7, lo + 12)], seed=4)
        pk = max(peak_db(y), peak_db(y2))
        tp = max(true_peak_db(y), true_peak_db(y2))
        rep.check(f"peak ff chord {art}", round(pk, 2), pk < -1.0 and tp < -0.5, "< -1 dBFS, TP < -0.5",
                  f"TP {tp:.1f}")

    # ---- 6. clicks: legato leaps, repeated legato notes, divisi legato, one-shot note-offs -----------
    seqs = {
        "legato leap up/down": [N(62, 0.2, 0.7, 90, "sustain"), N(69, 0.9, 0.7, 90, "legato"),
                                N(74, 1.6, 0.5, 90, "legato"), N(61, 2.1, 0.9, 90, "legato")],
        "legato repeated note": [N(69, 0.2, 0.6, 90, "sustain"), N(69, 0.8, 0.6, 90, "legato"),
                                 N(69, 1.4, 0.8, 90, "legato")],
        "legato divisi octaves": [N(62, 0.2, 0.8, 100, "sustain"), N(74, 0.2, 0.8, 100, "sustain"),
                                  N(69, 1.0, 0.8, 100, "legato"), N(81, 1.0, 0.8, 100, "legato")],
        "tremolo legato": [N(62, 0.2, 0.8, 80, "tremolo"), N(65, 1.0, 0.8, 80, "tremolo", params={"legato": True})],
        "fast legato 16ths": [N(69 + (k % 5), 0.2 + k * 0.156, 0.156, 96, "legato" if k else "sustain")
                              for k in range(10)],
    }
    worst = 0.0
    for name, seq in seqs.items():
        y = inst.render(seq, seed=6)
        starts = sorted({round(e.start, 4) for e in seq})[1:]
        sc = max(click_score(y, t) for t in starts)
        worst = max(worst, sc)
        rep.check(f"clicks at junctions: {name}", round(sc, 2), sc < 12.0, "< 12 dB")
    rep.info("worst junction click score", round(worst, 2))
    for art in ("staccato", "pizzicato", "marcato"):
        y = inst.render([N(69, 0.2, 1.0, 100, art)], seed=6)
        cl = [c for c in find_clicks(y) if c[0] > 0.25]
        rep.check(f"no isolated clicks {art} (find_clicks after the attack)", len(cl), len(cl) == 0, "0")

    # ---- 7. legato: continuous level and timely pitch arrival -----------------------------------------
    # level around each junction (50 ms RMS every 10 ms, worst point within +-50 ms vs the median of the
    # 60..150 ms either side) compared with the same statistic at points inside held notes (control): a
    # bowed section's envelope moves +-2 dB by itself, the junctions must not stand out from that
    seq = [N(62, 0.0, 1.25, 96, "sustain"), N(69, 1.25, 0.625, 96, "legato"), N(70, 1.875, 0.3125, 96, "legato"),
           N(69, 2.1875, 0.3125, 96, "legato"), N(67, 2.5, 1.0, 96, "legato"), N(65, 3.5, 0.625, 96, "legato"),
           N(64, 4.125, 0.625, 96, "legato"), N(61, 4.75, 0.625, 96, "legato"), N(62, 5.375, 1.5, 96, "legato")]

    def junction_stats(y, times):
        m = to_mono(y.astype(np.float64)) ** 2
        c = np.concatenate([[0.0], np.cumsum(m)])
        w, h = int(0.05 * SR), int(0.01 * SR)
        st = np.arange(0, len(m) - w, h)
        e = 10 * np.log10((c[st + w] - c[st]) / w + 1e-20)
        tcen = (st + w / 2) / SR
        dips, bumps = [], []
        for t in times:
            k = int(np.argmin(np.abs(tcen - t)))
            ref = np.median(np.concatenate([e[k - 15:k - 6], e[k + 6:k + 15]]))
            dips.append(ref - e[k - 5:k + 6].min())
            bumps.append(e[k - 5:k + 6].max() - ref)
        return np.array(dips), np.array(bumps)
    jd, jb, cd, cb = [], [], [], []
    for sd in range(4):
        y = inst.render(seq, seed=sd)
        d_, b_ = junction_stats(y, [n_.start for n_ in seq[1:]])
        jd += list(d_); jb += list(b_)
        yc = inst.render([N(62 + 2 * sd, 0.0, 6.0, 96, "sustain")], seed=sd)
        d_, b_ = junction_stats(yc, np.arange(0.8, 5.6, 0.6))
        cd += list(d_); cb += list(b_)
    rep.check("legato: mean level dip at junctions - inside notes", round(float(np.mean(jd) - np.mean(cd)), 2),
              np.mean(jd) - np.mean(cd) < 1.5, "< 1.5 dB", f"junction {np.mean(jd):.1f}, control {np.mean(cd):.1f} dB")
    rep.check("legato: mean level bump at junctions - inside notes", round(float(np.mean(jb) - np.mean(cb)), 2),
              np.mean(jb) - np.mean(cb) < 1.0, "< 1.0 dB", f"junction {np.mean(jb):.1f}, control {np.mean(cb):.1f} dB")
    rep.check("legato: worst dip at a junction", round(float(np.max(jd)), 2), np.max(jd) < 6.0, "< 6 dB (no gap)",
              f"control worst {np.max(cd):.1f} dB")
    y = inst.render(seq, seed=8)
    # pitch arrival: 80..180 ms after the note start, the pitch must be within 15 cents of the new note
    errs = []
    for n_ in seq[1:]:
        c = yin_pitch(y, midi_to_hz(n_.pitch), n_.start + 0.08, min(n_.end, n_.start + 0.3))
        errs.append(abs(c))
    rep.check("legato: new pitch reached 80 ms after the note start", round(float(max(errs)), 2), max(errs) < 15.0,
              "< 15 cents")

    # ---- 8. sustain extension: a 30 s note must not pulse or drift --------------------------------------
    for art in ("sustain", "tremolo"):
        for p in (62, 81):
            y = inst.render([N(p, 0.0, 30.0, 96, art)], seed=9)
            tt, st = loudness_curve(y, 3.0, 0.25)
            sel = (tt > 3.0) & (tt < 28.5)
            rng_db = float(st[sel].max() - st[sel].min())
            rep.check(f"30 s {art} {midi_to_name(p)}: short-term loudness range", round(rng_db, 2), rng_db <= 2.0,
                      "<= 2 dB (no swell, no sag)")
            # pulsing: 0.15-1 Hz modulation of the momentary loudness (400 ms windows suppress the bow /
            # tremolo strokes), extended part vs the recorded part
            tm, mo = loudness_curve(y, 0.4, 0.05)
            def lowmod(a, b):
                seg = mo[(tm >= a) & (tm < b)]
                seg = seg - np.convolve(seg, np.ones(80) / 80, mode="same")      # remove > 4 s trends
                seg = seg[40:-40]
                sp = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
                fr = np.fft.rfftfreq(len(seg), 0.05)
                return float(np.sqrt((sp[(fr >= 0.15) & (fr <= 1.0)] ** 2).mean()))
            ratio = lowmod(16.0, 28.0) / max(lowmod(1.5, 9.5), 1e-9)
            rep.check(f"30 s {art} {midi_to_name(p)}: slow modulation, extended / recorded", round(ratio, 2),
                      ratio < 1.6, "< 1.6 (no audible loop pulse)")
            cl = [c for c in find_clicks(y) if 0.5 < c[0] < 29.9]
            rep.check(f"30 s {art} {midi_to_name(p)}: no clicks at loop seams", len(cl), len(cl) == 0, "0")

    # ---- 9. release tails of the one-shots fit in `tail` -------------------------------------------------
    for art in SHORT:
        y = inst.render([N(55, 0.0, 0.2, 127, art)], seed=7)
        rep.check(f"release {art}: tail reaches silence", round(peak_db(y[-int(0.01 * SR):]), 1),
                  peak_db(y[-int(0.01 * SR):]) < -70, "end < -70 dBFS")
        # natural ring of a plucked/bounced section: 50 ms envelope (a 10 ms one follows the beating of
        # the players' slightly different pitches, which is part of the recording, not a re-swell)
        e = env_db(y[int(0.3 * SR):], 0.05)
        e = e[e > e.max() - 60]
        rise = float(np.max(e - np.minimum.accumulate(e)))
        rep.check(f"release {art}: no re-swell (50 ms env)", round(rise, 2), rise < 4.0, "rise < 4 dB")

    # ---- 10. two sections (violins I / II) in unison never play the same file (no comb filtering) -----
    v1, v2 = create("violins", part=1), create("violins", part=2)
    same = 0
    total = 0
    shared_pitches = set()
    for art in ("sustain", "tremolo", "staccato", "pizzicato"):
        lo, hi = inst.ranges[art]
        for p in range(int(lo), int(hi) + 1):
            dur = 0.3 if art in SHORT else 1.0
            seq = [N(p, k * 0.4, dur, 70 + 15 * k, art) for k in range(3)]     # 3 repeats, both layers
            v1.render(seq, seed=0)
            v2.render(seq, seed=0)
            f1 = {(i, lay): f for i, _, lay, f in v1.used}
            f2 = {(i, lay): f for i, _, lay, f in v2.used}
            for key in f1:
                total += 1
                if key in f2 and f1[key] == f2[key]:
                    same += 1
                    shared_pitches.add((art, p))
    rep.info("violins I vs II unison: note-layers sharing a sample file", same,
             f"of {total}; at {sorted({p for _, p in shared_pitches})} (no other sample within 5 semitones)")
    rep.check("violins I vs II: shared files only on sustained notes above the last sample",
              len([1 for a, p in shared_pitches if a in SHORT or p < 86]), all(a not in SHORT and p >= 86
                  for a, p in shared_pitches), "0 elsewhere")
    worst_r = 0.0
    for art, p in sorted(shared_pitches):
        a = to_mono(v1.render([N(p, 0.0, 4.0, 96, art)], seed=0).astype(np.float64))[int(0.6 * SR): int(4.0 * SR)]
        b = to_mono(v2.render([N(p, 0.0, 4.0, 96, art)], seed=0).astype(np.float64))[int(0.6 * SR): int(4.0 * SR)]
        worst_r = max(worst_r, abs(float(np.dot(a, b) / np.sqrt(np.dot(a, a) * np.dot(b, b)))))
    rep.check("violins I vs II on a shared file: correlation after the attack (worst)", round(worst_r, 3),
              worst_r < 0.3, "< 0.3 (read 2.3 s apart: no comb filtering)")
    for p in (62, 69, 77):
        a = to_mono(v1.render([N(p, 0.0, 3.0, 96, "sustain")], seed=0).astype(np.float64))
        b = to_mono(v2.render([N(p, 0.0, 3.0, 96, "sustain")], seed=0).astype(np.float64))
        r = float(np.dot(a, b) / np.sqrt(np.dot(a, a) * np.dot(b, b)))
        rep.check(f"violins I vs II unison sustain {midi_to_name(p)}: correlation", round(r, 3), abs(r) < 0.3,
                  "< 0.3")
    # track names select the part too
    a = inst.render([N(69, 0.0, 1.0, 96, "sustain", track="violins2")], seed=0)
    b = v2.render([N(69, 0.0, 1.0, 96, "sustain")], seed=0)
    rep.check("track 'violins2' plays the violins II takes", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))

    # ---- 11. repeated short notes are not identical (round robin) -------------------------------------
    for art in SHORT:
        lo, hi = inst.ranges[art]
        worst = 99
        for p in range(int(lo), int(hi) + 1):
            seq = [N(p, k * 0.2, 0.15, 100, art) for k in range(8)]
            inst.render(seq, seed=0)
            files = [f for _, _, _, f in sorted(inst.used)]
            rep_run = min(len(set(files[k:k + 2])) for k in range(len(files) - 1))
            distinct = len(set(files))
            worst = min(worst, distinct if rep_run == 2 else 0)
        rep.check(f"round robin {art}: 8 repeats, no take twice in a row; fewest distinct takes", worst,
                  worst >= 2, ">= 2 (4 where a neighbour sample is within 3.5 semitones)")

    # ---- 11a. repeated sustained notes do not repeat the same attack (sustained round robin) ------------
    def xcorr_max(a, b, lag_ms=12):
        best = 0.0
        L = int(lag_ms / 1000 * SR)
        for lag in range(-L, L + 1, 24):
            x, z = (a[lag:], b[:len(a) - lag]) if lag >= 0 else (a[:lag], b[-lag:])
            best = max(best, abs(float(np.dot(x, z) / np.sqrt(np.dot(x, x) * np.dot(z, z) + 1e-30))))
        return best
    for art in ("sustain", "marcato", "tremolo"):
        worst = 0.0
        for p in (57, 62, 66, 69, 74, 79, 84):
            seq = [N(p, k * 0.625, 0.5, 96, art) for k in range(4)]
            y = to_mono(inst.render(seq, seed=0).astype(np.float64))
            segs = [y[int(k * 0.625 * SR): int(k * 0.625 * SR) + int(0.3 * SR)] for k in range(4)]
            worst = max(worst, max(xcorr_max(segs[k], segs[k + 1]) for k in range(3)))
        rep.check(f"repeated {art} notes: attack similarity (max |xcorr|, 300 ms)", round(worst, 3), worst < 0.7,
                  "< 0.7", "G3..C6; above C6 a single sample remains (README)")

    # ---- 11b. rhythm: one-shots peak right after the note-on; marcato has its accent up front ----------
    def env5(y, w=0.02):
        m = to_mono(y.astype(np.float64)) ** 2
        c = np.concatenate([[0.0], np.cumsum(m)])
        W, H = int(w * SR), int(0.005 * SR)
        st = np.arange(0, len(m) - W, H)
        return 10 * np.log10((c[st + W] - c[st]) / W + 1e-20)
    for art, lim in (("staccato", 45), ("pizzicato", 70)):
        lo, hi = inst.ranges[art]
        pks = []
        for p in _probe_pitches(lo, hi, 3):
            for vel in (64, 110):
                e = env5(inst.render([N(p, 0.0, 0.15, vel, art)], seed=3), 0.01)
                pks.append(int(np.argmax(e[:80])) * 5 + 5)
        rep.check(f"{art}: attack peak after note-on, median (ms)", float(np.median(pks)), np.median(pks) <= lim,
                  f"<= {lim} ms", f"max {max(pks)} ms (16th at 96 bpm = 156 ms)")
    acc = []
    for p in _probe_pitches(*inst.ranges["marcato"], 4):
        e = env5(inst.render([N(p, 0.0, 1.5, 110, "marcato")], seed=3))
        steady = np.median(e[int(0.6 / 0.005): int(1.4 / 0.005)])
        acc.append(float(e[: int(0.1 / 0.005)].max() - steady))
    rep.check("marcato: accent in the first 100 ms over the sustain (median dB)", round(float(np.median(acc)), 2),
              np.median(acc) >= 3.0, ">= 3 dB", f"min {min(acc):.1f} dB")

    # ---- 12. playability ---------------------------------------------------------------------------------
    for art, p in (("sustain", 54), ("staccato", 89), ("pizzicato", 89), ("tremolo", 92)):
        try:
            inst.render([N(p, 0.0, 0.5, 90, art)])
            rep.check(f"reject {art} {midi_to_name(p)}", False, False, "PlayabilityError")
        except PlayabilityError:
            rep.check(f"reject {art} {midi_to_name(p)}", True, True, "PlayabilityError")
    try:
        inst.render([N(p, 0.0, 1.0, 90, "sustain") for p in (62, 65, 69, 74)])
        rep.check("reject 4-note chord (max_polyphony 3)", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check("reject 4-note chord (max_polyphony 3)", True, True, "PlayabilityError")

    # ---- 13. speed: 2 minutes of dense part writing (3 voices, every articulation) ----------------------
    ev = []
    rng = np.random.default_rng(5)
    t = 0.0
    B = 0.625
    while t < 120.0:
        sec = int(t // 20) % 4
        if sec == 0:     # legato lines, 3 voices
            for v, base in enumerate((62, 69, 74)):
                for k in range(8):
                    ev.append(N(base + int(rng.integers(-3, 4)), t + k * B, B, 90, "legato" if k else "sustain"))
            t += 8 * B
        elif sec == 1:   # spiccato 16ths, 2 voices
            for k in range(32):
                for base in (62, 74):
                    ev.append(N(base + int(rng.integers(0, 8)), t + k * B / 4, B / 4, 96, "staccato"))
            t += 8 * B
        elif sec == 2:   # tremolo chords
            for base in (57, 62, 65):
                ev.append(N(base, t, 4 * B, 70, "tremolo"))
            t += 4 * B
        else:            # pizz + marcato
            for k in range(8):
                ev.append(N(62 + int(rng.integers(0, 12)), t + k * B / 2, B / 2, 90, "pizzicato"))
            ev.append(N(74, t + 4 * B, 2 * B, 110, "marcato"))
            t += 6 * B
    t0 = time.time()
    y = inst.render(ev, seed=0)
    dt = time.time() - t0
    rep.check("render 2 min of dense 3-voice writing (s)", round(dt, 1), dt < 30.0, "< 30 s",
              f"{len(ev)} notes, {len(y) / SR:.0f} s of audio, peak {peak_db(y):.1f} dBFS")
    rep.check("dense render: no clipping", round(peak_db(y), 2), peak_db(y) < -1.0, "< -1 dBFS")

    # ---- 14. determinism across instances (fresh object, same seed) ----------------------------------
    seq = [N(p + 62, sb * 0.625, lb * 0.625, 92, "legato" if k else "sustain") for k, (p, sb, lb) in
           enumerate([(q - 62, s, l) for q, s, l in LEITMOTIF])]
    a = create("violins").render(seq, seed=21)
    b = create("violins").render(seq, seed=21)
    rep.check("deterministic leitmotif (fresh instances)", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))

    rep.info("test run time (s)", round(time.time() - t_start, 1))
    rep.finish(HERE / "test_results.json")


if __name__ == "__main__":
    main()
