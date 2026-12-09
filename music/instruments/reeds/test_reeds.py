"""Tests for the reeds folder (accordion, harmonica, bagpipe). Run from the repo root:

    python music/instruments/reeds/test_reeds.py            # exit 0 = pass; writes test_results.json
    python music/instruments/reeds/test_reeds.py bagpipe    # one id (test_results.json is then not complete)

Per id: the standard battery (core.testkit), then pitch at EVERY key, the level of every key, a velocity ladder
(no step down), a 12 s held note (steady level, no click at a loop seam, pitch), swells, releases, polyphony
limits, and what is special to the instrument (musette, vibrato, bends, joined lines, the two chanter takes,
the drones, the chanter's own scale).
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
                           peak_db, pitch_track_yin, release_report, spectral_centroid)
from core.events import NoteEvent  # noqa: E402
from core.instrument import PlayabilityError  # noqa: E402
from core.testkit import Report, standard_battery  # noqa: E402
from core.theory import midi_to_hz, midi_to_name  # noqa: E402

import instrument as I  # noqa: E402
import reeds_dsp as D  # noqa: E402
import reeds_takes as T  # noqa: E402

N = NoteEvent
VELS = (16, 32, 48, 64, 80, 96, 112, 127)


def prefixed_battery(rep: Report, inst, prefix: str, **kw):
    k = len(rep.rows)
    standard_battery(rep, inst, **kw)
    for r in rep.rows[k:]:
        r["check"] = prefix + r["check"]


def cents_of(y, pitch, t0=0.12, t1=None):
    return measure_f0(y, midi_to_hz(pitch), t0=t0, t1=t1)["cents"]


def level_curve(y, t0, t1, win=0.4, hop=0.1):
    t, lk = loudness_curve(y, win, hop)
    sel = (t >= t0 + win / 2) & (t <= t1 - win / 2)
    return lk[sel]


def rejects(inst, notes) -> bool:
    try:
        inst.render(notes)
    except PlayabilityError:
        return True
    return False


def every_key(rep: Report, inst, pre: str, keys, art="sustain", params=None, label="", dur=1.5):
    """Pitch (+-5 cents) and level (-20 +-2 LUFS, velocity 96) at every key."""
    cs, lv = {}, {}
    for k in keys:
        y = inst.render([N(k, 0.0, dur, 96, art, params=dict(params or {}))], seed=1)
        cs[k] = cents_of(y, k, 0.12, dur)
        lv[k] = lufs_momentary_max(y)
    cw = max(cs, key=lambda k: abs(cs[k]))
    rep.check(f"{pre}pitch at every key{label}: worst |cents|", round(abs(cs[cw]), 2), abs(cs[cw]) <= 5.0, "<= 5",
              f"{len(cs)} keys {midi_to_name(min(keys))}..{midi_to_name(max(keys))}, worst at {midi_to_name(cw)} ({cs[cw]:+.2f})")
    v = np.array(list(lv.values()))
    lo, hi = min(lv, key=lv.get), max(lv, key=lv.get)
    rep.check(f"{pre}level at every key{label}: spread", round(float(v.max() - v.min()), 2), v.max() - v.min() <= 4.0,
              "<= 4 dB", f"min {midi_to_name(lo)} {v.min():.1f} / max {midi_to_name(hi)} {v.max():.1f} LUFS")
    rep.check(f"{pre}level at every key{label}: worst distance from -20", round(float(np.abs(v + 20).max()), 2),
              np.abs(v + 20).max() <= 2.0, "<= 2 dB")
    return cs, lv


def velocity_ladder(rep: Report, inst, pre: str, key: int, art="sustain", params=None, label=""):
    vals, cen = [], []
    for v in VELS:
        y = inst.render([N(key, 0.0, 2.0, v, art, params=dict(params or {}))], seed=3)
        vals.append(lufs_momentary_max(y))
        cen.append(spectral_centroid(y[int(0.5 * SR): int(1.8 * SR)]))
    steps = np.diff(vals)
    rep.check(f"{pre}velocity ladder {midi_to_name(key)}{label}: smallest step", round(float(steps.min()), 2),
              steps.min() > 0.3, "> 0.3 dB (rising, no step down)",
              " ".join(f"v{v}:{x:.1f}" for v, x in zip(VELS, vals)))
    rep.info(f"{pre}velocity table {midi_to_name(key)}{label} (LUFS M-max)", " ".join(f"{x:.1f}" for x in vals),
             "velocities " + " ".join(str(v) for v in VELS))
    rep.info(f"{pre}brightness {midi_to_name(key)}{label} (centroid Hz)", " ".join(f"{x:.0f}" for x in cen))
    return vals, cen


def held_note(rep: Report, inst, pre: str, key: int, art="sustain", params=None, dur=12.0, level_tol=1.5, label=""):
    y = inst.render([N(key, 0.0, dur, 96, art, params=dict(params or {}))], seed=5)
    lk = level_curve(y, 0.6, dur - 0.1)
    swing = float(lk.max() - lk.min())
    rep.check(f"{pre}held {dur:.0f} s {midi_to_name(key)}{label}: level swing", round(swing, 2), swing <= level_tol,
              f"<= {level_tol} dB (400 ms windows)")
    cl = [c for c in find_clicks(y[: int((dur - 0.05) * SR)]) if c[0] > 0.3]
    rep.check(f"{pre}held {dur:.0f} s {midi_to_name(key)}{label}: clicks", len(cl), len(cl) == 0, "none",
              str([(round(t, 3), round(d, 1)) for t, d in cl[:4]]))
    c = cents_of(y, key, 2.0, dur - 0.2)
    rep.check(f"{pre}held {dur:.0f} s {midi_to_name(key)}{label}: pitch after 2 s", round(c, 2), abs(c) <= 5.0, "|c| <= 5")
    return y


def swell(rep: Report, inst, pre: str, key: int, art="sustain", params=None, want_brighter=True):
    y = inst.render([N(key, 0.0, 5.0, 120, art, expr=[[0.0, 0.1], [4.0, 1.0], [5.0, 1.0]], params=dict(params or {}))], seed=6)
    t, lk = loudness_curve(y, 0.4, 0.1)
    a = float(lk[np.argmin(np.abs(t - 0.5))])
    b = float(lk[np.argmin(np.abs(t - 4.5))])
    want = 10.0 * inst.LEVEL_EXP          # the pressure law gives 13.4 dB x LEVEL_EXP between these two moments
    rep.check(f"{pre}swell expr 0.1 -> 1 on {midi_to_name(key)}: rise", round(b - a, 2), b - a >= want, f">= {want:.0f} dB")
    seg = lk[(t >= 0.5) & (t <= 4.0)]
    back = float(np.max(np.maximum.accumulate(seg) - seg))
    rep.check(f"{pre}swell on {midi_to_name(key)}: largest step back", round(back, 2), back <= 1.0, "<= 1 dB")
    c0 = spectral_centroid(y[int(0.4 * SR): int(1.2 * SR)])
    c1 = spectral_centroid(y[int(4.1 * SR): int(4.9 * SR)])
    if want_brighter:
        rep.check(f"{pre}swell on {midi_to_name(key)}: gets brighter", round(c1 / c0, 3), c1 > c0 * 1.03, "centroid ratio > 1.03")
    else:
        rep.check(f"{pre}swell on {midi_to_name(key)}: colour unchanged", round(c1 / c0, 3), abs(c1 / c0 - 1) < 0.06, "ratio 1 +- 0.06")
    cl = [c for c in find_clicks(y) if 0.3 < c[0] < 4.9]
    rep.check(f"{pre}swell on {midi_to_name(key)}: clicks", len(cl), len(cl) == 0, "none")


def release_everywhere(rep: Report, inst, pre: str, keys, art="sustain", params=None):
    worst_end, worst_rise, t30 = -200.0, 0.0, {}
    for k in keys:
        y = inst.render([N(k, 0.0, 1.0, 110, art, params=dict(params or {}))], seed=7)
        r = release_report(y, 1.0)
        worst_end, worst_rise = max(worst_end, r["end_level_dbfs"]), max(worst_rise, r["max_rise_db"])
        t, e = D.env_db(y.mean(axis=1), 0.01, 0.001)
        ref = float(np.median(e[(t > 0.8) & (t < 0.98)]))
        below = np.nonzero((t > 1.0) & (e < ref - 30.0))[0]
        t30[k] = float(t[below[0]] - 1.0) if len(below) else float("nan")
    rep.check(f"{pre}release at {len(keys)} keys: loudest buffer end", round(worst_end, 1), worst_end < -70.0, "< -70 dBFS")
    rep.check(f"{pre}release at {len(keys)} keys: largest re-swell", round(worst_rise, 2), worst_rise < 4.0, "< 4 dB")
    rep.info(f"{pre}release: seconds to fall 30 dB", " ".join(f"{midi_to_name(k)}:{v:.3f}" for k, v in t30.items()))


# ================================================================================================ accordion
def test_accordion(rep: Report):
    pre = "accordion: "
    inst = I.INSTRUMENTS["accordion"]()
    t = time.time()
    prefixed_battery(rep, inst, pre, pitched=["sustain", "marcato"], sustained=["sustain", "legato"])
    rep.info(pre + "time: battery (s)", round(time.time() - t, 1))
    rep.info(pre + "limiter gain reduction in the last render (dB)", round(inst.last_gr_db, 2))
    lo, hi = inst.ranges["sustain"]
    keys = list(range(lo, hi + 1))
    every_key(rep, inst, pre, keys)
    # musette: the LOWER reed of every pair is the one in tune (a wet accordion's pitch is a pair, not a line)
    worst_lo, lv, far = 0.0, [], 0.0
    cur = inst.cal["musette"]
    mk = list(range(40, 101, 6))
    for k in mk:
        y = inst.render([N(k, 0.0, 5.0, 96, params={"musette": True})], seed=1)
        tr = T.two_reeds(y.mean(axis=1), midi_to_hz(k), 0.6, 4.9)
        lv.append(lufs_momentary_max(y))
        if tr is None:
            worst_lo = far = 99.0
            continue
        worst_lo = max(worst_lo, abs(tr[0]))
        far = max(far, abs((tr[1] - tr[0]) - (cur["a4"] + cur["slope"] * (k - 69))))
    rep.check(pre + f"musette at {len(mk)} keys E2..E7: lower reed worst |cents|", round(worst_lo, 2), worst_lo <= 5.0, "<= 5")
    rep.check(pre + f"musette at {len(mk)} keys: distance of the pair from the measured curve", round(far, 2), far <= 2.0, "<= 2 cents")
    rep.check(pre + f"musette at {len(mk)} keys: level against dry (-20 LUFS)", round(float(np.max(np.abs(np.array(lv) + 20))), 2),
              np.max(np.abs(np.array(lv) + 20)) <= 1.5, "<= 1.5 dB")
    # the keyboard is one instrument: partial envelopes of neighbouring keys, noise between the partials, and how
    # fast each reed speaks (the dataset mixes reed sets and playing from note to note; calibration evens it out)
    from reeds_calibrate import sdist, shape
    shapes, hiss, speak = [], {}, {}
    for k in keys:
        m = inst.render([N(k, 0.0, 2.5, 96)], seed=1).mean(axis=1).astype(np.float64)
        shapes.append(shape({"harm_db": T.harmonics(m, midi_to_hz(k), 1.0, 2.4)}))
        hiss[k] = T.between_partials(m, midi_to_hz(k), 1.0, 2.4)[1]
        tt, e = D.env_db(m, 0.02, 0.002)
        ref = float(np.median(e[(tt > 1.2) & (tt < 2.4)]))
        speak[k] = float(tt[np.nonzero(e > ref - 10.0)[0][0]]) + 0.01
    st = np.array([sdist(shapes[j - 1], shapes[j]) for j in range(1, len(shapes))])
    sm = inst.cal["smoothness"]
    rep.check(pre + "keyboard evenness: median step between neighbouring keys", round(float(np.median(st)), 2),
              np.median(st) <= 2.0, "<= 2.0 dB (partials 1..40, weighted RMS)",
              f"the dataset's first takes: {sm['first_takes_median_db']} dB")
    rep.check(pre + "keyboard evenness: 90th percentile step", round(float(np.percentile(st, 90)), 2),
              np.percentile(st, 90) <= 3.5, "<= 3.5 dB", f"the dataset's first takes: {sm['first_takes_p90_db']} dB")
    rep.info(pre + "keyboard evenness: largest step", round(float(st.max()), 2), f"at {midi_to_name(keys[1 + int(st.argmax())])}")
    hw = max(hiss, key=hiss.get)
    rep.check(pre + "noise between the partials above 4 kHz: worst key", round(hiss[hw], 1), hiss[hw] <= -38.0, "<= -38 dB re the note",
              f"at {midi_to_name(hw)}; median {np.median(list(hiss.values())):.1f} dB")
    mid = {k: v for k, v in speak.items() if k >= 48}
    sw = max(mid, key=mid.get)
    rep.check(pre + "speaking (to 10 dB under the held level) from C3 up: slowest key", round(mid[sw], 3), mid[sw] <= 0.10, "<= 0.10 s",
              f"at {midi_to_name(sw)}; median {np.median(list(mid.values())):.3f} s; E1 {speak[28]:.3f} s")
    for k in (36, 60, 84):
        velocity_ladder(rep, inst, pre, k)
    velocity_ladder(rep, inst, pre, 60, params={"musette": True}, label=" musette")
    for k in (31, 48, 69, 96):
        held_note(rep, inst, pre, k)
    swell(rep, inst, pre, 64)
    release_everywhere(rep, inst, pre, (28, 40, 52, 64, 76, 88, 100, 109))

    # speaking time: low reeds are slower than high ones (time from the note's start to 3 dB under the held level)
    sp = {}
    for k in (28, 36, 48, 60, 72, 96):
        y = inst.render([N(k, 0.0, 2.0, 96)], seed=1)
        tt, e = D.env_db(y.mean(axis=1), 0.02, 0.002)
        ref = float(np.median(e[(tt > 1.0) & (tt < 1.9)]))
        sp[k] = float(tt[np.nonzero(e > ref - 3.0)[0][0]]) + 0.01
    rep.check(pre + "speaking time: E1 slower than C4, C4 not faster than 15 ms", round(sp[28], 3),
              sp[28] > sp[60] and sp[60] > 0.015, "E1 > C4 > 0.015 s",
              " ".join(f"{midi_to_name(k)}:{v:.3f}" for k, v in sp.items()))
    soft = inst.render([N(60, 0.0, 1.5, 30)], seed=1)
    tt, e = D.env_db(soft.mean(axis=1), 0.02, 0.002)
    ref = float(np.median(e[(tt > 0.8) & (tt < 1.4)]))
    sp_soft = float(tt[np.nonzero(e > ref - 3.0)[0][0]]) + 0.01
    rep.check(pre + "speaking time: a soft C4 (velocity 30) speaks later than velocity 96", round(sp_soft - sp[60], 3),
              sp_soft - sp[60] >= 0.02, ">= 0.02 s (the recordings: pp takes about 0.1 s later than mf)")

    # polyphony
    chord = [N(p, 0.0, 2.0, 80) for p in (36, 43, 48, 52, 55, 60, 64, 67, 72, 76, 79, 84)]
    y = inst.render(chord, seed=2)
    rep.check(pre + "12-note chord renders, peak", round(peak_db(y), 2), peak_db(y) < -1.0, "< -1 dBFS")
    rep.info(pre + "12-note chord at velocity 80: limiter gain reduction (dB)", round(inst.last_gr_db, 2))
    rep.check(pre + "13 notes rejected", rejects(inst, chord + [N(88, 0.0, 2.0, 80)]), rejects(inst, chord + [N(88, 0.0, 2.0, 80)]))
    # chord and melody together: the melody's pitch survives in the mix
    ev = [N(p, 0.0, 3.0, 70) for p in (48, 55, 60, 64)] + [N(76, 0.5, 2.0, 100)]
    y = inst.render(ev, seed=2)
    c = cents_of(y, 76, 0.7, 2.4)
    rep.check(pre + "melody over a held chord: melody pitch", round(c, 2), abs(c) <= 5.0, "|c| <= 5")

    # musette: two reeds, the lower one in tune, the pair as far apart as the measured Hohner pairs
    cur = inst.cal["musette"]
    for k in (57, 69, 81):
        y = inst.render([N(k, 0.0, 4.0, 96, params={"musette": True})], seed=1)
        tr = T.two_reeds(y.mean(axis=1), midi_to_hz(k), 0.5, 3.9)
        want = cur["a4"] + cur["slope"] * (k - 69)
        ok = tr is not None and abs(tr[0]) <= 5.0 and abs((tr[1] - tr[0]) - want) <= 2.0
        rep.check(pre + f"musette {midi_to_name(k)}: two reeds", "none" if tr is None else f"{tr[0]:+.1f} / {tr[1]:+.1f} c",
                  ok, f"lower |c| <= 5, apart {want:.1f} +- 2 c", "" if tr is None else f"weaker reed {tr[2]:+.1f} dB")
    dry = inst.render([N(69, 0.0, 4.0, 96)], seed=1)
    rep.check(pre + "dry A4: one reed only", T.two_reeds(dry.mean(axis=1), 440.0, 0.5, 3.9) is None,
              T.two_reeds(dry.mean(axis=1), 440.0, 0.5, 3.9) is None)
    for name, share in (("tremolo", 0.7), ("swing", 0.35)):
        y = inst.render([N(69, 0.0, 6.0, 96, params={"musette": name})], seed=1)
        tr = T.two_reeds(y.mean(axis=1), 440.0, 0.5, 5.9)
        got = float("nan") if tr is None else tr[1] - tr[0]
        rep.check(pre + f"musette '{name}' A4: cents apart", round(got, 1), tr is not None and abs(got - share * cur["a4"]) <= 2.0,
                  f"{share * cur['a4']:.1f} +- 2")
    # staccato is short; marcato has an accent
    y = inst.render([N(64, 0.2, 0.5, 96, "staccato")], seed=1)
    tt, e = D.env_db(y.mean(axis=1), 0.02, 0.002)
    on = tt[np.nonzero(e > e.max() - 20)[0]]
    rep.check(pre + "staccato: sounding length", round(float(on[-1] - on[0]), 3), 0.04 < on[-1] - on[0] < 0.25, "0.04 .. 0.25 s")
    a = lufs_momentary_max(inst.render([N(64, 0.0, 1.0, 96, "marcato")], seed=1)[: int(0.4 * SR)])
    b = lufs_momentary_max(inst.render([N(64, 0.0, 1.0, 96, "sustain")], seed=1)[: int(0.4 * SR)])
    rep.check(pre + "marcato: accent over sustain (first 400 ms)", round(a - b, 2), 1.0 <= a - b <= 5.0, "1 .. 5 dB")
    # speed
    t = time.time()
    ev = [N(48 + (i * 5) % 30, 0.25 * i, 1.0, 90) for i in range(40)]
    y = inst.render(ev, seed=1)
    rep.info(pre + "speed: seconds of audio per second (40 notes, 4 voices)", round(len(y) / SR / (time.time() - t), 1))


# ================================================================================================ harmonica
def test_harmonica(rep: Report):
    pre = "harmonica: "
    inst = I.INSTRUMENTS["harmonica"]()
    t = time.time()
    prefixed_battery(rep, inst, pre, pitched=["sustain", "marcato"], sustained=["sustain", "legato"])
    rep.info(pre + "time: battery (s)", round(time.time() - t, 1))
    for model, (lo, hi) in (("chromatic", (48, 98)), ("diatonic", (60, 98))):
        keys = list(range(lo, hi + 1))
        every_key(rep, inst, pre, keys, params={"model": model}, label=f" ({model})")
        # nothing whistles beside the tone, and a key made from a neighbour has a colour between its neighbours
        from reeds_calibrate import band_ratio_db
        wh, R = {}, []
        for k in keys:
            y = inst.render([N(k, 0.0, 2.0, 96, params={"model": model, "vibrato": 0})], seed=1)
            w = T.whistles(y.mean(axis=1).astype(np.float64), midi_to_hz(k), 0.6, 1.9, over_db=-25.0)
            if w:
                wh[midi_to_name(k)] = w
            R.append(band_ratio_db(y, inst.tilt_fc(k)))
        rep.check(pre + f"{model}: keys with a whistle beside the tone (over -25 dB re the strongest partial)", len(wh), len(wh) == 0,
                  "none", str(wh)[:120] + " (the Super 64's G6 take held one at -12 dB: notched in calibration)")
        st = np.abs(np.diff(R))
        g = inst.cal["grading"][model]
        rep.check(pre + f"{model}: largest colour step between neighbouring keys", round(float(st.max()), 2), st.max() <= 2.0,
                  "<= 2 dB (band above 3 f0 against the band below)", f"before grading: {g['largest_step_before_db']} dB")
        have = sorted(int(k) for k in inst.cal["models"][model])
        far = max(min(abs(k - h) for h in have) for k in keys)
        rep.check(pre + f"{model}: farthest a key is read from its recording", far, far <= 2, "<= 2 semitones",
                  f"recorded: {' '.join(midi_to_name(k) for k in have)}")
        for k in ((55, 72, 91) if model == "chromatic" else (64, 84)):
            velocity_ladder(rep, inst, pre, k, params={"model": model}, label=f" {model}")
        held_note(rep, inst, pre, 67, params={"model": model, "vibrato": 0}, label=f" {model} no vibrato", level_tol=1.5)
        release_everywhere(rep, inst, pre + f"{model} ", (lo, 72, 84, hi), params={"model": model})
    held_note(rep, inst, pre, 76, params={"vibrato": 0}, label=" no vibrato")
    swell(rep, inst, pre, 72, params={"vibrato": 0})
    rep.check(pre + "diatonic rejects B3", rejects(inst, [N(59, 0.0, 1.0, 90, params={"model": "diatonic"})]),
              rejects(inst, [N(59, 0.0, 1.0, 90, params={"model": "diatonic"})]))
    rep.check(pre + "two notes at once rejected", rejects(inst, [N(60, 0.0, 1.0), N(64, 0.5, 1.0)]),
              rejects(inst, [N(60, 0.0, 1.0), N(64, 0.5, 1.0)]))

    # vibrato: the measured kind (level swing, a little pitch against it), and none when switched off
    for k in (60, 76):
        y = inst.render([N(k, 0.0, 4.0, 96, params={"vibrato": 1.0})], seed=1)
        m = y.mean(axis=1)
        tt, e = D.env_db(m, 0.03, 0.005)
        seg = e[(tt > 1.2) & (tt < 3.7)]
        p2p = float(np.percentile(seg, 97) - np.percentile(seg, 3))
        fs, _ = pitch_track_yin(y, midi_to_hz(k), 1.2, 3.7)
        c = 1200 * np.log2(fs / midi_to_hz(k))
        pp = float(np.percentile(c, 97) - np.percentile(c, 3))
        d = signal.detrend(seg)
        sp = np.abs(np.fft.rfft(d * np.hanning(len(d)), 8192))
        fr = np.fft.rfftfreq(8192, 0.005)
        sel = (fr > 2) & (fr < 10)
        rate = float(fr[sel][np.argmax(sp[sel])])
        want_pp = 2 * inst.vib_pitch_peak(k)
        rep.check(pre + f"vibrato 1.0 on {midi_to_name(k)}: level swing", round(p2p, 2), 4.0 <= p2p <= 9.0, "4 .. 9 dB peak to peak (measured takes: 6.5)")
        rep.check(pre + f"vibrato 1.0 on {midi_to_name(k)}: rate", round(rate, 2), 4.4 <= rate <= 5.6, "4.4 .. 5.6 Hz")
        rep.check(pre + f"vibrato 1.0 on {midi_to_name(k)}: pitch swing", round(pp, 2), 0.5 * want_pp <= pp <= 1.6 * want_pp,
                  f"{0.5 * want_pp:.1f} .. {1.6 * want_pp:.1f} cents peak to peak")
        cm = cents_of(y, k, 0.12, 3.9)
        rep.check(pre + f"vibrato 1.0 on {midi_to_name(k)}: mean pitch", round(cm, 2), abs(cm) <= 5.0, "|c| <= 5")
    y = inst.render([N(72, 0.0, 4.0, 96, params={"vibrato": 0})], seed=1)
    tt, e = D.env_db(y.mean(axis=1), 0.03, 0.005)
    seg = e[(tt > 1.2) & (tt < 3.7)]
    rep.check(pre + "vibrato 0: level swing", round(float(np.percentile(seg, 97) - np.percentile(seg, 3)), 2),
              np.percentile(seg, 97) - np.percentile(seg, 3) < 1.5, "< 1.5 dB")
    short = inst.render([N(72, 0.0, 0.3, 96, params={"vibrato": 1.0})], seed=1)
    plain = inst.render([N(72, 0.0, 0.3, 96, params={"vibrato": 0})], seed=1)
    diff = float(np.max(np.abs(short - plain)))
    rep.check(pre + "a short note carries no vibrato", round(20 * np.log10(diff + 1e-12), 1), diff < 10 ** (-30 / 20), "difference < -30 dBFS")

    # bend (made by reading the take slower: the recordings hold none)
    y = inst.render([N(72, 0.0, 2.0, 96, params={"vibrato": 0, "bend": [[0.0, -1.0], [0.25, -1.0], [0.6, 0.0]]})], seed=1)
    fs, _ = pitch_track_yin(y, midi_to_hz(71), 0.06, 0.22, search_cents=200)
    c_low = float(np.median(1200 * np.log2(fs / midi_to_hz(72))))
    c_end = cents_of(y, 72, 0.9, 1.9)
    rep.check(pre + "bend -1 semitone: pitch during the bend", round(c_low, 1), abs(c_low + 100.0) <= 8.0, "-100 +- 8 cents")
    rep.check(pre + "bend: back at the written pitch", round(c_end, 2), abs(c_end) <= 5.0, "|c| <= 5")
    cl = [c for c in find_clicks(y) if 0.05 < c[0] < 1.9]
    rep.check(pre + "bend: clicks", len(cl), len(cl) == 0, "none")

    # legato line: no second attack, no hole, no click
    line = [N(72, 0.2, 0.5, 90, "sustain"), N(74, 0.7, 0.5, 90, "legato"), N(76, 1.2, 0.5, 90, "legato"), N(72, 1.7, 0.8, 90, "legato")]
    y = inst.render(line, seed=1)
    tt, e = D.env_db(y.mean(axis=1), 0.02, 0.002)
    body = float(np.median(e[(tt > 0.35) & (tt < 2.4)]))
    for tj in (0.7, 1.2, 1.7):
        dip = body - float(e[(tt > tj - 0.05) & (tt < tj + 0.05)].min())
        rep.check(pre + f"legato junction t={tj}: level dip", round(dip, 2), dip <= 4.0, "<= 4 dB")
        sc = click_score(y, tj)
        rep.check(pre + f"legato junction t={tj}: click", round(sc, 2), sc < 12.0, "< 12 dB")
    for k, (a, b) in zip((72, 74, 76, 72), ((0.3, 0.65), (0.78, 1.15), (1.28, 1.65), (1.8, 2.4))):
        c = cents_of(y, k, a, b)
        rep.check(pre + f"legato line: pitch of {midi_to_name(k)} at {a:.1f} s", round(c, 2), abs(c) <= 8.0, "|c| <= 8 (0.35 s windows)")
    ton = inst.render([N(74, 0.7, 0.5, 90, "sustain")], seed=1)
    leg = y[int(0.7 * SR): int(0.76 * SR)].mean(axis=1)
    tng = ton[int(0.7 * SR): int(0.76 * SR)].mean(axis=1)
    r_leg = 10 * np.log10(np.mean(leg[: int(0.02 * SR)] ** 2) / np.mean(leg[int(0.04 * SR):] ** 2))
    r_tng = 10 * np.log10(np.mean(tng[: int(0.02 * SR)] ** 2) / np.mean(tng[int(0.04 * SR):] ** 2))
    rep.check(pre + "legato entry is fuller in its first 20 ms than a tongued one", round(float(r_leg - r_tng), 2), r_leg > r_tng, "> 0 dB")
    # staccato, marcato
    y = inst.render([N(72, 0.2, 0.5, 96, "staccato")], seed=1)
    tt, e = D.env_db(y.mean(axis=1), 0.02, 0.002)
    on = tt[np.nonzero(e > e.max() - 20)[0]]
    rep.check(pre + "staccato: sounding length", round(float(on[-1] - on[0]), 3), 0.04 < on[-1] - on[0] < 0.3, "0.04 .. 0.3 s")
    a = lufs_momentary_max(inst.render([N(72, 0.0, 1.0, 96, "marcato", params={"vibrato": 0})], seed=1)[: int(0.4 * SR)])
    b = lufs_momentary_max(inst.render([N(72, 0.0, 1.0, 96, "sustain", params={"vibrato": 0})], seed=1)[: int(0.4 * SR)])
    rep.check(pre + "marcato: accent over sustain (first 400 ms)", round(a - b, 2), 1.0 <= a - b <= 5.0, "1 .. 5 dB")
    # repeated notes are not copies of each other (seeded variation), yet the same seed gives the same samples
    y = inst.render([N(72, 0.0, 0.4, 90), N(72, 0.6, 0.4, 90)], seed=1)
    a, b = y[: int(0.4 * SR)], y[int(0.6 * SR): int(1.0 * SR)]
    rep.check(pre + "repeated note is not a sample copy", bool(not np.allclose(a, b, atol=1e-6)), bool(not np.allclose(a, b, atol=1e-6)))


# ================================================================================================ bagpipe
def test_bagpipe(rep: Report):
    pre = "bagpipe: "
    inst = I.INSTRUMENTS["bagpipe"]()
    t = time.time()
    prefixed_battery(rep, inst, pre, pitched=["sustain"], sustained=["sustain", "legato"], skip=("dc",))
    rep.info(pre + "time: battery (s)", round(time.time() - t, 1))
    y = inst.render([N(72, 0.0, 0.8, 100), N(43, 0.0, 0.8, 100, "drone"), N(55, 0.2, 0.6, 100, "drone")], seed=5)
    dc = float(np.max(np.abs(y.mean(axis=0))))
    rep.check(pre + "DC offset (chanter and both drones)", dc, dc < 1e-3, "< 1e-3 (-60 dBFS)")
    # the chanter: every key, both takes of every recorded note
    lo, hi = inst.ranges["sustain"]
    every_key(rep, inst, pre, list(range(lo, hi + 1)), label=" (chanter, first take)")
    worst, lv, n_t = 0.0, [], 0
    for key, ids in inst.cal["chanter"].items():
        if int(key) != inst.cal["takes"][ids[0]]["key"]:
            continue
        for tid in ids:
            y = inst.render([N(int(key), 0.0, 2.0, 96, params={"_take": tid})], seed=1)
            worst = max(worst, abs(cents_of(y, int(key), 0.12, 2.0)))
            lv.append(lufs_momentary_max(y))
            n_t += 1
    rep.check(pre + f"all {n_t} chanter takes at their own key: worst |cents|", round(worst, 2), worst <= 5.0, "<= 5")
    rep.check(pre + f"all {n_t} chanter takes: level spread", round(max(lv) - min(lv), 2), max(lv) - min(lv) <= 2.0, "<= 2 dB")
    made = [midi_to_name(int(k)) for k, ids in inst.cal["chanter"].items() if int(k) != inst.cal["takes"][ids[0]]["key"]]
    rep.info(pre + "chanter keys made from a neighbour", " ".join(made))
    # the two takes alternate
    y = inst.render([N(72, 0.0, 0.5, 96), N(72, 1.3, 0.5, 96), N(72, 2.6, 0.5, 96)], seed=1)
    a, b, c = (y[int(s * SR): int((s + 0.5) * SR)] for s in (0.0, 1.3, 2.6))
    rep.check(pre + "takes alternate: 1st and 2nd differ, 1st and 3rd are the same take",
              bool(not np.allclose(a, b, atol=1e-5) and np.allclose(a, c, atol=1e-5)),
              bool(not np.allclose(a, b, atol=1e-5) and np.allclose(a, c, atol=1e-5)))
    # a tune: finger changes, whatever the articulation says
    tune = [N(67, 0.2, 0.4), N(69, 0.6, 0.4), N(71, 1.0, 0.4), N(72, 1.4, 0.4, 96, "legato"), N(74, 1.8, 0.8)]
    y = inst.render(tune, seed=1)
    tt, e = D.env_db(y.mean(axis=1), 0.02, 0.002)
    body = float(np.median(e[(tt > 0.3) & (tt < 2.5)]))
    for tj in (0.6, 1.0, 1.4, 1.8):
        dip = body - float(e[(tt > tj - 0.04) & (tt < tj + 0.04)].min())
        rep.check(pre + f"finger change t={tj}: level dip", round(dip, 2), dip <= 3.0, "<= 3 dB")
        sc = click_score(y, tj)
        rep.check(pre + f"finger change t={tj}: click", round(sc, 2), sc < 12.0, "< 12 dB")
    for k, (a, b) in zip((67, 69, 71, 72, 74), ((0.3, 0.58), (0.63, 0.98), (1.03, 1.38), (1.43, 1.78), (1.9, 2.55))):
        c = cents_of(y, k, a, b)
        rep.check(pre + f"tune: pitch of {midi_to_name(k)} at {a:.1f} s", round(c, 2), abs(c) <= 8.0, "|c| <= 8 (0.35 s windows)")
    for k in (65, 72, 79):
        held_note(rep, inst, pre, k, level_tol=3.5)
    # one loudness, one colour: velocity is a gain
    for k in (67, 76):
        vals, cen = velocity_ladder(rep, inst, pre, k)
        rep.check(pre + f"velocity does not change the colour on {midi_to_name(k)}", round(max(cen) / min(cen), 3),
                  max(cen) / min(cen) < 1.05, "centroid ratio < 1.05")
    swell(rep, inst, pre, 72, want_brighter=False)
    release_everywhere(rep, inst, pre, (65, 72, 81))
    # its own scale
    own = inst.cal["own_scale"]
    for k in (69, 75, 76):
        y = inst.render([N(k, 0.0, 2.0, 96, params={"scale": "own"})], seed=1)
        c = cents_of(y, k, 0.12, 2.0)
        rep.check(pre + f"scale 'own' {midi_to_name(k)}", round(c, 2), abs(c - own[str(k)]) <= 3.0, f"{own[str(k)]:+.1f} +- 3 cents")
    # drones: the two pipes, transposed pipes, and under a tune
    for k in (43, 55):
        y = inst.render([N(k, 0.0, 3.0, 96, "drone")], seed=1)
        c = cents_of(y, k, 0.4, 3.0)
        rep.check(pre + f"drone {midi_to_name(k)}: pitch", round(c, 2), abs(c) <= 5.0, "|c| <= 5")
        lvv = lufs_momentary_max(y)
        bal = inst.cal["drone_balance_db"]["low" if k < 48 else "high"]
        rep.check(pre + f"drone {midi_to_name(k)}: level at velocity 96 (the library's balance under the chanter)", round(lvv, 2),
                  abs(lvv - (-20 + bal)) <= 1.0, f"{-20 + bal:.1f} +- 1 LUFS")
        y0 = inst.render([N(k, 0.0, 3.0, 96, "drone", params={"level": -bal})], seed=1)
        rep.check(pre + f"drone {midi_to_name(k)}: level with params.level = {-bal:+.1f}", round(lufs_momentary_max(y0), 2),
                  abs(lufs_momentary_max(y0) + 20) <= 1.0, "-20 +- 1 LUFS")
    worst = 0.0
    for k in range(36, 60):
        y = inst.render([N(k, 0.0, 2.0, 96, "drone")], seed=1)
        worst = max(worst, abs(cents_of(y, k, 0.4, 2.0)))
    rep.check(pre + "drone keys 36..59: worst |cents|", round(worst, 2), worst <= 5.0, "<= 5")
    yd = inst.render([N(43, 0.0, 20.0, 96, "drone")], seed=1)
    lk = level_curve(yd, 0.8, 19.9)
    rep.check(pre + "drone held 20 s: level swing", round(float(lk.max() - lk.min()), 2), lk.max() - lk.min() <= 1.5, "<= 1.5 dB")
    cl = [c for c in find_clicks(yd[: int(19.9 * SR)]) if c[0] > 0.3]
    rep.check(pre + "drone held 20 s: clicks", len(cl), len(cl) == 0, "none")
    ev = [N(43, 0.0, 4.0, 80, "drone"), N(55, 0.0, 4.0, 80, "drone")] + [N(k, 0.5 + 0.5 * i, 0.5, 96) for i, k in enumerate((67, 69, 71, 72, 74, 76))]
    y = inst.render(ev, seed=1)
    c = cents_of(y, 43, 0.5, 3.9)
    rep.check(pre + "drones under a tune: low drone pitch in the mix", round(c, 2), abs(c) <= 5.0, "|c| <= 5")
    rep.check(pre + "drones under a tune: peak", round(peak_db(y), 2), peak_db(y) < -1.0, "< -1 dBFS")
    two = [N(67, 0.0, 1.0), N(69, 0.5, 1.0)]
    rep.check(pre + "two chanter notes at once rejected", rejects(inst, two), rejects(inst, two))
    three = [N(43, 0.0, 1.0, 96, "drone"), N(55, 0.0, 1.0, 96, "drone"), N(50, 0.0, 1.0, 96, "drone")]
    rep.check(pre + "three drones rejected", rejects(inst, three), rejects(inst, three))
    rep.check(pre + "chanter above A5 rejected", rejects(inst, [N(82, 0.0, 1.0)]), rejects(inst, [N(82, 0.0, 1.0)]))


def main(which):
    rep = Report("reeds")
    for name, fn in (("accordion", test_accordion), ("harmonica", test_harmonica), ("bagpipe", test_bagpipe)):
        if which and name not in which:
            continue
        t = time.time()
        fn(rep)
        rep.info(f"{name}: time (s)", round(time.time() - t, 1))
    rep.finish(HERE / "test_results.json" if not which else None)


if __name__ == "__main__":
    main(sys.argv[1:])
