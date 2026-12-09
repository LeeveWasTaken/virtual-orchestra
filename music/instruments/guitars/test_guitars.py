"""Tests for the guitars folder: core.testkit.standard_battery on every id + guitar-specific checks.

    python music/instruments/guitars/test_guitars.py                     # the four ids
    python music/instruments/guitars/test_guitars.py guitar_classical    # one

Battery: pitched = sustain, legato, staccato, mute; sustained = sustain (the reference articulation).
Own checks: the calibration belongs to this code; pitch at EVERY note (every semitone, three dynamics so every
recorded layer is heard; the classical guitar at every fret of every string), the -20 LUFS reference at every
semitone, loudness against velocity (no step down), colour against velocity (brighter, no jump at a layer
border), headroom, stopped and ringing notes, the re-plucked string, repeated notes, strum order and timing
(the plan and the audio), hammer-ons, staccato and muted strokes, dead strokes (acoustic), hiss under soft
notes, what a player cannot do (range, seven notes, two notes on one string, a stretch), clicks in a phrase,
the limiter, determinism and speed.
guitar_overdrive (the clean electric guitar through our own amplifier, guitars_amp.py) has its own checks
(run_overdrive): the battery on the default sound, then for each of the three sounds pitch, the reference level
and the velocity law (every stroke is levelled by measurement), how hard each velocity drives the amplifier
(compression, distortion), sustain against the clean guitar, the amplifier's aliasing (as the synth folder
measures it), chords through one amplifier (sum tones, where a power chord's intermodulation falls), palm-muted
chugging, the params (sound, gain, tone, noise), silence between notes, bends and vibrato, stops, the phrase.
Writes test_results.json (all reports, when all four ran) and exits 1 on any failure.
"""
from __future__ import annotations

import json
import sys
import time
from dataclasses import replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np
from scipy import signal

from core import SR
from core.analysis import find_clicks, lufs_momentary_max, measure_f0, peak_db, true_peak_db
from core.events import NoteEvent
from core.instrument import PlayabilityError
from core.testkit import Report, standard_battery
from core.theory import midi_to_hz, midi_to_name

import guitars_ampcheck as AC
import guitars_takes as gt
import instrument as guitars
from guitars_common import load_calibration
from guitars_fingering import OPEN

N = NoteEvent
IDS = ["guitar_electric", "guitar_acoustic", "guitar_classical", "guitar_overdrive"]
VELS = (8, 20, 32, 44, 56, 68, 80, 96, 104, 112, 120, 127)


# ------------------------------------------------------------------------------------------ measures
def mono(y):
    return np.asarray(y, dtype=np.float64).mean(axis=1)


def pitch_cents(y, pitch, t0, t1):
    """Cents from equal temperament: the period of the waveform (core.analysis YIN), as a tuner reads a guitar.
    The spectral peak of the fundamental is not used: on the low strings of the two acoustic guitars it wanders
    by 15-30 cents with the window (the string couples with the body), README "Pitch"."""
    return measure_f0(y, midi_to_hz(pitch), t0=t0, t1=t1, method="yin")["cents"]


def level_db(y, t0, t1):
    m = mono(y)[int(t0 * SR):int(t1 * SR)]
    return float(10 * np.log10(np.mean(m ** 2) + 1e-30))


def brightness(y, pitch):
    return gt.brightness(mono(y), pitch)


def attack_hf_db(y, t_on):
    """Energy above 2.5 kHz in the 12 ms after the pluck, re the note's energy in its first 200 ms (dB)."""
    m = mono(y)
    s = int(t_on * SR)
    hf = signal.sosfiltfilt(signal.butter(4, 2500.0, "high", fs=SR, output="sos"), m)
    return float(10 * np.log10((np.mean(hf[s:s + int(0.012 * SR)] ** 2) + 1e-30) / (np.mean(m[s:s + int(0.2 * SR)] ** 2) + 1e-30)))


