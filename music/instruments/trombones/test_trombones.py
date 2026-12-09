"""Tests for the trombones. Run from the repo root:

    python music/instruments/trombones/test_trombones.py [trombones|trombone_alto|trombone_tenor|trombone_bass ...]

The section id `trombones`: core.testkit.standard_battery (pitch, loudness, dynamics, headroom, DC, clicks,
release, determinism, playability) plus trombone-specific checks: timbre versus dynamic (brass brightness), ff
energy at 1-3 kHz, no aliasing from the steepener, legato junction behaviour (no gap, no smear), sustain loops,
crescendo morph, staccato/marcato consistency, section model (chord voice allocation, a3 unison, player-weighted
polyphony) and render speed. Its rows come first and carry no prefix.

The one-player ids trombone_alto, trombone_tenor and trombone_bass (rows prefixed with the id): the same battery,
then pitch and loudness-against-velocity at EVERY semitone, the formant shift against the tenor, the sustained ff
against the real ff short notes, the tongued start, legato, long notes, crescendo, one-player rules, the finale's
range and render speed.

Two processes. Writes test_results.json, exits 1 on any failure.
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
from core.analysis import (click_score, find_clicks, loudness_curve, lufs_momentary_max, measure_f0,  # noqa: E402
                           peak_db, spectral_centroid)
from core.events import NoteEvent as NE  # noqa: E402
from core.instrument import PlayabilityError  # noqa: E402
from core.registry import create  # noqa: E402
from core.testkit import Report, standard_battery  # noqa: E402
from core.theory import midi_to_hz, midi_to_name  # noqa: E402


def band_share_db(y, lo, hi, t0=0.3, t1=1.8):
    m = y.mean(axis=1)[int(t0 * SR): int(t1 * SR)]
    f, P = signal.welch(m, SR, nperseg=8192)
    return float(10 * np.log10(P[(f >= lo) & (f < hi)].sum() / (P.sum() + 1e-30) + 1e-30))


def centroid(y, t0=0.3, t1=1.8):
    return spectral_centroid(y[int(t0 * SR): int(t1 * SR)])


def periodic_clicks(y, f0, t0=0.0, t1=None, thr_db=10.0, skip=()):
    """Pitch-synchronous click scan for sustained brass. core.analysis.find_clicks compares 1 ms HF frames
    with their +-25 ms median, which flags every period of a loud low brass note (the raw VSCO recordings
    themselves score hundreds of hits: the lip-buzz pulse is a sharp HF burst once per period). Here each
    2 ms HF frame is compared with the same phase one and two periods away: periodic pulses match their
    neighbours, a click / bad loop seam / discontinuity does not. Returns [(t, excess_db)]."""
    h = signal.sosfilt(signal.butter(4, 3000, "high", fs=SR, output="sos"), y.mean(axis=1))
    w = int(0.002 * SR)
    c = np.concatenate([[0.0], np.cumsum(h * h)])
    P = int(round(SR / f0))
    i0 = int(t0 * SR) + 2 * P
    i1 = (int(t1 * SR) if t1 else len(h)) - 2 * P - w
    idx = np.arange(i0, i1, w // 4)
    e = lambda i: (c[i + w] - c[i]) / w + 1e-20
    cur = e(idx)
    ref = np.maximum.reduce([e(idx - P), e(idx + P), e(idx - 2 * P), e(idx + 2 * P)])
    floor = 1e-4 * cur.max()
    ex = 10 * np.log10((cur + floor) / (ref + floor))
    hits = [(i / SR, float(x)) for i, x in zip(idx, ex) if x > thr_db and not any(abs(i / SR - t) < 0.04 for t in skip)]
    out = []
    for t, x in hits:
        if not out or t - out[-1][0] > 0.01:
            out.append((t, x))
    return out


def section_checks(rep):
    """The section id `trombones` (unchanged since v3: these rows must stay as they are)."""
    inst = create("trombones")

    # ---------------------------------------------------------------- contract battery
    standard_battery(rep, inst, pitched=["sustain", "legato", "marcato", "staccato"],
                     sustained=["sustain", "legato"], reference_art="sustain")

    # ---------------------------------------------------------------- loudness of the other articulations
    for art, lim in (("staccato", 6.0), ("marcato", 6.0)):
        lo, hi = inst.ranges[art]
        v = {p: lufs_momentary_max(inst.render([NE(p, 0.0, 2.0, 96, art)], seed=2)) for p in range(lo, hi + 1, 3)}
        arr = np.array(list(v.values()))
        rep.check(f"loudness spread {art}", round(float(arr.max() - arr.min()), 2), arr.max() - arr.min() <= lim,
                  f"<= {lim} dB", f"median {np.median(arr):.1f} LUFS")

    # ---------------------------------------------------------------- timbre versus dynamic (real brass)
    for p in (45, 55, 62):
        vels = (30, 60, 96, 115, 127)
        cs, ls = [], []
        for vel in vels:
            y = inst.render([NE(p, 0.0, 2.0, vel, "sustain", params={"player": 0})], seed=3)
            cs.append(centroid(y))
            ls.append(lufs_momentary_max(y))
        mono = all(b >= a - 25 for a, b in zip(cs, cs[1:]))
        rep.check(f"centroid rises with dynamic {midi_to_name(p)}", " ".join(f"{c:.0f}" for c in cs), mono,
                  "non-decreasing (25 Hz tol)", f"vel {vels}")
        octs = np.log2(cs[-1] / cs[2])
        db = ls[-1] - ls[2]
        rep.check(f"ff brightens faster than it gets louder {midi_to_name(p)}", round(float(octs / max(db, 0.1) * 10), 2),
                  octs / max(db, 0.1) * 10 >= 0.8, ">= 0.8 octave of centroid per 10 dB (vel 96->127)",
                  f"centroid x{cs[-1] / cs[2]:.2f}, level +{db:.1f} dB")
        y30 = inst.render([NE(p, 0.0, 2.0, 30, "sustain", params={"player": 0})], seed=3)
        y120 = inst.render([NE(p, 0.0, 2.0, 120, "sustain", params={"player": 0})], seed=3)
        b30, b120 = band_share_db(y30, 1000, 3000), band_share_db(y120, 1000, 3000)
        rep.check(f"1-3 kHz share pp -> ff {midi_to_name(p)}", round(b120 - b30, 1), b120 - b30 >= 6.0,
                  ">= +6 dB", f"vel30 {b30:.1f} dB, vel120 {b120:.1f} dB of total")
        if p == 55:
            rep.check("ff 1-3 kHz share (G3 vel 120)", round(b120, 1), b120 >= -9.0, ">= -9 dB of total")
            hf = band_share_db(y120, 9500, 24000)
            rep.info("ff share above 9.5 kHz (G3 vel 120)", round(hf, 1), "fizz guard: brass band stops at 9 kHz")

    # ---------------------------------------------------------------- aliasing from the steepener
    for p in (62, 74):
        y = inst.render([NE(p, 0.0, 2.0, 127, "sustain", params={"player": 0})], seed=3)
        a = band_share_db(y, 19000, 24000)
        rep.check(f"no aliasing / ultrasonic junk {midi_to_name(p)} vel127", round(a, 1), a < -60.0, "19-24 kHz < -60 dB of total")

    # ---------------------------------------------------------------- legato: clean slur, no gap, no smear
    seq = [NE(55, 0.2, 0.8, 90, "legato"), NE(58, 1.0, 0.8, 90, "legato"), NE(53, 1.8, 1.0, 90, "legato")]
    y = inst.render(seq, seed=6)
    tt, lk = loudness_curve(y, 0.05, 0.005)
    for tj, (pa, pb) in ((1.0, (55, 58)), (1.8, (58, 53))):
        pre = np.median(lk[(tt > tj - 0.25) & (tt < tj - 0.08)])
        dip = lk[(tt > tj - 0.04) & (tt < tj + 0.06)].min()
        rep.check(f"legato junction t={tj}: level dip", round(float(pre - dip), 2), 0.0 <= pre - dip <= 6.0,
                  "0..6 dB (soft tongue, no gap)")
        post = np.median(lk[(tt > tj + 0.1) & (tt < tj + 0.4)])
        rep.check(f"legato junction t={tj}: no bump", round(float(post - pre), 2), abs(post - pre) <= 3.0, "|after - before| <= 3 dB")
        # the old pitch must be gone 120 ms after the junction (no glissando smear / overlap)
        seg = y.mean(axis=1)[int((tj + 0.12) * SR): int((tj + 0.42) * SR)]
        f, P = signal.welch(seg, SR, nperseg=4096)
        fo, fn = midi_to_hz(pa), midi_to_hz(pb)

        def harm_db(f0, other):
            # harmonics 1..4 of f0 that do not coincide (within 3 %) with a harmonic of the other pitch
            ks = [k for k in (1, 2, 3, 4) if all(abs(k * f0 / (j * other) - 1) > 0.03 for j in range(1, 9))]
            return 10 * np.log10(sum(P[(f > k * f0 * 0.985) & (f < k * f0 * 1.015)].sum() for k in ks) + 1e-30)
        gone = harm_db(fn, fo) - harm_db(fo, fn)
        rep.check(f"legato junction t={tj}: old note gone", round(float(gone), 1), gone >= 20.0,
                  "new-pitch harmonics >= 20 dB above old 120..420 ms later (no smear)")
        m = measure_f0(y, fn, t0=tj + 0.06, t1=tj + 0.5)
        rep.check(f"legato new note in tune t={tj}", round(m["cents"], 2), abs(m["cents"]) <= 5.0, "|c| <= 5 from 60 ms")
    pc = []
    for (p0, a, b) in ((55, 0.25, 1.0), (58, 1.0, 1.8), (53, 1.8, 2.75)):
        pc += periodic_clicks(y, midi_to_hz(p0), a, b, skip=(1.0, 1.8))
    rep.check("legato phrase clicks (pitch-synchronous scan)", len(pc), len(pc) == 0, "0 frames > 10 dB", str(pc[:3]))
    rep.check("legato phrase clicks (core find_clicks)", len(find_clicks(y)), len(find_clicks(y)) == 0, "== 0")

    # ---------------------------------------------------------------- long notes: loop seams, crescendo morph
    y = inst.render([NE(50, 0.0, 9.0, 100, "sustain", params={"player": 0})], seed=8)
    tt, lk = loudness_curve(y, 0.4, 0.05)
    body = lk[(tt > 0.6) & (tt < 8.6)]
    rep.check("9 s sustain: level steady (loops)", round(float(body.max() - body.min()), 2), body.max() - body.min() <= 3.0,
              "max-min <= 3 dB")
    pc = periodic_clicks(y, midi_to_hz(50), 0.3, 8.9)
    rep.check("9 s sustain: no clicks at loop seams (pitch-synchronous)", len(pc), len(pc) == 0, "0 frames > 10 dB", str(pc[:3]))
    rep.check("9 s sustain: core find_clicks", len(find_clicks(y)), len(find_clicks(y)) == 0, "== 0")
    y = inst.render([NE(50, 0.0, 9.0, 45, "sustain", params={"player": 0})], seed=8)
    rep.check("9 s pp sustain: core find_clicks", len(find_clicks(y)), len(find_clicks(y)) == 0, "== 0")
    y = inst.render([NE(55, 0.0, 5.0, 127, "sustain", expr=[[0.0, 0.12], [4.5, 1.0], [5.0, 1.0]], params={"player": 0})], seed=8)
    tt, lk = loudness_curve(y, 0.4, 0.05)
    seg = lk[(tt > 0.5) & (tt < 4.6)]
    drops = float(np.max(np.maximum.accumulate(seg) - seg))
    rep.check("crescendo pp->ff: monotone level", round(drops, 2), drops <= 1.5, "largest drop <= 1.5 dB")
    rep.check("crescendo range", round(float(seg[-1] - seg[0]), 1), seg[-1] - seg[0] >= 18.0, ">= 18 dB")
    c0, c1 = centroid(y, 0.5, 1.2), centroid(y, 4.0, 4.8)
    rep.check("crescendo brightens", round(c1 / c0, 2), c1 / c0 >= 2.0, "centroid end/start >= 2")
    pc = periodic_clicks(y, midi_to_hz(55), 0.3, 4.9)
    rep.check("crescendo clicks (layer morph, pitch-synchronous)", len(pc), len(pc) == 0, "0 frames > 10 dB", str(pc[:3]))
    rep.check("crescendo clicks (core find_clicks)", len(find_clicks(y)), len(find_clicks(y)) == 0, "== 0")

    # ---------------------------------------------------------------- staccato: short; marcato: accented
    y = inst.render([NE(55, 0.0, 1.0, 100, "staccato")], seed=9)
    tt, lk = loudness_curve(y, 0.05, 0.01)
    above = tt[lk > lk.max() - 20]
    rep.check("staccato is short", round(float(above[-1] - above[0]), 3), above[-1] - above[0] <= 0.6, "-20 dB length <= 0.6 s")
    ys = inst.render([NE(55, 0.0, 1.5, 96, "sustain", params={"player": 0})], seed=9)
    ym = inst.render([NE(55, 0.0, 1.5, 96, "marcato", params={"player": 0})], seed=9)

    def acc(y):
        tt, lk = loudness_curve(y, 0.05, 0.01)
        return float(lk[(tt < 0.25)].max() - np.median(lk[(tt > 0.6) & (tt < 1.4)]))
    rep.check("marcato accent (attack over body)", round(acc(ym) - acc(ys), 2), acc(ym) - acc(ys) >= 2.5,
              ">= 2.5 dB more than sustain", f"sustain {acc(ys):.1f}, marcato {acc(ym):.1f}")

    # ---------------------------------------------------------------- section model
    chord = [NE(50, 0.0, 1.0, 90, "sustain"), NE(57, 0.0, 1.0, 90, "sustain"), NE(62, 0.0, 1.0, 90, "sustain")]
    vs = inst._allocate(sorted(chord, key=lambda e: (e.start, e.pitch)))
    alloc = {v.e.pitch: v.player for v in vs}
    rep.check("chord voicing: top=1st tenor, bottom=bass trombone", str(alloc), alloc == {62: 0, 57: 1, 50: 2})
    y1 = inst.render([NE(57, 0.0, 2.0, 96, "sustain")], seed=10)
    y3 = inst.render([NE(57, 0.0, 2.0, 96, "sustain", params={"players": 3})], seed=10)
    gain = lufs_momentary_max(y3) - lufs_momentary_max(y1)
    rep.check("a3 unison louder than solo", round(gain, 2), 2.0 <= gain <= 6.0, "+2..+6 dB")
    m = measure_f0(y3, midi_to_hz(57), t0=0.2, t1=1.9, method="yin")
    ms = measure_f0(y3, midi_to_hz(57), t0=0.2, t1=1.9)
    rep.check("a3 unison pitch (player mean, YIN)", round(m["cents"], 2), abs(m["cents"]) <= 5.0, "|c| <= 5",
              f"spectral peak {ms['cents']:+.2f}")
    try:
        inst.render([NE(57, 0.0, 1.0, 96, "sustain", params={"players": 3}), NE(50, 0.5, 1.0, 96, "sustain")])
        rep.check("a3 + another note rejected (player polyphony)", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check("a3 + another note rejected (player polyphony)", True, True, "PlayabilityError")
    try:
        inst.render([NE(33, 0.0, 1.0, 96, "sustain")])
        rep.check("below Bb1 rejected", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check("below Bb1 rejected", True, True, "PlayabilityError")

    # ---------------------------------------------------------------- loudest chord with a3 doubling at ff
    y = inst.render([NE(46, 0.0, 2.0, 127, "marcato"), NE(53, 0.0, 2.0, 127, "marcato"), NE(58, 0.0, 2.0, 127, "marcato")], seed=12)
    rep.check("peak ff marcato chord", round(peak_db(y), 2), peak_db(y) < -1.0, "< -1 dBFS")

    # ---------------------------------------------------------------- speed: 2 minutes of dense part-writing
    rng = np.random.default_rng(5)
    evs = []
    t = 0.0
    while t < 120.0:
        kind = rng.integers(0, 3)
        if kind == 0:     # chorale chord, 2.5 s
            root = int(rng.choice([45, 46, 48, 50, 52, 53]))
            for k, iv in enumerate((0, 7, 12)):
                evs.append(NE(root + iv + (3 if k == 2 else 0), t, 2.45, float(rng.uniform(50, 110)), "sustain"))
            t += 2.5
        elif kind == 1:   # staccato 8ths in octaves
            for j in range(8):
                p = int(rng.choice([45, 48, 50, 53, 55]))
                evs.append(NE(p, t + j * 0.3125, 0.2, 100, "staccato"))
                evs.append(NE(p + 12, t + j * 0.3125, 0.2, 100, "staccato"))
            t += 2.5
        else:             # legato line + held bass
            evs.append(NE(38, t, 2.45, 105, "marcato"))
            ps = [62, 65, 67, 69]
            for j, p in enumerate(ps):
                evs.append(NE(p, t + j * 0.625, 0.625, 110, "legato"))
            t += 2.5
    t0 = time.time()
    y = inst.render(evs, seed=1)
    dt = time.time() - t0
    rep.check("render 2 min dense writing", round(dt, 1), dt < 40.0, "< 40 s", f"{len(evs)} notes")
    rep.check("dense render peak", round(peak_db(y), 2), peak_db(y) < -1.0, "< -1 dBFS")
    cl = find_clicks(y)
    rep.check("dense render: core find_clicks", len(cl), len(cl) <= 3, "<= 3 (hard-tongued ff staccato attacks may score)",
              str([(round(t, 2), round(x, 1)) for t, x in cl[:4]]))


# ====================================================================================================
# The one-player ids: trombone_alto, trombone_tenor, trombone_bass
# ====================================================================================================
SOLO_IDS = ("trombone_alto", "trombone_tenor", "trombone_bass")
SOLO_VELS = (20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120, 127)
# the three parts in the finale of Beethoven's Fifth (read from the CC0 MuseScore edition in
# music/pieces/beethoven-5/source/musescore-7878515): lowest and highest note
FINALE_RANGE = {"trombone_alto": (56, 77), "trombone_tenor": (48, 69), "trombone_bass": (41, 60)}


class Prefixed:
    """A Report whose rows carry the instrument id."""

    def __init__(self, rep, prefix):
        self.rep, self.prefix = rep, prefix

    def check(self, name, *a, **k):
        return self.rep.check(self.prefix + name, *a, **k)

    def info(self, name, *a, **k):
        return self.rep.info(self.prefix + name, *a, **k)


def solo_checks(rep, sid):
    from trombones_solo_measure import (attack_time, band_share_db as band, centroid as cen, envelope_shift,
                                        ff_residual, hnr_db, pooled_envelope)
    inst = create(sid)
    sp = inst.spec
    lo, hi = sp.lo, sp.hi
    mid = (lo + hi) // 2
    arts = ["sustain", "legato", "marcato", "staccato"]

    # ---------------------------------------------------------------- contract battery
    standard_battery(rep, inst, pitched=arts, sustained=["sustain", "legato"], reference_art="sustain")
    for art, dur, lim in (("staccato", 0.25, 6.0), ("marcato", 2.0, 6.0)):      # a staccato as it is written: short
        v = {p: lufs_momentary_max(inst.render([NE(p, 0.0, dur, 96, art)], seed=2)) for p in range(lo, hi + 1, 3)}
        arr = np.array(list(v.values()))
        rep.check(f"loudness spread {art}", round(float(arr.max() - arr.min()), 2), arr.max() - arr.min() <= lim,
                  f"<= {lim} dB", f"median {np.median(arr):.1f} LUFS, {dur} s events")

    # ---------------------------------------------------------------- every semitone: pitch
    for art, seeds, vels in (("sustain", (1,), (96,)), ("staccato", (1, 2), (60, 96, 120))):
        worst, where = 0.0, ""
        for p in range(lo, hi + 1):
            for seed in seeds:
                for vel in vels:
                    y = inst.render([NE(p, 0.0, 1.0, vel, art)], seed=seed)
                    t0, t1 = (0.03, 0.6) if art == "staccato" else (0.12, 1.0)
                    c = abs(measure_f0(y, midi_to_hz(p), t0=t0, t1=min(t1, len(y) / SR))["cents"])
                    if c > worst:
                        worst, where = c, f"{midi_to_name(p)} vel {vel} seed {seed}"
        rep.check(f"pitch at every semitone {art}", round(worst, 2), worst <= 5.0, "|c| <= 5",
                  f"worst at {where}; {hi - lo + 1} semitones x {len(vels)} velocities x {len(seeds)} seeds")

    # ---------------------------------------------------------------- every semitone: louder with velocity
    for art, dur in (("sustain", 2.0), ("staccato", 0.25)):
        worst, where, spans = 99.0, "", []
        for p in range(lo, hi + 1):
            L = [lufs_momentary_max(inst.render([NE(p, 0.0, dur, v, art)], seed=1)) for v in SOLO_VELS]
            st = np.diff(L)
            i = int(np.argmin(st))
            if st[i] < worst:
                worst, where = float(st[i]), f"{midi_to_name(p)} vel {SOLO_VELS[i]} -> {SOLO_VELS[i + 1]}"
            spans.append(L[-1] - L[0])
        rep.check(f"loudness rises with velocity at every semitone {art}", round(worst, 2), worst > 0.0,
                  "smallest step > 0 dB", f"at {where}; {hi - lo + 1} semitones x {len(SOLO_VELS)} velocities; "
                  f"vel 20 -> 127: {min(spans):.1f}..{max(spans):.1f} dB")

    # ---------------------------------------------------------------- timbre versus dynamic
    for p in sorted({int(round(lo + f * (hi - lo))) for f in (0.25, 0.5, 0.75)}):
        vels = (30, 60, 96, 115, 127)
        ys = [inst.render([NE(p, 0.0, 2.0, vel, "sustain")], seed=3) for vel in vels]
        cs = [cen(y) for y in ys]
        ls = [lufs_momentary_max(y) for y in ys]
        rep.check(f"centroid rises with dynamic {midi_to_name(p)}", " ".join(f"{c:.0f}" for c in cs),
                  all(b >= a - 25 for a, b in zip(cs, cs[1:])), "non-decreasing (25 Hz tol)", f"vel {vels}")
        db = ls[-1] - ls[2]
        up = band(ys[-1], 2000, 8000) - band(ys[2], 2000, 8000)
        rep.check(f"ff brightens faster than it gets louder {midi_to_name(p)}", round(float(up), 1), up >= db + 2.0,
                  "2-8 kHz share rises >= 2 dB more than the level (vel 96->127)",
                  f"level +{db:.1f} dB, centroid x{cs[-1] / cs[2]:.2f}")
        b30, b120 = band(ys[0], 1000, 3000), band(inst.render([NE(p, 0.0, 2.0, 120, "sustain")], seed=3), 1000, 3000)
        rep.check(f"1-3 kHz share pp -> ff {midi_to_name(p)}", round(b120 - b30, 1), b120 - b30 >= 6.0, ">= +6 dB",
                  f"vel30 {b30:.1f} dB, vel120 {b120:.1f} dB of total")

    # ---------------------------------------------------------------- ff: the sustain against the real ff shorts
    # (bands 3-5 and 5-8 kHz scaled with the formant shift; the short note's body is 3 dB brighter by design)
    probes = list(range(lo + 1, hi + 1, 4))
    res = np.asarray([ff_residual(inst, p, sp.shift) for p in probes])
    med, low = np.median(res, axis=0), res.min(axis=0)
    rep.check("ff sustain vs real ff short notes, 3-5 kHz (median)", round(float(med[0]), 1), -7.0 <= med[0] <= 2.0,
              "-7..+2 dB (target -3)", f"worst note {low[0]:.1f} dB; {len(probes)} notes, vel 121")
    rep.check("ff sustain vs real ff short notes, 5-8 kHz (median)", round(float(med[1]), 1), -8.0 <= med[1] <= 2.0,
              "-8..+2 dB (target -3)", f"worst note {low[1]:.1f} dB")
    rep.check("ff sustain vs real ff short notes: worst note", round(float(low.min()), 1), low.min() >= -12.0, ">= -12 dB",
              midi_to_name(probes[int(np.argmin(res.min(axis=1)))]))
    inst.use_shock = False
    res0 = np.asarray([ff_residual(inst, p, sp.shift) for p in probes])
    inst.use_shock = True
    rep.info("the same without the shock partials (median 3-5 / 5-8 kHz)",
             f"{np.median(res0[:, 0]):.1f} / {np.median(res0[:, 1]):.1f}", f"worst note {res0.min():.1f} dB")
    r = 2.0 ** (sp.shift / 12.0)
    for p in (FINALE_RANGE[sid][0] + 5, FINALE_RANGE[sid][1] - 5):
        y = inst.render([NE(p, 0.0, 2.0, 121, "sustain")], seed=3)
        h = hnr_db(y, midi_to_hz(p), 3000 * r, 8000 * r)
        rep.check(f"ff upper partials are harmonic {midi_to_name(p)}", round(h, 1), h >= 12.0, "HNR 3-8 kHz >= 12 dB")
    # nothing synthesised above 10 kHz: the top note's 19-24 kHz is the transposed recording's own breath noise
    y = inst.render([NE(hi, 0.0, 2.0, 127, "sustain")], seed=3)
    inst.use_shock = False
    y0 = inst.render([NE(hi, 0.0, 2.0, 127, "sustain")], seed=3)
    inst.use_shock = True
    a, a0 = band(y, 19000, 24000), band(y0, 19000, 24000)
    rep.check(f"no aliasing / ultrasonic junk {midi_to_name(hi)} vel127", round(a, 1), a < -50.0 and a - a0 < 1.0,
              "19-24 kHz < -50 dB of total, and the shock partials add < 1 dB there", f"without them {a0:.1f} dB")

    # ---------------------------------------------------------------- the horn's size: formants against the tenor
    tenor = inst if sid == "trombone_tenor" else create("trombone_tenor")
    common = list(range(45, 68, 2))             # notes all three ids have
    if sid != "trombone_tenor":
        sh = envelope_shift(pooled_envelope(inst, common), pooled_envelope(tenor, common))
        rep.check("formant shift against the tenor", sh, abs(sh - sp.shift) <= 1.0, f"{sp.shift:+.0f} +-1 semitones",
                  "spectral envelope pooled over A2..G4, least-squares shift")
        ratio = float(np.median([cen(inst.render([NE(p, 0.0, 2.0, 96, "sustain")], seed=3))
                                 / cen(tenor.render([NE(p, 0.0, 2.0, 96, "sustain")], seed=3)) for p in common]))
        ok = ratio >= 1.06 if sp.shift > 0 else ratio <= 0.94
        rep.check("centroid against the tenor at the same pitch", round(ratio, 3), ok,
                  ">= 1.06 (lighter, brighter)" if sp.shift > 0 else "<= 0.94 (broader, darker)", "median over A2..G4, vel 96")
    # the top of the range is a transposed recording: its formants must not ride up with the pitch
    inst.use_formant = False
    c_plain = cen(inst.render([NE(hi, 0.0, 2.0, 96, "sustain")], seed=3))
    inst.use_formant = True
    c_eq = cen(inst.render([NE(hi, 0.0, 2.0, 96, "sustain")], seed=3))
    rep.check(f"top note {midi_to_name(hi)}: formant EQ darkens the plain transposition", round(c_eq / c_plain, 3),
              c_eq / c_plain < 0.97, "centroid ratio < 0.97", f"{c_plain:.0f} -> {c_eq:.0f} Hz")

    # ---------------------------------------------------------------- the tongue: a plain note speaks at once
    ts, t6, ov = [], [], []
    for p in range(lo, hi + 1, 3):
        for rr in (0, 1):
            inst._force_rr = rr
            y = inst.render([NE(p, 0.0, 1.2, 110, "sustain")], seed=3)
            t3, o = attack_time(y)
            ts.append(t3)
            t6.append(attack_time(y, 6.0)[0])
            ov.append(o)
    inst._force_rr = None
    rep.check("ff sustain speaks (start to -3 dB of the body), median", round(float(np.median(ts)) * 1000), np.median(ts) <= 0.08,
              "<= 80 ms", f"max {max(ts) * 1000:.0f} ms over the range, both round robins, vel 110")
    rep.check("ff sustain speaks, slowest note (start to -6 dB)", round(float(max(t6)) * 1000), max(t6) <= 0.11, "<= 110 ms")
    rep.check("a plain note starts at its level, not above it", round(float(np.median(ov)), 2), np.median(ov) <= 2.0,
              "overshoot over the body: median <= 2 dB", f"max {max(ov):.1f} dB")
    ys = inst.render([NE(mid, 0.0, 1.5, 96, "sustain")], seed=9)
    ym = inst.render([NE(mid, 0.0, 1.5, 96, "marcato")], seed=9)

    def acc(y):
        tt, lk = loudness_curve(y, 0.05, 0.01)
        return float(lk[(tt < 0.25)].max() - np.median(lk[(tt > 0.6) & (tt < 1.4)]))
    rep.check("marcato accent (attack over body)", round(acc(ym) - acc(ys), 2), acc(ym) - acc(ys) >= 1.5,
              ">= 1.5 dB more than a plain note (which is tongued too)", f"sustain {acc(ys):.1f}, marcato {acc(ym):.1f}")
    y = inst.render([NE(mid, 0.0, 1.0, 100, "staccato")], seed=9)
    tt, lk = loudness_curve(y, 0.05, 0.01)
    above = tt[lk > lk.max() - 20]
    rep.check("staccato is short", round(float(above[-1] - above[0]), 3), above[-1] - above[0] <= 0.6, "-20 dB length <= 0.6 s")
    # a fanfare in the finale's rhythm (half = 84): dotted quarter, eighth, two quarters, repeated, ff
    q = 60.0 / 168.0
    fan, t = [], 0.2
    for _bar in range(4):
        for dur in (1.5, 0.5, 1.0, 1.0):
            fan.append(NE(mid + (0 if len(fan) % 4 else 4), t, dur * q * 0.92, 121, "sustain" if dur > 0.5 else "staccato"))
            t += dur * q
    y = inst.render(fan, seed=4)
    tt, lk = loudness_curve(y, 0.1, 0.01)
    pk = np.asarray([lk[(tt >= e.start) & (tt < e.start + max(0.12, e.duration))].max() for e in fan if e.articulation == "sustain"])
    rep.check("fanfare: every tongued note reaches its level", round(float(pk.max() - pk.min()), 2), pk.max() - pk.min() <= 3.0,
              "spread of the notes' peaks <= 3 dB", f"{len(pk)} notes at q = {q:.3f} s")
    cl = find_clicks(y)
    rep.check("fanfare: core find_clicks", len(cl), len(cl) <= 2, "<= 2 (hard-tongued ff attacks may score)",
              str([(round(t, 2), round(x, 1)) for t, x in cl[:4]]))

    # ---------------------------------------------------------------- legato: clean slur, no gap, no smear
    pa, pb, pc = mid, mid + 3, mid - 2
    seq = [NE(pa, 0.2, 0.8, 90, "legato"), NE(pb, 1.0, 0.8, 90, "legato"), NE(pc, 1.8, 1.0, 90, "legato")]
    y = inst.render(seq, seed=6)
    tt, lk = loudness_curve(y, 0.05, 0.005)
    for tj, (p0, p1) in ((1.0, (pa, pb)), (1.8, (pb, pc))):
        pre = np.median(lk[(tt > tj - 0.25) & (tt < tj - 0.08)])
        dip = lk[(tt > tj - 0.04) & (tt < tj + 0.06)].min()
        rep.check(f"legato junction t={tj}: level dip", round(float(pre - dip), 2), 0.0 <= pre - dip <= 6.0,
                  "0..6 dB (soft tongue, no gap)")
        post = np.median(lk[(tt > tj + 0.1) & (tt < tj + 0.4)])
        rep.check(f"legato junction t={tj}: no bump", round(float(post - pre), 2), abs(post - pre) <= 3.0, "|after - before| <= 3 dB")
        seg = y.mean(axis=1)[int((tj + 0.12) * SR): int((tj + 0.42) * SR)]
        f, P = signal.welch(seg, SR, nperseg=4096)
        fo, fn = midi_to_hz(p0), midi_to_hz(p1)

        def harm_db(f0, other):
            ks = [k for k in (1, 2, 3, 4) if all(abs(k * f0 / (j * other) - 1) > 0.03 for j in range(1, 9))]
            return 10 * np.log10(sum(P[(f > k * f0 * 0.985) & (f < k * f0 * 1.015)].sum() for k in ks) + 1e-30)
        gone = harm_db(fn, fo) - harm_db(fo, fn)
        rep.check(f"legato junction t={tj}: old note gone", round(float(gone), 1), gone >= 20.0,
                  "new-pitch harmonics >= 20 dB above old 120..420 ms later (no smear)")
        m = measure_f0(y, fn, t0=tj + 0.06, t1=tj + 0.5)
        rep.check(f"legato new note in tune t={tj}", round(m["cents"], 2), abs(m["cents"]) <= 5.0, "|c| <= 5 from 60 ms")
    pcs = []
    for (p0, a0, b0) in ((pa, 0.25, 1.0), (pb, 1.0, 1.8), (pc, 1.8, 2.75)):
        pcs += periodic_clicks(y, midi_to_hz(p0), a0, b0, skip=(1.0, 1.8))
    rep.check("legato phrase clicks (pitch-synchronous scan)", len(pcs), len(pcs) == 0, "0 frames > 10 dB", str(pcs[:3]))
    rep.check("legato phrase clicks (core find_clicks)", len(find_clicks(y)), len(find_clicks(y)) == 0, "== 0")

    # ---------------------------------------------------------------- long notes: loop seams, ff partials, crescendo
    for vel, name in ((100, "f"), (124, "ff")):
        y = inst.render([NE(mid, 0.0, 9.0, vel, "sustain")], seed=8)
        tt, lk = loudness_curve(y, 0.4, 0.05)
        body = lk[(tt > 0.6) & (tt < 8.6)]
        rep.check(f"9 s {name} sustain: level steady (loops)", round(float(body.max() - body.min()), 2),
                  body.max() - body.min() <= 3.0, "max-min <= 3 dB")
        pcs = periodic_clicks(y, midi_to_hz(mid), 0.3, 8.9)
        rep.check(f"9 s {name} sustain: no clicks at loop seams (pitch-synchronous)", len(pcs), len(pcs) == 0,
                  "0 frames > 10 dB", str(pcs[:3]))
        rep.check(f"9 s {name} sustain: core find_clicks", len(find_clicks(y)), len(find_clicks(y)) == 0, "== 0")
        if name == "ff":
            hf = signal.sosfilt(signal.butter(4, [3000 * r, 8000 * r], "bandpass", fs=SR, output="sos"), y, axis=0)
            tt, lh = loudness_curve(hf, 0.4, 0.05)
            hb = lh[(tt > 0.6) & (tt < 8.6)]
            rep.check("9 s ff sustain: 3-8 kHz level steady (shock partials across the loops)", round(float(hb.max() - hb.min()), 2),
                      hb.max() - hb.min() <= 6.0, "max-min <= 6 dB")
    y = inst.render([NE(mid, 0.0, 9.0, 45, "sustain")], seed=8)
    rep.check("9 s pp sustain: core find_clicks", len(find_clicks(y)), len(find_clicks(y)) == 0, "== 0")
    y = inst.render([NE(mid, 0.0, 5.0, 127, "sustain", expr=[[0.0, 0.12], [4.5, 1.0], [5.0, 1.0]])], seed=8)
    tt, lk = loudness_curve(y, 0.4, 0.05)
    seg = lk[(tt > 0.5) & (tt < 4.6)]
    drops = float(np.max(np.maximum.accumulate(seg) - seg))
    rep.check("crescendo pp->ff: monotone level", round(drops, 2), drops <= 1.5, "largest drop <= 1.5 dB")
    rep.check("crescendo range", round(float(seg[-1] - seg[0]), 1), seg[-1] - seg[0] >= 18.0, ">= 18 dB")
    c0, c1 = cen(y, 0.5, 1.2), cen(y, 4.0, 4.8)
    rep.check("crescendo brightens", round(c1 / c0, 2), c1 / c0 >= 1.8, "centroid end/start >= 1.8")
    pcs = periodic_clicks(y, midi_to_hz(mid), 0.3, 4.9)
    rep.check("crescendo clicks (layer morph, pitch-synchronous)", len(pcs), len(pcs) == 0, "0 frames > 10 dB", str(pcs[:3]))
    rep.check("crescendo clicks (core find_clicks)", len(find_clicks(y)), len(find_clicks(y)) == 0, "== 0")

    # ---------------------------------------------------------------- one player
    for name, evs in (("two notes at once", [NE(mid, 0.0, 1.0, 96, "sustain"), NE(mid + 4, 0.5, 1.0, 96, "sustain")]),
                      ("params.players = 2", [NE(mid, 0.0, 1.0, 96, "sustain", params={"players": 2})]),
                      ("below the range", [NE(lo - 1, 0.0, 1.0, 96, "sustain")])):
        try:
            inst.render(evs)
            rep.check(f"{name} rejected", False, False, "PlayabilityError")
        except PlayabilityError:
            rep.check(f"{name} rejected", True, True, "PlayabilityError")
    y = inst.render([NE(mid, 0.0, 1.5, 100, "sustain")], seed=2)
    bal = 10 * np.log10(np.mean(y[:, 0].astype(np.float64) ** 2) / np.mean(y[:, 1].astype(np.float64) ** 2))
    rep.info("left/right balance of one note (the recording's own image, no seat)", round(float(bal), 2), "dB")

    # ---------------------------------------------------------------- the finale's part: range, every articulation
    flo, fhi = FINALE_RANGE[sid]
    ok = True
    try:
        for p in (flo, fhi):
            for art in arts:
                yy = inst.render([NE(p, 0.0, 0.4, 121, art)], seed=5)
                ok = ok and bool(np.isfinite(yy).all()) and peak_db(yy) > -40.0
    except PlayabilityError:
        ok = False
    rep.check(f"finale part {midi_to_name(flo)}..{midi_to_name(fhi)} playable in every articulation", ok, ok,
              f"inside {midi_to_name(lo)}..{midi_to_name(hi)}")

    # ---------------------------------------------------------------- speed: a minute of the finale's writing, ff
    rng = np.random.default_rng(5)
    evs, t = [], 0.0
    scale = [p for p in range(flo, fhi + 1) if (p - 60) % 12 in (0, 2, 4, 5, 7, 9, 11)]
    while t < 60.0:
        kind = int(rng.integers(0, 3))
        if kind == 0:       # four quarter notes
            for _ in range(4):
                evs.append(NE(int(rng.choice(scale)), t, q * 0.9, 121, "sustain"))
                t += q
        elif kind == 1:     # a whole note with an accent
            evs.append(NE(int(rng.choice(scale)), t, 4 * q * 0.97, 124, "marcato"))
            t += 4 * q
        else:               # dotted rhythm
            for dur in (1.5, 0.5, 2.0):
                evs.append(NE(int(rng.choice(scale)), t, dur * q * 0.9, 118, "sustain" if dur > 0.5 else "staccato"))
                t += dur * q
    t0 = time.time()
    y = inst.render(evs, seed=1)
    dt = time.time() - t0
    rep.check("render 1 min of the finale's writing at ff", round(dt, 1), dt < 40.0, "< 40 s", f"{len(evs)} notes")
    rep.check("finale writing: peak", round(peak_db(y), 2), peak_db(y) < -1.0, "< -1 dBFS")
    cl = find_clicks(y)
    rep.check("finale writing: core find_clicks", len(cl), len(cl) <= 3, "<= 3 (hard-tongued ff attacks may score)",
              str([(round(t, 2), round(x, 1)) for t, x in cl[:4]]))


def _run(name: str) -> list[dict]:
    rep = Report(name)
    if name == "trombones":
        section_checks(rep)
    else:
        solo_checks(Prefixed(rep, name + ": "), name)
    return rep.rows


def main():
    from concurrent.futures import ProcessPoolExecutor
    names = [a for a in sys.argv[1:] if not a.startswith("-")] or ["trombones", *SOLO_IDS]
    rep = Report("trombones")
    with ProcessPoolExecutor(max_workers=2) as ex:
        for rows in ex.map(_run, names):
            rep.rows += rows
    full = names == ["trombones", *SOLO_IDS]
    rep.finish(HERE / "test_results.json" if full else None)


if __name__ == "__main__":
    main()
