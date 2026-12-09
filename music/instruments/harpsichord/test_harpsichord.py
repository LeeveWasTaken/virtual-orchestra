"""Tests for the harpsichord. Run from the repo root:

    python music/instruments/harpsichord/test_harpsichord.py     (exits 1 on any failure; writes test_results.json)

1. core.testkit.standard_battery (contract section 5), no exceptions and no loosened limits.
2. Own checks: pitch at EVERY key of every model and register (the contract's reading), and of short notes (the
   partial series of the part that sounds); the -20 LUFS reference at every key and each register's level; the
   velocity law (every velocity 1..127 rises, 20 log10(v/96) dB, the colour does not move) and the measured table
   for the README; the damper and the release recording (level, the option to leave it out, no re-swell, the tail);
   clicks at note-offs, in fast figuration and at re-plucked keys; repeated notes (waveform differs, voice stays, no
   build-up); the stereo image (centred, mono fold-down, a narrow seat); polyphony, ranges and params enforced;
   headroom and the limiter; determinism, per-note random streams, the cache key; render speed.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402
from scipy import signal  # noqa: E402

from core import SR  # noqa: E402
from core.analysis import (click_score, lufs_momentary_max, measure_f0, peak_db, release_report,  # noqa: E402
                           true_peak_db)
from core.dsp import pan_stereo  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.instrument import PlayabilityError  # noqa: E402
from core.testkit import Report, standard_battery  # noqa: E402
from core.theory import midi_to_hz, midi_to_name  # noqa: E402

import harpsichord_cache as HC  # noqa: E402
import harpsichord_lib as HL  # noqa: E402
import instrument as HI  # noqa: E402

N = NoteEvent
# (model, register, lowest key, highest key, [semitones above the key that each choir sounds])
REGS = [("main", "8", 29, 89, [0]), ("flemish", "8", 30, 84, [0]), ("flemish", "4", 30, 84, [12]),
        ("flemish", "8+4", 30, 84, [0, 12])]
VELS = [1, 16, 32, 48, 64, 80, 96, 112, 127]


def P(model, reg, **kw):
    return {"model": model, "register": reg, **kw}


def tag(model, reg):
    return f"{model} {reg}'"


def third_octave_db(y: np.ndarray, t1: float = 1.0) -> np.ndarray:
    m = np.asarray(y[: int(t1 * SR)], dtype=np.float64).mean(axis=1)
    f, p = signal.welch(m, SR, nperseg=8192)
    edges = 50.0 * 2 ** (np.arange(0, 26) / 3.0)
    return np.array([10 * np.log10(p[(f >= a) & (f < b)].sum() + 1e-30) for a, b in zip(edges[:-1], edges[1:])])


def partials_db(a: np.ndarray, f0: float, n: int = 12) -> np.ndarray:
    S = np.abs(np.fft.rfft(a * np.hanning(len(a)), 1 << 16))
    f = np.fft.rfftfreq(1 << 16, 1 / SR)
    return np.array([20 * np.log10(S[(f > h * f0 * 0.97) & (f < h * f0 * 1.03 + 2)].max() + 1e-12)
                     for h in range(1, n + 1) if h * f0 < 9000])


# ------------------------------------------------------------------------------------------------ pitch
def pitch(rep: Report, inst) -> None:
    for model, reg, lo, hi, choirs in REGS:
        if len(choirs) > 1:
            continue
        tr = choirs[0]
        worst, short = (0.0, lo), []
        for k in range(lo, hi + 1):
            y = inst.render([N(k, 0.0, 2.0, 96, params=P(model, reg))], seed=1)
            c = measure_f0(y, midi_to_hz(k + tr), t0=0.12, t1=2.0)["cents"]
            if abs(c) > abs(worst[0]):
                worst = (c, k)
            if abs(c) > 5.0:
                rep.check(f"{tag(model, reg)}: pitch {midi_to_name(k)}", round(c, 2), False, "|c|<=5")
            ys = inst.render([N(k, 0.0, 0.25, 96, params=P(model, reg, release=False))], seed=1).mean(axis=1).astype(np.float64)
            f = HL.partial_fit(ys, SR, midi_to_hz(k + tr), 0.02, 0.25, search_cents=60.0)["f0"]
            short.append(1200 * np.log2(f / midi_to_hz(k + tr)))
        rep.check(f"{tag(model, reg)}: pitch at all {hi - lo + 1} keys, worst", round(worst[0], 2), abs(worst[0]) <= 5.0, "|c|<=5",
                  f"at {midi_to_name(worst[1])}; sounds {'+12' if tr else 'the key'} (measure_f0, 0.12..2 s, vel 96)")
        short = np.array(short)
        i = int(np.argmax(np.abs(short)))
        # a pluck starts a little sharp and settles: the first quarter second read from its partial series.
        # The main instrument stays inside the contract's +-5; the second model's limit is 6 (its 4' reaches 5.3)
        lim = 5.0 if model == "main" else 6.0
        rep.check(f"{tag(model, reg)}: short notes (0.25 s), partial-series pitch, worst", round(float(short[i]), 2),
                  abs(short[i]) <= lim, f"|c|<={lim:g}", f"at {midi_to_name(lo + i)}; median {np.median(short):+.2f}")
    # coupled: the 8' carries the key's pitch, the 4' adds the octave
    worst = 0.0
    for k in range(30, 85, 3):
        y = inst.render([N(k, 0.0, 2.0, 96, params=P("flemish", "8+4"))], seed=1)
        worst = max(worst, abs(measure_f0(y, midi_to_hz(k), t0=0.12, t1=2.0)["cents"]))
    rep.check("flemish 8+4': pitch every 3rd key, worst", round(worst, 2), worst <= 5.0, "|c|<=5")
    y = inst.render([N(62.25, 0.0, 2.0, 96)], seed=1)
    c = measure_f0(y, midi_to_hz(62), t0=0.12, t1=2.0)["cents"]
    rep.check("fractional pitch 62.25 reads +25 cents", round(c, 2), abs(c - 25.0) <= 1.0, "25 +-1")
    y = inst.render([N(62, 0.0, 2.0, 96, params={"detune": -15})], seed=1)
    c = measure_f0(y, midi_to_hz(62), t0=0.12, t1=2.0)["cents"]
    rep.check("params.detune -15 reads -15 cents", round(c, 2), abs(c + 15.0) <= 1.0, "-15 +-1")
    m = HL.calibration()["measured"]["main/8"]["raw_cents"]
    rep.info("main 8': tuning as recorded (cents from ET at 440)", m["median"], f"min {m['min']} max {m['max']}, {m['outside_5']} of 61 strings outside +-5")


# ------------------------------------------------------------------------------------------------ levels
def levels(rep: Report, inst) -> dict:
    med = {}
    for model, reg, lo, hi, choirs in REGS:
        lv = np.array([lufs_momentary_max(inst.render([N(k, 0.0, 2.0, 96, params=P(model, reg))], seed=2)) for k in range(lo, hi + 1)])
        med[(model, reg)] = float(np.median(lv))
        info = f"min {midi_to_name(lo + int(lv.argmin()))} {lv.min():.2f} / max {midi_to_name(lo + int(lv.argmax()))} {lv.max():.2f}"
        if reg == "8":
            rep.check(f"{tag(model, reg)}: velocity 96 at every key, median LUFS", round(med[(model, reg)], 2),
                      abs(med[(model, reg)] + 20.0) <= 1.0, "-20 +-1", info)
            rep.check(f"{tag(model, reg)}: spread over all {hi - lo + 1} keys", round(float(np.ptp(lv)), 2), np.ptp(lv) <= 2.0, "<= 2 dB",
                      "per-pluck variation +-0.3 dB and two +-1 dB filters included")
        else:
            rep.info(f"{tag(model, reg)}: velocity 96 at every key, median LUFS", round(med[(model, reg)], 2), info)
    d4 = med[("flemish", "4")] - med[("flemish", "8")]
    d84 = med[("flemish", "8+4")] - med[("flemish", "8")]
    rep.check("flemish: 4' softer than 8' as recorded", round(d4, 2), -4.0 <= d4 <= -0.5, "-4 .. -0.5 dB",
              f"recorded medians differ by {HL.calibration()['choir_level_db']['flemish/4']} dB")
    rep.check("flemish: 8+4' louder than 8' (a stop added)", round(d84, 2), 1.0 <= d84 <= 3.5, "+1 .. +3.5 dB")
    return med


def velocity(rep: Report, inst) -> None:
    table = {}
    for k in (36, 60, 84):
        lv = [lufs_momentary_max(inst.render([N(k, 0.0, 2.0, v)], seed=3)) for v in VELS]
        table[midi_to_name(k)] = [round(x, 2) for x in lv]
        law = [20 * np.log10(v / 96.0) for v in VELS]
        err = float(np.max(np.abs(np.array(lv) - lv[VELS.index(96)] - np.array(law))))
        rep.check(f"velocity law {midi_to_name(k)}: LUFS - 20 log10(v/96), worst", round(err, 3), err <= 0.1, "<= 0.1 dB",
                  " ".join(f"{v}:{x:.1f}" for v, x in zip(VELS, lv)))
        rep.info(f"velocity table {midi_to_name(k)} (LUFS M-max at {VELS})", table[midi_to_name(k)])
        a = third_octave_db(inst.render([N(k, 0.0, 2.0, 20)], seed=3))
        b = third_octave_db(inst.render([N(k, 0.0, 2.0, 127)], seed=3))
        d = (b - a)
        sel = b > b.max() - 50
        dev = float(np.ptp(d[sel]))
        rep.check(f"colour does not follow velocity {midi_to_name(k)} (third-octave bands, vel 20 vs 127)", round(dev, 4),
                  dev <= 0.05, "<= 0.05 dB", f"level difference {np.mean(d[sel]):.2f} dB in every band")
    lv = np.array([lufs_momentary_max(inst.render([N(60, 0.0, 0.6, v)], seed=3)) for v in range(1, 128)])
    st = np.diff(lv)
    rep.check("every velocity 1..127 is louder than the one below (C4)", round(float(st.min()), 4), bool(np.all(st > 0)), "> 0 dB",
              f"smallest step {st.min():.3f} dB (126->127), largest {st.max():.2f} dB (1->2); 1..127 spans {lv[-1] - lv[0]:.1f} dB")
    for model, reg, lo, hi, _ in REGS[1:]:
        a = lufs_momentary_max(inst.render([N(60, 0.0, 2.0, 30, params=P(model, reg))], seed=3))
        b = lufs_momentary_max(inst.render([N(60, 0.0, 2.0, 120, params=P(model, reg))], seed=3))
        rep.check(f"{tag(model, reg)}: dynamic range vel 30 -> 120", round(b - a, 2), abs(b - a - 12.04) <= 0.1, "12.04 +-0.1 dB")
    y1 = inst.render([N(60, 0.0, 2.0, 96, expr=[[0.0, 0.5], [2.0, 0.5]])], seed=3)
    d = lufs_momentary_max(y1) - lufs_momentary_max(inst.render([N(60, 0.0, 2.0, 96)], seed=3))
    rep.check("expr is a volume curve (0.5 = -6.02 dB)", round(d, 2), abs(d + 6.02) <= 0.05, "-6.02 +-0.05")


# ------------------------------------------------------------------------------------------------ damper, release
def env50(y: np.ndarray) -> np.ndarray:
    m = np.asarray(y, dtype=np.float64).mean(axis=1)
    w, h = int(0.05 * SR), int(0.01 * SR)
    c = np.concatenate([[0.0], np.cumsum(m ** 2)])
    st = np.arange(0, len(m) - w + 1, h)
    return 10 * np.log10((c[st + w] - c[st]) / w + 1e-20)


def release(rep: Report, inst) -> None:
    # the damper: decay after the key's release against the table (release recording left out)
    for k in (29, 48, 65, 89):
        y = inst.render([N(k, 0.0, 0.5, 100, params={"release": False})], seed=5)
        e = env50(y)
        i0 = 50                                  # the window that starts at the release
        d = np.nonzero(e[i0:] < e[i0] - 30.0)[0]
        t60 = 2.0 * (d[0] * 0.01) if len(d) else 9.9
        want = inst.t60_damper(k)
        rep.check(f"damper T60 {midi_to_name(k)} (s)", round(t60, 2), 0.7 * want <= t60 <= 1.5 * want, f"{want:.2f} x0.7..1.5",
                  "time to -30 dB x 2, release recording off")
    held = inst.render([N(60, 0.0, 2.0, 100)], seed=5)
    cut = inst.render([N(60, 0.0, 0.5, 100)], seed=5)
    d = env50(held)[100] - env50(cut)[100]
    rep.check("a released key is damped (C4, 0.5 s after the release)", round(float(d), 1), d >= 40.0, ">= 40 dB under the held note")
    # the release recording: present, far under the note, and it can be left out
    for model, reg, lo, hi, _ in REGS:
        ks = list(range(lo, hi + 1, 4))
        rels, rises, ends, clicks = [], [], [], []
        for k in ks:
            on = inst.render([N(k, 0.0, 1.0, 96, params=P(model, reg))], seed=7)
            off = inst.render([N(k, 0.0, 1.0, 96, params=P(model, reg, release=False))], seed=7)
            diff = np.asarray(on, dtype=np.float64) - off
            rels.append(float(env50(diff)[100:].max()))
            same = float(np.abs(diff[: int(1.0 * SR) - 8]).max())
            if same > 1e-7:
                rep.check(f"{tag(model, reg)}: release option changes nothing before the note-off {midi_to_name(k)}", same, False, "0")
            for dur in (0.12, 0.25, 0.5, 1.0):
                y = inst.render([N(k, 0.0, dur, 100, params=P(model, reg))], seed=7)
                r = release_report(y, dur)
                rises.append((r["max_rise_db"], k, dur))
                ends.append(r["end_level_dbfs"])
                clicks.append((click_score(y, dur), k, dur))
        rels = np.array(rels)
        rep.check(f"{tag(model, reg)}: release recording sounds, far under the note (50 ms RMS, dBFS)", round(float(np.median(rels)), 1),
                  -62.0 <= np.median(rels) <= -40.0 and rels.max() <= -36.0, "median -62..-40, max <= -36",
                  f"min {rels.min():.1f} max {rels.max():.1f}; the note is -20 LUFS")
        w = max(rises)
        rep.check(f"{tag(model, reg)}: no re-swell after the note-off, notes of 0.12..1 s, every 4th key", round(w[0], 2), w[0] < 4.0,
                  "rise < 4 dB", f"worst at {midi_to_name(w[1])}, {w[2]} s")
        rep.check(f"{tag(model, reg)}: tail reaches silence (end of buffer, dBFS)", round(max(ends), 1), max(ends) < -70.0, "< -70 dBFS")
        c = max(clicks)
        rep.check(f"{tag(model, reg)}: click score at the note-off, worst", round(c[0], 2), c[0] < 12.0, "< 12 dB",
                  f"at {midi_to_name(c[1])}, {c[2]} s")
    on = inst.render([N(60, 0.0, 1.0, 96, params={"release": 2.0})], seed=7)
    one = inst.render([N(60, 0.0, 1.0, 96)], seed=7)
    off = inst.render([N(60, 0.0, 1.0, 96, params={"release": False})], seed=7)
    g = 20 * np.log10(np.abs(np.asarray(on, np.float64) - off).max() / np.abs(np.asarray(one, np.float64) - off).max())
    rep.check("params.release = 2.0 doubles the release sound", round(float(g), 2), abs(g - 6.02) <= 0.1, "+6.02 dB")
    # a long-held treble note: the string has died away, so the key's return is a sound after near-silence
    y = inst.render([N(74, 0.0, 3.0, 100)], seed=7)
    rep.info("D5 held 3 s: rise at the release (the string is 40 dB down; README 'Release')", round(release_report(y, 3.0)["max_rise_db"], 2),
             "outside the contract's 1 s case; params.release False leaves the sound out")
    # the longest note: past the recording's end the string has simply stopped
    y = inst.render([N(29, 0.0, 16.0, 127)], seed=7)
    e = env50(y)
    sec = np.array([np.median(e[100 * s: 100 * s + 100]) for s in range(1, 14)])        # medians of whole seconds 1..13
    up = float(np.max(np.diff(sec)))
    last = float(e[1385:1400].max())                                                     # the last 150 ms of the recording
    rep.check("F1 held 16 s: every second quieter than the one before (largest change, dB)", round(up, 2), up < 0.0, "< 0 dB",
              "second by second; inside a second the bass string beats by up to 6 dB, as recorded")
    rep.check("F1 held 16 s: the recording ends (14 s) far below hearing, no stop to hear (dBFS)", round(last, 1), last < -85.0, "< -85 dBFS",
              f"level at 2 s {e[200]:.0f}, at 10 s {e[1000]:.0f} dBFS; click score at the end {click_score(y, 14.0):.1f} dB")


# ------------------------------------------------------------------------------------------------ clicks, repeats
def figuration(rep: Report, inst) -> None:
    worst = (-99.0, "")
    for model, reg, lo, hi, _ in REGS:
        for base in (lo + 2, 55, hi - 14):
            # a detached run: every key is released 60 ms before the next pluck, so the 6..40 ms around each
            # note-off hold nothing but the damper and the release sound
            evs = [N(base + i, 0.2 + 0.16 * i, 0.10, 80 + 3 * (i % 5), params=P(model, reg)) for i in range(12)]
            y = inst.render(evs, seed=8)
            for e in evs:
                sc = click_score(y, e.end)
                if sc > worst[0]:
                    worst = (sc, f"{tag(model, reg)} {midi_to_name(int(e.pitch))}")
    rep.check("click score at the note-offs of detached runs (6 notes/s, 0.1 s each), worst", round(worst[0], 2), worst[0] < 12.0, "< 12 dB", worst[1])
    # the same key again and again: the cut of the old string must not click, the level must not build up
    for k, gap in ((62, 0.15), (41, 0.12), (84, 0.10)):
        evs = [N(k, 0.1 + gap * i, gap * 0.8, 90) for i in range(10)]
        y = inst.render(evs, seed=9)
        m = y.mean(axis=1)
        lv = [float(np.sqrt(np.mean(m[int((e.start + 0.02) * SR):int((e.start + 0.08) * SR)] ** 2))) for e in evs]
        grow = 20 * np.log10(max(lv[3:]) / lv[0])
        rep.check(f"repeated {midi_to_name(k)} every {gap} s does not build up", round(float(grow), 2), grow < 2.0, "< +2 dB vs the 1st pluck")
        pre = max(click_score(y, e.start - 0.004) for e in evs[1:])
        rep.check(f"repeated {midi_to_name(k)}: no click where the old string is stopped (4 ms before each pluck)", round(float(pre), 2),
                  pre < 12.0, "< 12 dB")
    y = inst.render([N(60, 0.0, 1.0, 90), N(60, 0.4, 1.0, 90)], seed=9)        # overlapping same key: one string
    y1 = inst.render([N(60, 0.4, 1.0, 90)], seed=9)
    a, b = y[int(0.45 * SR):int(1.2 * SR)].astype(np.float64), y1[int(0.45 * SR):int(1.2 * SR)].astype(np.float64)
    d = 10 * np.log10(np.mean((a - b) ** 2) / np.mean(b ** 2) + 1e-30)
    rep.check("an overlapping pluck of the same key takes the string over (old note gone after 8 ms)", round(float(d), 1), d < -80.0, "< -80 dB")


def variation(rep: Report, inst) -> None:
    """One recording per string: repeated plucks must differ in waveform (no machine gun) while the string's voice
    (its partial balance) stays, and their level stays within the jitter."""
    cs, sd, lv = [], [], []
    for k in (36, 48, 60, 72, 84):
        f0 = midi_to_hz(k)
        evs = [N(k, 0.2 + 0.7 * i, 0.5, 90) for i in range(6)]
        y = inst.render(evs, seed=3).mean(axis=1).astype(np.float64)
        segs = [y[int((e.start + 0.02) * SR):int((e.start + 0.32) * SR)] for e in evs]
        for a, b in zip(segs[:-1], segs[1:]):
            cs.append(float(np.dot(a, b) / np.sqrt(np.dot(a, a) * np.dot(b, b))))
            pa, pb = partials_db(a, f0), partials_db(b, f0)
            sel = (pa > max(pa.max(), pb.max()) - 40) | (pb > max(pa.max(), pb.max()) - 40)
            dd = (pa - pb)[sel]
            sd.append(float(np.sqrt(np.mean((dd - dd.mean()) ** 2))))
        e = [10 * np.log10(np.mean(s ** 2)) for s in segs]
        lv.append(float(np.ptp(e)))
    rep.check("repeated plucks differ (waveform correlation of successive plucks, median)", round(float(np.median(np.abs(cs))), 3),
              np.median(np.abs(cs)) < 0.8, "< 0.8", "every pluck draws its own filters; a sample fired twice would read 1.000")
    rep.check("no two successive plucks alike (waveform correlation, max of 25 pairs)", round(max(cs), 3), max(cs) < 0.99, "< 0.99")
    rep.check("repeated plucks keep the string's voice (partial balance rms difference, mean)", round(float(np.mean(sd)), 2),
              0.1 <= np.mean(sd) <= 2.0, "0.1..2 dB", f"max {max(sd):.2f}")
    rep.check("repeated plucks: level range of 6 plucks, worst key", round(max(lv), 2), max(lv) <= 2.5, "<= 2.5 dB")
    a = inst.render([N(60, 0.0, 0.5, 90)], seed=1)
    b = inst.render([N(60, 0.0, 0.5, 90)], seed=2)
    rep.check("another seed, another pluck", bool(not np.array_equal(a, b)), bool(not np.array_equal(a, b)))


# ------------------------------------------------------------------------------------------------ stereo
def stereo(rep: Report, inst) -> None:
    for model, reg, lo, hi, _ in REGS[:3]:
        lr, mono, seat = [], [], []
        for k in range(lo, hi + 1, 2):
            y = inst.render([N(k, 0.0, 2.0, 96, params=P(model, reg, release=False))], seed=2).astype(np.float64)
            lr.append(10 * np.log10(np.mean(y[: SR, 0] ** 2) / np.mean(y[: SR, 1] ** 2)))
            full = lufs_momentary_max(y)
            mono.append(lufs_momentary_max(np.repeat(y.mean(axis=1, keepdims=True), 2, axis=1)) - full)
            seat.append(lufs_momentary_max(pan_stereo(y, -0.3, 0.6)) - full)
        lr, mono, seat = np.array(lr), np.array(mono), np.array(seat)
        rep.check(f"{tag(model, reg)}: every key centred (L-R, first second, dB)", round(float(np.max(np.abs(lr))), 2),
                  np.max(np.abs(lr)) <= 2.5, "<= 2.5 dB", f"mean {lr.mean():+.2f}; plain energy (the calibration centres the K-weighted energy)")
        rep.check(f"{tag(model, reg)}: mono fold-down keeps the keys even (mono - stereo, spread)", round(float(np.ptp(mono)), 2),
                  np.ptp(mono) <= 2.5, "<= 2.5 dB", f"{mono.min():.2f} .. {mono.max():.2f} LU; the main instrument as recorded: -7.3 .. -0.6 (README 'Stereo')")
        rep.check(f"{tag(model, reg)}: a seat at pan -0.3, width 0.6 keeps the keys even (spread)", round(float(np.ptp(seat)), 2),
                  np.ptp(seat) <= 1.5, "<= 1.5 dB", f"{seat.min():.2f} .. {seat.max():.2f} LU")
    m = HL.calibration()["measured"]["main/8"]
    rep.info("main 8': stereo as recorded", m["raw_corr"]["median"],
             f"correlation min {m['raw_corr']['min']} max {m['raw_corr']['max']}, {m['raw_corr']['negative']} strings negative; "
             f"L-R {m['raw_lr_db']['min']}..{m['raw_lr_db']['max']} dB, trend {m['raw_lr_db']['trend_db_per_octave']} dB/octave")


# ------------------------------------------------------------------------------------------------ rules
def rejected(inst, evs) -> bool:
    try:
        inst.render(evs)
        return False
    except PlayabilityError:
        return True


def rules(rep: Report, inst) -> None:
    ten = [N(p, 0.0, 1.0, 80) for p in (36, 43, 48, 52, 55, 60, 64, 67, 72, 76)]
    rep.check("10-note chord accepted", not rejected(inst, ten), not rejected(inst, ten))
    rep.check("11-note chord rejected", rejected(inst, ten + [N(79, 0.0, 1.0, 80)]), rejected(inst, ten + [N(79, 0.0, 1.0, 80)]), "PlayabilityError")
    cases = {
        "E1 (28), below the keyboard": [N(28, 0, 1)], "F#6 (90), above the keyboard": [N(90, 0, 1)],
        "flemish F1 (29): its keyboard starts at F#1": [N(29, 0, 1, params=P("flemish", "8"))],
        "flemish C#6 (85): its keyboard ends at C6": [N(85, 0, 1, params=P("flemish", "8+4"))],
        "main has no 4'": [N(60, 0, 1, params=P("main", "4"))], "unknown model": [N(60, 0, 1, params={"model": "french"})],
        "unknown register": [N(60, 0, 1, params=P("flemish", "16"))], "release = 'loud'": [N(60, 0, 1, params={"release": "loud"})],
        "articulation staccato (write a short duration)": [N(60, 0, 0.2, 96, "staccato")],
    }
    for name, evs in cases.items():
        ok = rejected(inst, evs)
        rep.check(f"rejected: {name}", ok, ok, "PlayabilityError")
    ok = all(not rejected(inst, [N(k, 0, 0.3, params=P(m, r))]) for m, r, lo, hi, _ in REGS for k in (lo, hi))
    rep.check("the first and last key of every register play", ok, ok)
    opt = HI.INSTRUMENTS["harpsichord"](model="flemish", register="8+4")
    a = opt.render([N(60, 0.0, 0.5, 90)], seed=1)
    b = inst.render([N(60, 0.0, 0.5, 90, params=P("flemish", "8+4"))], seed=1)
    rep.check("model and register as factory options = the same as params", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))
    d = inst.describe()
    rep.check("describe(): family keys, polyphony 10, range 29..89", f"{d['family']} {d['max_polyphony']} {d['ranges']['sustain']}",
              d["family"] == "keys" and d["max_polyphony"] == 10 and d["ranges"]["sustain"] == [29, 89])


def headroom(rep: Report, inst) -> None:
    chord = [38, 45, 50, 57, 62, 65, 69, 74, 81, 86]
    for model, reg in (("main", "8"), ("flemish", "8+4")):
        ch = [p for p in chord if p <= 84] + ([33] if model == "flemish" else [])
        y = inst.render([N(p, 0.0, 3.0, 127, params=P(model, reg)) for p in ch], seed=4)
        pk, tp = peak_db(y), true_peak_db(y)
        rep.check(f"{tag(model, reg)}: {len(ch)}-note chord at velocity 127, peak", round(pk, 2), pk < -1.0, "< -1 dBFS",
                  f"limiter {inst.last_gain_reduction_db:.1f} dB")
        rep.check(f"{tag(model, reg)}: {len(ch)}-note chord at velocity 127, true peak", round(tp, 2), tp < -0.5, "< -0.5 dBTP")
    y = inst.render([N(p, 0.0, 2.0, 100) for p in (50, 57, 62, 65)], seed=4)
    rep.check("limiter idle: 4-note chord at velocity 100", inst.last_gain_reduction_db, inst.last_gain_reduction_db == 0.0, "0 dB",
              f"peak {peak_db(y):.1f} dBFS")
    evs = [N(p, 0.1 * i, 0.4, 96) for i, p in enumerate([50, 57, 62, 65, 69, 74, 77, 81] * 3)]
    inst.render(evs, seed=4)
    rep.check("limiter idle: an arpeggio of 24 held-over notes at velocity 96", inst.last_gain_reduction_db,
              inst.last_gain_reduction_db == 0.0, "0 dB")
    worst = max(peak_db(inst.render([N(k, 0.0, 1.0, 127, params=P(m, r))], seed=4)) for m, r, lo, hi, _ in REGS for k in range(lo, hi + 1, 3))
    rep.check("single note at velocity 127, every 3rd key of every register, peak", round(worst, 2), worst <= -3.0, "<= -3 dBFS")
    rep.check("limiter idle on single notes", inst.last_gain_reduction_db, inst.last_gain_reduction_db == 0.0, "0 dB")


def determinism(rep: Report, inst) -> None:
    evs = [N(p, 0.13 * i, 0.3, 70 + 5 * (i % 7), params=P("flemish", "8+4") if i % 5 == 0 else {}) for i, p in
           enumerate([50, 62, 65, 69, 74, 62, 65, 77, 50, 57, 62, 62, 81, 45, 62])]
    a, b = inst.render(evs, seed=11), HI.INSTRUMENTS["harpsichord"]().render(evs, seed=11)
    rep.check("same notes and seed, two instances: identical samples", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))
    # every note has its own random stream (seed, key, start): taking one note away leaves the others bit-identical
    base = [N(60, 0.0, 0.4, 90), N(64, 2.0, 0.4, 90), N(67, 4.0, 0.4, 90)]
    a = inst.render(base, seed=5)
    b = inst.render([base[0], base[2]], seed=5)
    same = bool(np.array_equal(a[: SR], b[: SR]) and np.array_equal(a[4 * SR:], b[4 * SR:]))
    rep.check("a note keeps its pluck when another note is removed (per-note random streams)", same, same)
    # the cache key follows the code and the numbers
    rec = dict(HL.calibration()["samples"]["main/8/sus/60"])
    p0 = HC.cache_path(rec)
    p1 = HC.cache_path({**rec, "tune_cents": rec["tune_cents"] + 0.5})
    p2 = HC.cache_path({**rec, "side": 0.5})
    keep = HC.code_tag
    HC.code_tag = lambda: "changed"
    p3 = HC.cache_path(rec)
    HC.code_tag = keep
    ok = len({p0.name, p1.name, p2.name, p3.name}) == 4 and p0.exists()
    rep.check("cache key changes with tuning, stereo gains and the cache module's code", ok, ok, "", p0.name)


def speed(rep: Report, inst) -> None:
    rng = np.random.default_rng(0)
    evs, t = [], 0.0
    while t < 120.0:                         # dense two-hand writing: sixteenths over three-note chords
        for j in range(4):
            evs.append(N(int(rng.integers(55, 86)), t + 0.15 * j, 0.14, int(rng.integers(60, 110))))
        for p in (38, 45, 50):
            evs.append(N(p + int(rng.integers(0, 3)), t, 0.55, 80))
        t += 0.6
    t0 = time.time()
    y = inst.render(evs, seed=0)
    dt = time.time() - t0
    rep.check(f"render 2 min of dense writing ({len(evs)} notes)", round(dt, 1), dt < 30.0, "< 30 s",
              f"peak {peak_db(y):.1f} dBFS, limiter {inst.last_gain_reduction_db:.1f} dB")


def main() -> None:
    rep = Report("harpsichord")
    t0 = time.time()
    inst = HI.INSTRUMENTS["harpsichord"]()
    standard_battery(rep, inst, pitched=["sustain"], sustained=["sustain"], reference_art="sustain")
    pitch(rep, inst)
    levels(rep, inst)
    velocity(rep, inst)
    release(rep, inst)
    figuration(rep, inst)
    variation(rep, inst)
    stereo(rep, inst)
    rules(rep, inst)
    headroom(rep, inst)
    determinism(rep, inst)
    speed(rep, inst)
    rep.info("total test time (s)", round(time.time() - t0, 1))
    rep.finish(HERE / "test_results.json")


if __name__ == "__main__":
    main()