def time_to_drop(y, t_from, drop_db):
    """Seconds after t_from until the 20 ms level has fallen drop_db below its level at t_from (None = never)."""
    m = mono(y)
    w = int(0.02 * SR)
    s = int(t_from * SR)
    ref = 10 * np.log10(np.mean(m[max(0, s - w):s] ** 2) + 1e-30)
    for k in range(s, len(m) - w, w // 2):
        if 10 * np.log10(np.mean(m[k:k + w] ** 2) + 1e-30) < ref - drop_db:
            return (k - s) / SR
    return None


def clicks_away_from(y, onsets, guard=0.015):
    return [(round(t, 3), round(ex, 1)) for (t, ex) in find_clicks(y) if min(abs(t - o) for o in onsets) > guard]


# ------------------------------------------------------------------------------------------ checks
def check_calibration(rep):
    cal = load_calibration()
    v = cal["takes"]["version"]
    same = v["fingerprint"] == gt.source_fingerprint() and v["proc"] == gt.PROC_VERSION
    rep.check("calibration.json was measured with this code", v["fingerprint"], same, gt.source_fingerprint(),
              "run guitars_calibrate.py after changing guitars_takes.py or guitars_iowa.py")


def check_pitch(rep, inst, plain):
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    worst, where, n = 0.0, "", 0
    vels = (36, 118) if inst.SRC == "classical" else (36, 76, 118)    # every recorded layer (classical mf: every fret, below)
    for k, vel in enumerate(vels):
        for p in range(lo, hi + 1):
            y = plain.render([N(p, 0.0, 1.2, vel, "sustain", params={"_take": p + k})], seed=1)
            c = pitch_cents(y, p, 0.10, 1.2)
            n += 1
            if abs(c) > abs(worst):
                worst, where = c, f"{midi_to_name(p)} vel {vel} {plain.last_plan[0]['take']}"
    rep.check(f"pitch sustain every semitone x {len(vels)} dynamics ({n} notes, worst)", round(worst, 2), abs(worst) <= 5.0, "|c|<=5", where)
    if inst.SRC == "classical":                                   # every fret of every string
        worst, where, n = 0.0, "", 0
        for s in OPEN:
            for f in range(0, inst.MAX_FRET + 1):
                p = OPEN[s] + f
                y = plain.render([N(p, 0.0, 1.2, 80, "sustain", params={"string": s, "_take": 0})], seed=1)
                c = pitch_cents(y, p, 0.10, 1.2)
                n += 1
                if abs(c) > abs(worst):
                    worst, where = c, f"string {s} fret {f} ({midi_to_name(p)}) {plain.last_plan[0]['take']}"
        rep.check(f"pitch every fret of every string ({n} places, worst)", round(worst, 2), abs(worst) <= 5.0, "|c|<=5", where)
    for art, t1 in (("staccato", 0.25), ("mute", 0.5), ("legato", 1.2)):
        worst, where = 0.0, ""
        for p in range(lo, hi + 1, 2):
            if art == "legato":                                   # a hammer-on from two frets below (a pull-off at the bottom)
                q = p - 2 if p - 2 >= lo else p + 2
                y = plain.render([N(q, 0.0, 0.5, 90, "sustain"), N(p, 0.5, 1.2, 90, "legato")], seed=1)
                c = pitch_cents(y[int(0.5 * SR):], p, 0.08, t1)
            else:
                y = plain.render([N(p, 0.0, 1.0, 90, art, params={"_take": p})], seed=1)
                c = pitch_cents(y, p, 0.02, t1)
            if abs(c) > abs(worst):
                worst, where = c, midi_to_name(p)
        rep.check(f"pitch {art} every 2nd semitone (worst)", round(worst, 2), abs(worst) <= 5.0, "|c|<=5", where)


def check_levels(rep, inst, plain):
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    lv = {p: lufs_momentary_max(plain.render([N(p, 0.0, 2.0, 96, "sustain", params={"_take": p})], seed=2)) for p in range(lo, hi + 1)}
    v = np.array(list(lv.values()))
    rep.check("reference level vel 96, every semitone (median)", round(float(np.median(v)), 2), abs(np.median(v) + 20.0) <= 0.5, "-20+-0.5 LUFS")
    rep.check("loudness vel 96, every semitone: spread", round(float(v.max() - v.min()), 2), v.max() - v.min() <= 1.5, "<= 1.5 dB",
              f"min {midi_to_name(min(lv, key=lv.get))} max {midi_to_name(max(lv, key=lv.get))}")
    # loudness and colour against velocity: three pitches, two takes each
    ps = [lo + 5, (lo + hi) // 2, hi - 9]
    table = {}
    for vel in VELS:
        L, B = [], []
        for p in ps:
            for tk in (0, 1):
                y = plain.render([N(p, 0.0, 2.0, vel, "sustain", params={"_take": tk})], seed=3)
                L.append(lufs_momentary_max(y))
                B.append(brightness(y, p))
        table[vel] = (float(np.mean(L)), float(np.mean(B)))
    Ls = np.array([table[v][0] for v in VELS])
    Bs = np.array([table[v][1] for v in VELS])
    rep.check("loudness rises with velocity: smallest step", round(float(np.diff(Ls).min()), 2), np.diff(Ls).min() > 0.1, "> +0.1 dB",
              " ".join(f"{v}:{l:.1f}" for v, l in zip(VELS, Ls)))
    rep.check("dynamic range vel 20 -> 120", round(float(Ls[VELS.index(120)] - Ls[VELS.index(20)]), 2),
              Ls[VELS.index(120)] - Ls[VELS.index(20)] >= 12.0, ">= 12 dB")
    need = 3.0 if inst.SRC == "classical" else 5.0
    rep.check("colour brightens with velocity (vel 20 -> 120)", round(float(Bs[VELS.index(120)] - Bs[VELS.index(20)]), 2),
              Bs[VELS.index(120)] - Bs[VELS.index(20)] >= need, f">= {need} dB", " ".join(f"{v}:{b:.1f}" for v, b in zip(VELS, Bs)))
    rep.check("colour against velocity: largest step down", round(float(np.diff(Bs).min()), 2), np.diff(Bs).min() >= -1.5, ">= -1.5 dB")
    for v in VELS:
        rep.info(f"velocity {v}: loudness (LUFS M max) / brightness (dB)", round(table[v][0], 2), f"{table[v][1]:.2f}")
    # the border between two recorded layers: one note just below and just above it, same pitch
    mids = [(a + b) / 2 for a, b in zip(plain.pos[:-1], plain.pos[1:])]
    worst, jumps, raw = 0.0, [], []
    for i, m in enumerate(mids):
        db, dr = [], []
        for k, p in enumerate(range(lo + 2, hi - 1, 3)):
            ya = plain.render([N(p, 0.0, 2.0, 127 * m - 0.6, "sustain", params={"_take": 0})], seed=3)
            la = plain.last_plan[0]["layer"]
            yb = plain.render([N(p, 0.0, 2.0, 127 * m + 0.6, "sustain", params={"_take": 0})], seed=3)
            if la == plain.last_plan[0]["layer"]:      # this note has no usable take in one of the two layers
                continue
            worst = max(worst, abs(lufs_momentary_max(yb) - lufs_momentary_max(ya)))
            db.append(brightness(yb, p) - brightness(ya, p))
            if k % 3 == 0:      # the same two takes as recorded, each at its own layer's dynamic: the step the tilt closes
                y0 = plain.render([N(p, 0.0, 2.0, 127 * plain.pos[i], "sustain", params={"_take": 0})], seed=3)
                y1 = plain.render([N(p, 0.0, 2.0, 127 * plain.pos[i + 1], "sustain", params={"_take": 0})], seed=3)
                dr.append(brightness(y1, p) - brightness(y0, p))
        jumps.append(float(np.mean(db)))
        raw.append(float(np.mean(dr)))
    rep.check("loudness across a layer border (1.2 velocity steps apart), worst", round(worst, 2), worst <= 0.6, "<= 0.6 dB")
    big = max(jumps, key=abs)
    lim = 3.0 if inst.SRC == "classical" else 2.0     # the Iowa takes of one note differ more than its layers do (README)
    rep.check("colour across a layer border (mean over every 3rd semitone), largest", round(big, 2), abs(big) <= lim, f"|step| <= {lim:.0f} dB",
              "borders " + " ".join(f"{j:+.1f}" for j in jumps) + "; the recorded layers are " + " ".join(f"{r:+.1f}" for r in raw) + " dB apart")
    worst = -200.0
    for p in range(lo, hi + 1, 5):
        worst = max(worst, peak_db(plain.render([N(p, 0.0, 1.5, 127, "sustain", params={"_take": p})], seed=4)))
    rep.check("peak of a single note at velocity 127, every 5th semitone", round(worst, 2), worst <= -3.0, "<= -3 dBFS")


def check_stops(rep, inst, plain):
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    for p in (lo + 5, (lo + hi) // 2):
        nm = midi_to_name(p)
        y = plain.render([N(p, 0.0, 1.0, 96, "sustain", params={"_take": 0})], seed=5)
        drop = level_db(y, 0.9, 1.0) - level_db(y, 1.25, 1.35)
        rep.check(f"a stopped note is gone 0.3 s after its end ({nm})", round(drop, 1), drop >= 40.0, ">= 40 dB down")
        yr = plain.render([N(p, 0.0, 1.0, 96, "sustain", params={"_take": 0, "ring": True}), N(p + 7, 3.5, 0.3, 60, "sustain")], seed=5)
        ring = level_db(yr, 0.9, 1.0) - level_db(yr, 1.25, 1.35)
        rep.check(f"params.ring: the note rings on past its end ({nm})", round(ring, 1), ring <= 8.0, "<= 8 dB down")
        rep.info(f"natural decay of {nm} at velocity 96: seconds to -20 dB / -40 dB",
                 time_to_drop(yr, 0.05, 20.0), str(time_to_drop(yr, 0.05, 40.0)))
    # the same string plucked again: the old note ends there; another string: it rings on
    p = OPEN[6] + 1                                              # F2 and G2: only on the low E string
    both = plain.render([N(p, 0.0, 0.5, 96, "sustain", params={"_take": 0, "ring": True}),
                         N(p + 2, 0.5, 2.0, 96, "sustain", params={"_take": 0})], seed=6)
    alone = plain.render([N(p + 2, 0.5, 2.0, 96, "sustain", params={"_take": 0})], seed=6)
    k = min(len(both), len(alone))
    rest = both[:k] - alone[:k]                                   # what is left of the first note
    gone = level_db(rest, 0.4, 0.49) - level_db(rest, 0.53, 0.63)
    rep.check("a string plucked again: the note it held ends", round(gone, 1), gone >= 40.0, ">= 40 dB down within 30 ms",
              f"string {plain.last_plan[0]['string']}")
    q = OPEN[1] + 3
    both = plain.render([N(p, 0.0, 0.5, 96, "sustain", params={"_take": 0, "ring": True}),
                         N(q, 0.5, 2.0, 96, "sustain", params={"_take": 0})], seed=6)
    alone = plain.render([N(q, 0.5, 2.0, 96, "sustain", params={"_take": 0})], seed=6)
    k = min(len(both), len(alone))
    rest = both[:k] - alone[:k]
    kept = level_db(rest, 0.4, 0.49) - level_db(rest, 0.53, 0.63)
    rep.check("a pluck on another string leaves the ringing note alone", round(kept, 1), kept <= 6.0, "<= 6 dB down")


def check_repeats(rep, inst):
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    p = (lo + hi) // 2
    seq = [N(p, 0.5 * k, 0.45, 90, "sustain") for k in range(4)]
    y = inst.render(seq, seed=7)
    takes = [v["take"] for v in inst.last_plan]
    rep.check("repeated notes: no take twice in a row", len(set(zip(takes[:-1], takes[1:]))), all(a != b for a, b in zip(takes[:-1], takes[1:])),
              "4 strokes", " ".join(t.split("/")[-1] for t in takes))
    segs = [mono(y)[int((0.5 * k + 0.004) * SR):int((0.5 * k + 0.4) * SR)] for k in range(4)]
    rho = max(abs(float(np.dot(a, b) / np.sqrt(np.dot(a, a) * np.dot(b, b)))) for a, b in zip(segs[:-1], segs[1:]))
    rep.check("repeated notes: waveforms differ (largest correlation of neighbours)", round(rho, 3), rho < 0.99, "< 0.99")
    lv = [lufs_momentary_max(np.stack([s, s], axis=1)) for s in segs]
    rep.check("repeated notes: level spread", round(max(lv) - min(lv), 2), max(lv) - min(lv) <= 1.5, "<= 1.5 dB")


def first_sound(y, thr=0.02):
    """When a note starts: its level first exceeds `thr` of its peak (the takes begin 2 ms before the pluck)."""
    a = np.abs(mono(y))
    return int(np.argmax(a > thr * a.max())) / SR


def check_strum(rep, inst, plain):
    chord = [40, 47, 52, 56, 59, 64]                              # E major, the six open-position strings
    for direction in ("down", "up"):
        ev = [N(p, 0.5, 2.0, 92, "sustain", params={"strum": direction, "strum_ms": 12}) for p in chord]
        y = inst.render(ev, seed=8)
        plan = sorted(inst.last_plan, key=lambda v: v["t_on"])
        strings = [v["string"] for v in plan]
        want = sorted(strings, reverse=(direction == "down"))
        rep.check(f"strum {direction}: order of the strings", " ".join(map(str, strings)), strings == want,
                  "6 5 4 3 2 1" if direction == "down" else "1 2 3 4 5 6")
        gaps = np.diff([v["t_on"] for v in plan]) * 1000.0
        rep.check(f"strum {direction}: time between strings (plan, ms)", round(float(gaps.mean()), 2),
                  bool(np.all((gaps >= 12 * 0.74) & (gaps <= 12 * 1.26))), "12 ms +-25 % each", " ".join(f"{g:.1f}" for g in gaps))
        rep.check(f"strum {direction}: the first string is on the written time", round(plan[0]["t_on"], 4), abs(plan[0]["t_on"] - 0.5) < 1e-9, "0.5 s")
        # the audio: each string alone = the chord minus the chord without it (no humanising: 12 ms gaps exactly)
        full_ev = [N(p, 0.5, 2.0, 92, "sustain", params={"strum": direction, "strum_ms": 12, "_take": 0}) for p in chord]
        plain.CHORD_SHARE = plain.STRUM_FALL = 0.0            # so that the chord minus five notes is the sixth, exactly
        full = plain.render(full_ev, seed=8)
        pl = sorted(plain.last_plan, key=lambda v: v["t_on"])
        errs = [first_sound(full) - pl[0]["t_on"]]
        for v in pl[1:]:
            rest = plain.render([e for e in full_ev if e.pitch != v["pitch"]], seed=8)
            errs.append(first_sound(full - rest) - v["t_on"])
        del plain.CHORD_SHARE, plain.STRUM_FALL
        err = max(errs) * 1000.0
        rep.check(f"strum {direction}: the audio follows the plan (each string sounds within)", round(err, 2), min(errs) >= 0.0 and err <= 5.0, "0..5 ms after its time",
                  f"plain gaps {' '.join(f'{g:.1f}' for g in np.diff([v['t_on'] for v in pl]) * 1000)} ms")
    spans = {}
    for vel in (40, 110):
        inst.render([N(p, 0.5, 2.0, vel, "sustain", params={"strum": "down"}) for p in chord], seed=8)
        t = [v["t_on"] for v in inst.last_plan]
        spans[vel] = (max(t) - min(t)) * 1000.0
    rep.check("strum: a loud strum is quicker than a soft one (ms across six strings)", round(spans[110], 1), spans[110] < spans[40],
              "< soft", f"soft {spans[40]:.1f} ms")
    a = inst.render([N(p, 0.5, 2.0, 92, "sustain", params={"strum": "down"}) for p in chord], seed=8)
    b = inst.render([N(p, 0.5, 2.0, 92, "sustain", params={"strum": "down"}) for p in chord], seed=9)
    same = inst.render([N(p, 0.5, 2.0, 92, "sustain", params={"strum": "down"}) for p in chord], seed=8)
    rep.check("strum: seeded (same seed same samples, another seed another strum)", bool(np.array_equal(a, same) and not np.array_equal(a, b)),
              bool(np.array_equal(a, same) and not np.array_equal(a, b)))
    inst.render([N(p, 0.5, 2.0, 92, "sustain") for p in chord], seed=8)
    t = [v["t_on"] for v in inst.last_plan]
    rep.check("a chord without strum is plucked together (ms across the strings)", round((max(t) - min(t)) * 1000, 2), max(t) - min(t) <= 0.0041, "<= 4 ms")
    y = inst.render([N(p, 0.5, 2.0, 96, "sustain", params={"strum": "down"}) for p in chord], seed=8)
    rep.check("limiter idle on a six-string strum at velocity 96", round(inst.last_gr_db, 2), inst.last_gr_db <= 0.5, "<= 0.5 dB",
              f"peak {peak_db(y):.1f} dBFS, {lufs_momentary_max(y):.1f} LUFS")
    y = inst.render([N(p, 0.5, 2.0, 127, "sustain", params={"strum": "down"}) for p in chord], seed=8)
    rep.check("six-string strum at velocity 127: true peak", round(true_peak_db(y), 2), true_peak_db(y) < -0.5, "< -0.5 dBTP",
              f"limiter {inst.last_gr_db:.1f} dB")


def check_articulations(rep, inst, plain):
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    p = OPEN[3] + 2                                               # A3 on the G string
    # hammer-on and pull-off: same string, softer attack than a pluck, the old note makes way
    y = plain.render([N(p, 0.0, 0.5, 90, "sustain"), N(p + 2, 0.5, 0.5, 90, "legato"), N(p, 1.0, 1.0, 90, "legato")], seed=10)
    plan = plain.last_plan
    rep.check("legato: hammer-on and pull-off stay on the string of the note before",
              " ".join(str(v["string"]) for v in plan), plan[1]["slur_from"] == 0 and plan[2]["slur_from"] == 1 and len({v["string"] for v in plan}) == 1,
              "one string, slurred")
    yp = plain.render([N(p, 0.0, 0.5, 90, "sustain"), N(p + 2, 0.5, 0.5, 90, "sustain"), N(p, 1.0, 1.0, 90, "sustain")], seed=10)
    ah, ap = attack_hf_db(y, 0.5), attack_hf_db(yp, 0.5)
    rep.check("legato: a hammer-on has less pluck noise than a pluck (HF in the first 12 ms)", round(ah - ap, 1), ah - ap <= -3.0, "<= -3 dB",
              f"hammer {ah:.1f} dB, pluck {ap:.1f} dB; take {plan[1]['take']}")
    lh = lufs_momentary_max(y[int(0.5 * SR):int(1.0 * SR)]) - lufs_momentary_max(yp[int(0.5 * SR):int(1.0 * SR)])
    rep.check("legato: a hammer-on is softer than a pluck at the same velocity", round(lh, 2), -5.0 <= lh <= -0.5, "-5..-0.5 dB")
    plain.render([N(p, 0.0, 0.5, 90, "sustain"), N(p + 9, 0.5, 0.5, 90, "legato")], seed=10)
    rep.check("legato beyond a hand's reach on the string is plucked", plain.last_plan[1]["slur_from"], plain.last_plan[1]["slur_from"] == -1, "-1 (no slur)")
    # staccato and mute against sustain
    for q in (lo + 7, (lo + hi) // 2, hi - 7):
        nm = midi_to_name(q)
        ys = plain.render([N(q, 0.0, 1.0, 96, "sustain", params={"_take": 0})], seed=11)
        yst = plain.render([N(q, 0.0, 1.0, 96, "staccato", params={"_take": 0})], seed=11)
        ym = plain.render([N(q, 0.0, 1.0, 96, "mute", params={"_take": 0})], seed=11)
        t_st, t_m, t_s = time_to_drop(yst, 0.03, 30.0), time_to_drop(ym, 0.03, 30.0), time_to_drop(ys[:int(1.0 * SR)], 0.03, 30.0)
        rep.check(f"staccato {nm}: 30 dB down after (s)", t_st, t_st is not None and 0.08 <= t_st <= 0.45, "0.08..0.45 s")
        rep.check(f"mute {nm}: 30 dB down after (s)", t_m, t_m is not None and 0.05 <= t_m <= 0.5 and (t_s is None or t_m < t_s), "0.05..0.5 s, before sustain",
                  f"sustain {t_s}")
        db = brightness(ym, q) - brightness(ys, q)
        rep.check(f"mute {nm}: darker than the open note", round(db, 2), db <= -2.0, "<= -2 dB")
    if inst.HAS_DEAD:
        lv, cz = [], []
        for s in OPEN:
            y = plain.render([N(OPEN[s] + 2, 0.0, 0.3, 96, "dead", params={"_take": 0})], seed=12)
            lv.append(lufs_momentary_max(y))
            cz.append(plain.last_plan[0]["string"])
            t = time_to_drop(y, 0.03, 30.0)
            rep.check(f"dead stroke on string {s}: 30 dB down after (s)", t, t is not None and t <= 0.25, "<= 0.25 s", plain.last_plan[0]["take"])
        rep.check("dead strokes: each on the string its pitch asks for", " ".join(map(str, cz)), cz == list(OPEN), "6..1")
        rep.check("dead strokes: level at velocity 96 (spread over the strings)", round(max(lv) - min(lv), 2), max(lv) - min(lv) <= 1.0, "<= 1 dB",
                  f"{np.mean(lv):.1f} LUFS")


def check_noise(rep, inst, plain):
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    worst, where = -200.0, ""
    for p in range(lo + 2, hi + 1, 6):
        y = plain.render([N(p, 0.0, 2.5, 24, "sustain", params={"_take": 0, "ring": True}), N(p, 4.0, 0.2, 24, "sustain")], seed=13)
        hf = signal.sosfilt(signal.butter(4, 5000.0, "high", fs=SR, output="sos"), mono(y)[int(1.0 * SR):int(2.0 * SR)])
        h = float(10 * np.log10(np.mean(hf ** 2) + 1e-30))
        if h > worst:
            worst, where = h, f"{midi_to_name(p)} {plain.last_plan[0]['take']}"
    rep.check("hiss above 5 kHz under a soft note (velocity 24, 1-2 s in), worst", round(worst, 1), worst <= -78.0, "<= -78 dBFS", where)


def check_playability(rep, inst):
    lo, hi = (int(v) for v in inst.ranges["sustain"])

    def rejected(ev):
        try:
            inst.render(ev)
            return False, ""
        except PlayabilityError as ex:
            return True, str(ex).splitlines()[0]
    for name, ev in (
        ("below the range", [N(lo - 1, 0, 0.5)]),
        ("above the range", [N(hi + 1, 0, 0.5)]),
        ("seven notes at once", [N(p, 0, 1.0) for p in (40, 45, 50, 55, 59, 64, 67)]),
        ("two notes that only the low E string has, together", [N(40, 0, 1.0), N(42, 0, 1.0)]),
        ("a note on a string that still holds another", [N(41, 0, 2.0), N(43, 0.5, 1.0)]),
        ("a chord that needs a stretch of 8 frets", [N(41, 0, 1.0), N(73, 0, 1.0)]),
        ("params.string that cannot play the pitch", [N(40, 0, 1.0, params={"string": 1})]),
        ("params.strum that is no direction", [N(52, 0, 1.0, params={"strum": "sideways"})]),
    ):
        ok, msg = rejected(ev)
        rep.check(f"rejected: {name}", ok, ok, "PlayabilityError", msg[:110])
    for name, ev in (
        ("an open E major chord over six strings", [N(p, 0, 1.0) for p in (40, 47, 52, 56, 59, 64)]),
        ("a barre chord (F major, first fret)", [N(p, 0, 1.0) for p in (41, 48, 53, 57, 60, 65)]),
        ("a melody over a ringing bass note", [N(40, 0, 2.0, params={"ring": True})] + [N(p, 0.25 * k, 0.25) for k, p in enumerate((64, 67, 71, 67, 64, 59, 55, 59))]),
        ("the same note twice in a row, the first still held", [N(52, 0, 1.0), N(52, 0.5, 1.0)]),
    ):
        ok, msg = rejected(ev)
        rep.check(f"playable: {name}", not ok, not ok, "renders", msg[:110])
    probs = inst.problems([N(41, 0, 2.0), N(43, 0.5, 1.0)])
    rep.check("problems() names the string conflict", len(probs), len(probs) == 1 and "string 6" in probs[0], "1 message", probs[0][:110] if probs else "")


def check_phrase(rep, inst):
    """A phrase with everything in it: fingerpicking over ringing strings, stops, re-plucks, hammer-ons, mutes,
    staccato, strums. No isolated HF spike away from a pluck; finite; ends silent."""
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    ev, t = [], 0.2
    for k, p in enumerate((45, 52, 57, 60, 64, 60, 57, 52) * 2):
        ev.append(N(p, t + 0.2 * k, 0.2, 70 + 10 * (k % 4 == 0), "sustain", params={"ring": True}))
    t += 3.4
    for k, (p, art) in enumerate(((57, "sustain"), (59, "legato"), (60, "legato"), (59, "legato"), (57, "sustain"), (55, "sustain"), (57, "legato"), (52, "sustain"))):
        ev.append(N(p, t + 0.25 * k, 0.25, 86, art))
    t += 2.2
    for k in range(8):
        ev.append(N(45 if k % 2 == 0 else 52, t + 0.15 * k, 0.15, 100, "mute"))
    t += 1.4
    for k, p in enumerate((57, 60, 64, 69)):
        ev.append(N(p, t + 0.2 * k, 0.2, 96, "staccato"))
    t += 1.0
    for k in range(4):
        down = k % 2 == 0
        for p in ((45, 52, 57, 60, 64) if down else (57, 60, 64)):
            ev.append(N(p, t + 0.4 * k, 0.4, 88 if down else 72, "sustain", params={"strum": "down" if down else "up"}))
    y = inst.render(ev, seed=14)
    onsets = [v["t_on"] for v in inst.last_plan] + [v["t_stop"] for v in inst.last_plan if v["t_stop"] is not None]
    cl = clicks_away_from(y, onsets)
    rep.check("phrase: clicks away from plucks and stops", len(cl), len(cl) == 0, "0", str(cl[:4]))
    end = 20 * np.log10(np.abs(y[-int(0.05 * SR):]).max() + 1e-12)
    rep.check("phrase: the render ends silent", round(float(end), 1), end < -70.0, "< -70 dBFS", f"{len(ev)} notes, limiter {inst.last_gr_db:.2f} dB")
    stops = [v["t_stop"] for v in inst.last_plan if v["t_stop"] is not None and v["t_cut"] is None]
    from core.analysis import click_score
    sc = max(click_score(y, ts) for ts in stops)
    rep.check("phrase: click score at every note stop (worst)", round(float(sc), 2), sc < 12.0, "< 12 dB")
    return ev


def check_speed(rep, inst, ev):
    a = inst.render(ev, seed=14)
    t0 = time.time()
    b = inst.render(ev, seed=14)
    dt = time.time() - t0
    rep.check("deterministic (the phrase, same seed, same samples)", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))
    c = inst.render(ev, seed=15)
    rep.check("another seed, another performance", bool(not np.array_equal(a, c)), bool(not np.array_equal(a, c)))
    rep.info("render speed: phrase seconds per second of audio (takes loaded)", round(dt / (len(a) / SR), 3), f"{len(ev)} notes in {dt:.2f} s")


# ------------------------------------------------------------------------------------------ guitar_overdrive
OD_SOUNDS = ("crunch", "rhythm", "lead")


def od(sound=None, **kw):
    return guitars.INSTRUMENTS["guitar_overdrive"](**({"sound": sound} if sound else {}), **kw)


def tagged(rep, tag, fn, *a):
    k = len(rep.rows)
    out = fn(rep, *a)
    for r in rep.rows[k:]:
        r["check"] = tag + r["check"]
    return out


def od_pitch(rep, tag, plain, step):
    lo, hi = (int(v) for v in plain.ranges["sustain"])
    worst, where, n = 0.0, "", 0
    for k, vel in enumerate((60, 118)):
        for p in range(lo + k, hi + 1, step):
            y = plain.render([N(p, 0.0, 1.2, vel, "sustain", params={"_take": p + k})], seed=1)
            c = pitch_cents(y, p, 0.10, 1.2)
            n += 1
            if abs(c) > abs(worst):
                worst, where = c, f"{midi_to_name(p)} vel {vel} {plain.last_plan[0]['take']}"
    rep.check(tag + f"pitch sustain every {step}th semitone x 2 dynamics ({n} notes, worst)", round(worst, 2), abs(worst) <= 5.0, "|c|<=5", where)
    for art, t1 in (("staccato", 0.25), ("mute", 0.5), ("legato", 1.2)):
        worst, where = 0.0, ""
        for p in range(lo + 1, hi + 1, 2 * step):
            if art == "legato":
                q = p - 2 if p - 2 >= lo else p + 2
                y = plain.render([N(q, 0.0, 0.5, 90, "sustain"), N(p, 0.5, 1.2, 90, "legato")], seed=1)
                c = pitch_cents(y[int(0.5 * SR):], p, 0.08, t1)
            else:
                y = plain.render([N(p, 0.0, 1.0, 90, art, params={"_take": p})], seed=1)
                c = pitch_cents(y, p, 0.02, t1)
            if abs(c) > abs(worst):
                worst, where = c, midi_to_name(p)
        rep.check(tag + f"pitch {art} every {2 * step}th semitone (worst)", round(worst, 2), abs(worst) <= 5.0, "|c|<=5", where)


def od_levels(rep, tag, sound, plain):
    """The reference level and the velocity law: every stroke is levelled by measurement (the rider)."""
    lo, hi = (int(v) for v in plain.ranges["sustain"])
    lv, dev, nat = {}, [], []
    for p in range(lo, hi + 1, 2 if sound == "rhythm" else 3):
        lv[p] = lufs_momentary_max(plain.render([N(p, 0.0, 1.7, 96, "sustain", params={"_take": p})], seed=2))
        dev.append(lv[p] - plain.target_lufs(sound, 96 / 127.0, p))
        nat.append(plain.last_strokes[0]["natural_lufs"])
    v = np.array(list(lv.values()))
    rep.check(tag + f"velocity 96, {len(v)} notes over the range: largest distance from the stroke's target", round(float(np.abs(dev).max()), 3),
              np.abs(dev).max() <= 0.1, "<= 0.1 dB")
    rep.check(tag + "reference level vel 96 (median over the range)", round(float(np.median(v)), 2), abs(np.median(v) + 20.0) <= 0.5, "-20+-0.5 LUFS")
    rep.check(tag + "loudness vel 96 over the range: spread", round(float(v.max() - v.min()), 2), v.max() - v.min() <= 3.0, "<= 3 dB",
              f"by design {plain.REGISTER_DB[sound]} dB from E2 to D6; the amplifier alone: {max(nat) - min(nat):.1f} dB")
    amp = plain.amp(plain.default)
    ps = [lo + 5, (lo + hi) // 2, hi - 9]
    L, K, D = [], [], []
    for vel in VELS:
        ls, ks, ds = [], [], []
        for p in ps:
            ev = [N(p, 0.0, 1.7, vel, "sustain", params={"_take": 0})]
            ls.append(lufs_momentary_max(plain.render(ev, seed=3)))
            dr = AC.drive(amp, plain.render_di(ev, seed=3)[: int(0.6 * SR)])
            ks.append(dr["compression_db"])
            ds.append(dr["distortion_db"])
        L.append(float(np.mean(ls)))
        K.append(float(np.mean(ks)))
        D.append(float(np.mean(ds)))
        rep.info(tag + f"velocity {vel}: loudness (LUFS M max) / compression (dB) / distortion (dB)", round(L[-1], 2), f"{K[-1]:.1f} / {D[-1]:.1f}")
    L, K, D = np.array(L), np.array(K), np.array(D)
    i20, i120 = VELS.index(20), VELS.index(120)
    rep.check(tag + "loudness rises with velocity: smallest step", round(float(np.diff(L).min()), 2), np.diff(L).min() > 0.1, "> +0.1 dB",
              " ".join(f"{v}:{x:.1f}" for v, x in zip(VELS, L)))
    law = plain.law_db(sound, 120 / 127.0) - plain.law_db(sound, 20 / 127.0)
    rep.check(tag + "loudness vel 20 -> 120 follows the sound's law", round(float(L[i120] - L[i20]), 2), abs(L[i120] - L[i20] - law) <= 0.3, f"{law:.1f}+-0.3 dB")
    pick = plain.dyn_db(120 / 127.0) - plain.dyn_db(20 / 127.0)
    rep.check(tag + "only a part of the pick's dynamics comes out as level (vel 20 -> 120)", round(float(L[i120] - L[i20]), 2), L[i120] - L[i20] <= pick - 5.0,
              f"<= {pick - 5.0:.1f} dB", f"the pick gives the amplifier {pick:.1f} dB more")
    rep.check(tag + "harder playing drives the amplifier harder: compression, smallest velocity step", round(float(np.diff(K).min()), 2), np.diff(K).min() > 0.0, "> 0 dB",
              " ".join(f"{v}:{x:.1f}" for v, x in zip(VELS, K)))
    need = {"crunch": 5.0, "rhythm": 10.0, "lead": 13.0}[sound]
    rep.check(tag + "compression vel 20 -> 120", round(float(K[i120] - K[i20]), 2), K[i120] - K[i20] >= need, f">= {need:.0f} dB")
    i96 = VELS.index(96)
    if sound == "crunch":
        rep.check(tag + "cleans up when played softly: distortion at velocity 32", round(float(D[VELS.index(32)]), 1), D[VELS.index(32)] <= -20.0, "<= -20 dB")
        rep.check(tag + "and breaks up when hit: distortion at velocity 112", round(float(D[VELS.index(112)]), 1), D[VELS.index(112)] >= -9.0, ">= -9 dB")
        rep.check(tag + "compression at velocity 96", round(float(K[i96]), 1), 2.0 <= K[i96] <= 8.0, "2..8 dB")
    elif sound == "rhythm":
        rep.check(tag + "a full overdrive: distortion at velocity 96", round(float(D[i96]), 1), D[i96] >= -4.0, ">= -4 dB")
        rep.check(tag + "compression at velocity 96", round(float(K[i96]), 1), 11.0 <= K[i96] <= 20.0, "11..20 dB")
    else:
        rep.check(tag + "at the limit at every dynamic: compression at velocity 20", round(float(K[i20]), 1), K[i20] >= 10.0, ">= 10 dB")
        rep.check(tag + "compression at velocity 96", round(float(K[i96]), 1), K[i96] >= 24.0, ">= 24 dB")
    return K[i96]


def od_sustain(rep, clean, plains):
    """How long a note holds its level: the lead sound against the clean guitar."""
    for p in (45, 57, 64):
        ev = [N(p, 0.0, 1.0, 96, "sustain", params={"_take": 0, "ring": True}), N(p, 7.0, 0.1, 1, "sustain")]
        hold = {"clean": AC.hold_time(clean.render(ev, seed=5)[: 7 * SR])}
        for snd, pl in plains.items():
            hold[snd] = AC.hold_time(pl.render(ev, seed=5)[: 7 * SR])
        ratio = (hold["lead"] or 7.0) / hold["clean"]
        rep.check(f"[lead] long sustain: {midi_to_name(p)} holds its level (6 dB) x times as long as the clean guitar", round(ratio, 1), ratio >= 4.0, ">= 4",
                  " ".join(f"{k} {v if v is not None else '>6.9'} s" for k, v in hold.items()))


def od_aliasing(rep):
    """The amplifier alone, a periodic tone at the level of the hardest pluck: whatever is not a harmonic folded
    back. Every sound, at gain 0 and at the most params.gain allows."""
    import guitars_amp as GA
    worst_all = -400.0
    for snd in OD_SOUNDS:
        for gain in (0.0, GA.GAIN_RANGE[1]):
            amp = GA.Amp(GA.Settings(snd, gain))
            worst, where = -400.0, ""
            for f0, string in ((82.41, False), (220.0, False), (659.26, False), (1174.66, False), (2349.32, False), (4698.64, False),
                               (1174.66, True), (329.63, True)):
                r = AC.alias_floor(amp.process(AC.probe(f0, 2.0, string=string)), f0, 0.8, 1.95)
                if r["floor_db"] > worst:
                    worst, where = r["floor_db"], f"{'string-like tone' if string else 'sine'} at {f0:.0f} Hz, worst at {r['at_hz']:.0f} Hz"
            worst_all = max(worst_all, worst)
            rep.check(f"[{snd}] alias floor, gain {gain:+.0f} dB, {amp.L}x: 6 sines E2..D6 and 2x, 4x the top note, 2 string-like tones (dB re f0)",
                      round(worst, 1), worst < -80.0, "< -80 dB", where)
    naive = AC.alias_floor(GA.Amp("lead", oversample=1).process(AC.probe(1174.66, 2.0)), 1174.66, 0.8, 1.95)["floor_db"]
    rep.check("alias detector sensitivity: the lead sound without oversampling, D6", round(naive, 1), naive > -60.0, "> -60 dB (must detect)")
    for snd in OD_SOUNDS:
        h = AC.harmonics(GA.Amp(snd).process(AC.probe(220.0, 2.0, peak=10 ** (-34 / 20.0) * np.sqrt(2))), 220.0, 0.8, 1.95)
        rep.check(f"[{snd}] asymmetric clipping: even harmonics of a soft 220 Hz sine (-34 dBFS) re the fundamental", round(h["even_db"], 1), h["even_db"] >= -45.0,
                  ">= -45 dB", f"2nd {h['h'][0]:.1f} dB, 3rd {h['h'][1]:.1f} dB, all {h['thd_db']:.1f} dB")
    rep.info("alias floor worst (dB re fundamental)", round(worst_all, 1))


def od_chords(rep, plains):
    """All notes of a chord go through ONE amplifier: sum and difference tones that one amplifier per note cannot
    make. Power chords: where those tones fall. Full chords: less of them at lower gain."""
    pl = plains["rhythm"]

    def chord(ps, vel=100):
        return [N(p, 0.0, 2.0, vel, "sustain", params={"_take": 0}) for p in ps]
    a5 = (45, 52, 57)
    f1, f2 = midi_to_hz(a5[0]), midi_to_hz(a5[1])
    one = mono(pl.render(chord(a5), seed=6))
    per = sum(mono(pl.render(chord([p]), seed=6)) for p in a5)
    c1, c2 = AC.component_db(one, f1 + f2, f1), AC.component_db(per, f1 + f2, f1)
    rep.check("[rhythm] one amplifier: A5 power chord, the sum tone A2 + E3 (275 Hz) re the root's fundamental", round(c1, 1), c1 >= -20.0, ">= -20 dB")
    rep.check("[rhythm] the same notes amplified one by one and added: no sum tone", round(c2, 1), c2 <= -40.0, "<= -40 dB")
    i1, i2 = AC.intermodulation(one, a5), AC.intermodulation(per, a5)
    rep.check("[rhythm] energy between the chord's partials (50 Hz..1.5 kHz): one amplifier against one per note", round(i1["between_db"] - i2["between_db"], 1),
              i1["between_db"] - i2["between_db"] >= 20.0, ">= 20 dB more", f"one {i1['between_db']:.1f} dB, per note {i2['between_db']:.1f} dB")
    worst, rows = -400.0, []
    for name, ps in (("E5", (40, 47, 52)), ("A5", a5), ("D5", (50, 57, 62)), ("G5", (55, 62, 67))):
        im = AC.intermodulation(mono(pl.render(chord(ps), seed=6)), ps)
        worst = max(worst, im["off_series_db"])
        rows.append(f"{name}: between {im['between_db']:.1f}, off the series {im['off_series_db']:.1f}, below the root {im['below_root_db']:.1f}")
    rep.check("[rhythm] power chords stay clear: energy off the harmonic series of the octave under the root (worst of 4)", round(worst, 1), worst <= -25.0, "<= -25 dB",
              "; ".join(rows))
    emaj = (40, 47, 52, 56, 59, 64)
    full = {snd: AC.intermodulation(mono(p_.render(chord(emaj), seed=6)), emaj)["between_db"] for snd, p_ in plains.items()}
    rep.check("full chords at lower gain: E major on six strings, energy between the partials, crunch against rhythm", round(full["crunch"] - full["rhythm"], 1),
              full["crunch"] - full["rhythm"] <= -5.0, "<= -5 dB", " ".join(f"{k} {v:.1f} dB" for k, v in full.items()))
    y = pl.render([N(p, 0.5, 2.0, 127, "sustain", params={"strum": "down"}) for p in emaj], seed=8)
    rep.check("six-string strum at velocity 127: true peak", round(true_peak_db(y), 2), true_peak_db(y) < -0.5, "< -0.5 dBTP", f"limiter {pl.last_gr_db:.1f} dB")
    for direction in ("down", "up"):
        pl.render([N(p, 0.5, 2.0, 92, "sustain", params={"strum": direction, "strum_ms": 12}) for p in emaj], seed=8)
        strings = [v["string"] for v in sorted(pl.last_plan, key=lambda v: v["t_on"])]
        rep.check(f"strum {direction}: order of the strings", " ".join(map(str, strings)), strings == sorted(strings, reverse=(direction == "down")),
                  "6 5 4 3 2 1" if direction == "down" else "1 2 3 4 5 6")
    one_stroke = len(pl.last_strokes)
    rep.check("a strummed chord is one stroke for the amplifier (one gain for all its strings)", one_stroke, one_stroke == 1, "1")


def od_mutes(rep, plains):
    """Palm-muted chugging: short, nearly as loud as an open string at the stroke, clearly apart."""
    e8 = 60.0 / 150.0 / 2
    for snd in ("crunch", "rhythm"):
        pl = plains[snd]
        o = pl.render([N(40, 0.0, 1.0, 100, "sustain", params={"_take": 0})], seed=9)
        m = pl.render([N(40, 0.0, 1.0, 100, "mute", params={"_take": 0})], seed=9)
        d = level_db(m, 0.0, 0.1) - level_db(o, 0.0, 0.1)
        rep.check(f"[{snd}] palm mute E2: level of the stroke (first 100 ms) against the open string", round(d, 1), -6.0 <= d <= 0.5, "-6..+0.5 dB")
        t_m, t_o = time_to_drop(m, 0.03, 20.0), time_to_drop(o[:int(1.0 * SR)], 0.03, 20.0)
        rep.check(f"[{snd}] palm mute E2: 20 dB down after (s)", t_m, t_m is not None and t_m <= 0.3 and (t_o is None or t_m < t_o), "<= 0.3 s, before the open string",
                  f"open {t_o}")
        y = pl.render([N(40, 0.2 + k * e8, e8, 104 if k % 4 == 0 else 92, "mute") for k in range(16)], seed=9)
        t, e = AC.level_curve(y, 0.02, 0.005)
        tops, dips = [], []
        for k in range(2, 14):
            a, b = int((0.2 + k * e8) / 0.005), int((0.2 + (k + 1) * e8) / 0.005)
            tops.append(e[a:b].max())
            dips.append(e[b - 6:b + 1].min())
        depth = float(np.mean(tops) - np.mean(dips))
        rep.check(f"[{snd}] chugging eighths at 150 bpm on the low E: each stroke stands apart (level falls between strokes)", round(depth, 1), depth >= 10.0, ">= 10 dB")
        cl = find_clicks(y)
        rep.check(f"[{snd}] chugging eighths: clicks", len(cl), len(cl) == 0, "0")


def od_params(rep, plains):
    """The amplifier is set by the notes: sound, gain, tone, noise; a change is a channel switch."""
    cr, le = plains["crunch"], plains["lead"]
    n1 = N(57, 0.0, 1.0, 96, "sustain", params={"_take": 0})
    a = le.render([n1], seed=10)
    b = cr.render([N(57, 0.0, 1.0, 96, "sustain", params={"_take": 0, "sound": "lead"})], seed=10)
    rep.check("params.sound on a note is the sound of the instrument made with sound=", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))
    two = cr.render([n1, N(64, 2.0, 1.0, 96, "sustain", params={"_take": 0, "sound": "lead"})], seed=10)
    first = cr.render([n1], seed=10)
    second = le.render([N(64, 2.0, 1.0, 96, "sustain", params={"_take": 0})], seed=10)
    k = int(1.95 * SR)
    d1 = level_db(two[:k] - first[:k], 0.0, 1.95) - level_db(first, 0.0, 1.0)
    m = min(len(two), len(second))
    d2 = level_db(two[k:m] - second[k:m], 0.0, 1.5) - level_db(second, 2.0, 3.0)
    rep.check("a change of sound between two notes: before it the first sound, after it the second (difference to each alone)", round(max(d1, d2), 1),
              max(d1, d2) <= -60.0, "<= -60 dB", f"before {d1:.1f} dB, after {d2:.1f} dB")
    rh = plains["rhythm"]
    comp, lv = [], []
    for g in (-12.0, 0.0, 6.0):
        ev = [N(57, 0.0, 1.7, 96, "sustain", params={"_take": 0, "gain": g})]
        lv.append(lufs_momentary_max(rh.render(ev, seed=10)))
        import guitars_amp as GA
        comp.append(AC.drive(rh.amp(GA.Settings("rhythm", g)), rh.render_di(ev, seed=10)[: int(0.6 * SR)])["compression_db"])
    rep.check("params.gain -12 / 0 / +6 dB: compression", " / ".join(f"{c:.1f}" for c in comp), comp[0] < comp[1] - 4.0 and comp[1] < comp[2] - 2.0, "rising")
    rep.check("params.gain does not move the level (the stroke is levelled): spread", round(max(lv) - min(lv), 3), max(lv) - min(lv) <= 0.1, "<= 0.1 dB")
    from core.analysis import spectral_centroid
    cen = [spectral_centroid(rh.render([N(57, 0.0, 1.7, 96, "sustain", params={"_take": 0, "tone": tn})], seed=10)) for tn in (-1.0, 0.0, 1.0)]
    rep.check("params.tone -1 / 0 / +1: spectral centroid (Hz)", " / ".join(f"{c:.0f}" for c in cen), cen[0] < cen[1] * 0.95 and cen[1] < cen[2] * 0.95, "rising")
    # silence by default, the amplifier's own noise on request
    gap = [N(45, 0.0, 0.6, 100, "sustain", params={"_take": 0}), N(45, 2.5, 0.6, 100, "sustain", params={"_take": 0})]
    for snd, pl in plains.items():
        y = pl.render(gap, seed=11)
        q = AC.noise_floor(y, 1.4, 2.4)
        rep.check(f"[{snd}] no hum or hiss by default: level between two notes (0.8 s after the stop)", round(q, 1), q <= -100.0, "<= -100 dBFS")
    noisy = [replace(e, params={**e.params, "noise": 1.0}) for e in gap]
    lev = {}
    for snd, pl in plains.items():
        y = pl.render(noisy, seed=11)
        lev[snd] = AC.noise_floor(y, 1.4, 2.4)
    rep.check("params.noise = 1: the amplifier's own hiss and hum between two notes (crunch / rhythm / lead, dBFS)", " / ".join(f"{v:.1f}" for v in lev.values()),
              all(-80.0 <= v <= -40.0 for v in lev.values()) and lev["crunch"] < lev["rhythm"] < lev["lead"], "-80..-40 dBFS, more with more gain")
    y1, y2, y3 = rh.render(noisy, seed=11), rh.render(noisy, seed=11), rh.render(noisy, seed=12)
    rep.check("params.noise is seeded (same seed same samples, another seed another noise)", bool(np.array_equal(y1, y2) and not np.array_equal(y1, y3)),
              bool(np.array_equal(y1, y2) and not np.array_equal(y1, y3)))
    # the recordings' own noise is kept out of the amplifier
    for snd in ("rhythm", "lead"):
        worst, where = -400.0, ""
        for p, vel in ((57, 96), (57, 40), (62, 64), (64, 96), (69, 64)):
            y = plains[snd].render([N(p, 0.0, 1.0, vel, "sustain", params={"_take": 0, "ring": True}), N(p, 5.0, 0.1, 1, "sustain")], seed=11)
            h = AC.between_partials(y, p, 2.5, 3.5)
            if h > worst:
                worst, where = h, f"{midi_to_name(p)} vel {vel}"
        lim = -58.0 if snd == "rhythm" else -44.0
        rep.check(f"[{snd}] hiss late in a ringing note (1.5-5 kHz between its partials, 2.5-3.5 s in), worst of 5", round(worst, 1), worst <= lim, f"<= {lim:.0f} dBFS", where)

    def rejected(ev):
        try:
            rh.render(ev)
            return False, ""
        except PlayabilityError as ex:
            return True, str(ex).splitlines()[0]
    for name, prm in (("params.sound that does not exist", {"sound": "fuzz"}), ("params.gain above the range", {"gain": 20.0}),
                      ("params.tone outside -1..1", {"tone": 3.0}), ("params.noise outside 0..1", {"noise": 2.0}),
                      ("a bend downwards", {"bend": [[0.0, 0.0], [0.3, -1.0]]}), ("a bend of an octave", {"bend": [[0.0, 0.0], [0.3, 12.0]]})):
        ok, msg = rejected([N(57, 0.0, 1.0, 96, "sustain", params=prm)])
        rep.check(f"rejected: {name}", ok, ok, "PlayabilityError", msg[:110])


def od_bends(rep, plain):
    """params.bend and params.vibrato: the pitch goes where the part says, the note still ends where it is written."""
    p = 69
    y = plain.render([N(p, 0.0, 2.0, 100, "sustain", params={"_take": 0, "bend": [[0.0, 0.0], [0.3, 2.0], [2.0, 2.0]]})], seed=12)
    c = pitch_cents(y, p + 2, 0.6, 1.8)
    rep.check("bend: a whole tone up on A4, held: pitch against B4", round(c, 2), abs(c) <= 5.0, "|c|<=5")
    c0 = measure_f0(y, midi_to_hz(p), t0=0.0, t1=0.06, method="yin", search_cents=250)["cents"]
    rep.check("bend: the note starts at its written pitch (first 60 ms, cents above A4)", round(c0, 1), -10.0 <= c0 <= 45.0, "-10..+45 (the bend has begun)")
    drop = level_db(y, 1.9, 2.0) - level_db(y, 2.35, 2.45)
    rep.check("bend: the bent note is stopped at its written end (0.35 s after it)", round(drop, 1), drop >= 40.0, ">= 40 dB down")
    y = plain.render([N(p, 0.0, 2.5, 100, "sustain", params={"_take": 0, "vibrato": {"depth": 40, "rate": 5.5, "delay": 0.2}})], seed=12)
    r = measure_f0(y, midi_to_hz(p), t0=0.8, t1=2.3, method="yin", search_cents=200)
    rep.check("vibrato of 40 cents: mean pitch above the written note (a string is only bent up)", round(r["cents"], 1), 14.0 <= r["cents"] <= 26.0, "20+-6 cents")
    rep.check("vibrato of 40 cents: depth (standard deviation, cents)", round(r["std_cents"], 1), 10.0 <= r["std_cents"] <= 18.0, "14+-4 (a sine of 40 cents peak to peak)")
    plain_y = plain.render([N(p, 0.0, 2.5, 100, "sustain", params={"_take": 0})], seed=12)
    d = lufs_momentary_max(y) - lufs_momentary_max(plain_y)
    rep.check("vibrato does not change the level", round(d, 2), abs(d) <= 0.5, "+-0.5 dB")
    cl = clicks_away_from(y, [0.0, 2.5])
    rep.check("vibrato: clicks", len(cl), len(cl) == 0, "0")


def od_stops(rep, plains):
    for snd, pl in plains.items():
        y = pl.render([N(57, 0.0, 1.0, 96, "sustain", params={"_take": 0})], seed=5)
        drop = level_db(y, 0.9, 1.0) - level_db(y, 1.4, 1.5)
        rep.check(f"[{snd}] a stopped note is gone 0.4 s after its end", round(drop, 1), drop >= 40.0, ">= 40 dB down", f"60 dB down after {release_s(y, 1.0)} s")
        yr = pl.render([N(57, 0.0, 1.0, 96, "sustain", params={"_take": 0, "ring": True}), N(64, 3.5, 0.3, 60, "sustain")], seed=5)
        ring = level_db(yr, 0.9, 1.0) - level_db(yr, 1.4, 1.5)
        rep.check(f"[{snd}] params.ring: the note rings on past its end", round(ring, 1), ring <= 8.0, "<= 8 dB down")
        f = first_sound(y, 0.05)
        rep.check(f"[{snd}] the amplifier adds no delay: a note at 0 s sounds after (ms)", round(f * 1000, 2), 0.0 <= f <= 0.006, "0..6 ms")


def release_s(y, t_off):
    from core.analysis import release_report
    return release_report(y, t_off)["t60_s"]


def run_overdrive(iid: str) -> Report:
    rep = Report(iid)
    inst = od()
    plains = {snd: od(snd, humanize=False, limiter=False) for snd in OD_SOUNDS}
    check_calibration(rep)
    rep.check("the default sound", inst.default.sound, inst.default.sound == "rhythm", "rhythm")
    # the contract's battery on the default sound. Dynamics: an overdriven amplifier gives a harder stroke more
    # distortion and only a little more level (README): the rhythm sound's law spans 6.7 dB from velocity 30 to 120.
    standard_battery(rep, inst, pitched=["sustain", "staccato", "mute"], sustained=["sustain"], reference_art="sustain",
                     min_dyn_range_db=6.0, loudness_spread_db=3.0, pitch_method="yin")
    comp = {}
    for snd in OD_SOUNDS:
        tag = f"[{snd}] "
        od_pitch(rep, tag, plains[snd], 3 if snd == "rhythm" else 6)
        comp[snd] = od_levels(rep, tag, snd, plains[snd])
    rep.check("three sounds: compression at velocity 96, crunch < rhythm < lead", " < ".join(f"{comp[s]:.1f}" for s in OD_SOUNDS),
              comp["crunch"] + 6.0 <= comp["rhythm"] and comp["rhythm"] + 8.0 <= comp["lead"], "at least 6 and 8 dB apart")
    od_sustain(rep, guitars.INSTRUMENTS["guitar_electric"](humanize=False, limiter=False), plains)
    od_aliasing(rep)
    od_chords(rep, plains)
    od_mutes(rep, plains)
    od_params(rep, plains)
    od_bends(rep, plains["lead"])
    od_stops(rep, plains)
    check_repeats(rep, inst)
    check_playability(rep, inst)
    ev = None
    for snd in OD_SOUNDS:
        ev = tagged(rep, f"[{snd}] ", check_phrase, od(snd))
    y = inst.render(ev, seed=14)
    gains = [s["gain_db"] for s in inst.last_strokes]
    rep.info("phrase: the strokes' gains after the amplifier (dB), smallest / largest", round(min(gains), 2), f"{max(gains):.2f} ({len(gains)} strokes)")
    rep.check("phrase: limiter idle", round(inst.last_gr_db, 2), inst.last_gr_db <= 0.5, "<= 0.5 dB", f"peak {peak_db(y):.1f} dBFS")
    check_speed(rep, inst, ev)
    return rep


def run(iid: str) -> Report:
    if iid == "guitar_overdrive":
        return run_overdrive(iid)
    rep = Report(iid)
    inst = guitars.INSTRUMENTS[iid]()
    plain = guitars.INSTRUMENTS[iid](humanize=False, limiter=False)
    check_calibration(rep)
    standard_battery(rep, inst, pitched=["sustain", "staccato", "mute"], sustained=["sustain"], reference_art="sustain",
                     min_dyn_range_db=12.0, loudness_spread_db=3.0, pitch_method="yin")
    check_pitch(rep, inst, plain)
    check_levels(rep, inst, plain)
    check_stops(rep, inst, plain)
    check_repeats(rep, inst)
    check_strum(rep, inst, plain)
    check_articulations(rep, inst, plain)
    check_noise(rep, inst, plain)
    check_playability(rep, inst)
    ev = check_phrase(rep, inst)
    check_speed(rep, inst, ev)
    return rep


def _timed(iid: str):
    t0 = time.time()
    return run(iid), time.time() - t0


def main(ids):
    reports, ok = {}, True
    if len(ids) > 1:        # two processes (the contract's limit), the longest suite first; reports in the order asked
        from concurrent.futures import ProcessPoolExecutor
        order = sorted(ids, key=lambda i: i != "guitar_overdrive")
        with ProcessPoolExecutor(max_workers=2) as ex:
            done = dict(zip(order, ex.map(_timed, order)))
    else:
        done = {i: _timed(i) for i in ids}
    for iid in ids:
        rep, secs = done[iid]
        rep.t0 = time.time() - secs
        ok = rep.finish(None, exit=False) and ok
        reports[iid] = {"name": iid, "failures": len(rep.failures), "rows": rep.rows}
    if set(ids) == set(IDS):
        allr = {"name": "guitars", "failures": sum(r["failures"] for r in reports.values()), "ids": reports}
        (HERE / "test_results.json").write_text(json.dumps(allr, indent=1, default=str), encoding="utf-8", newline="\n")
    print("\nALL PASS" if ok else "\nFAILURES")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main(sys.argv[1:] or IDS)
