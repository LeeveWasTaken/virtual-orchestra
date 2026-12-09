"""Tests for the drums folder (taiko, bass_drum, snare). Run from the repo root:

    python music/instruments/drums/test_drums.py

core.testkit.standard_battery runs once per KEY through a one-key view of the instrument (the battery
probes pitches across a range; on a key map most of those pitches are unmapped keys). Skipped there and done
here instead: "pitch" (unpitched), "determinism" (the battery's second note is key+2/key-2: unmapped), and for
the ka (39) "loudness" (documented exception, checked below at its own target). Click checks use
drums_engine.spike_scan (the original, median-based core detector: more sensitive than the current core one). Drum-specific checks:
clipping/headroom, DC, clicks and truncated tails, round-robin level consistency, monotonic velocity curve
and brightness, roll evenness (envelope modulation spectrum), crescendo rolls, roll-into-hit, choke, onset
timing, playability of the key map, determinism, run time. Exits 1 on any failure; writes test_results.json
and calibration.json.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np                                                     # noqa: E402
from scipy import signal                                               # noqa: E402

from core import SR                                                    # noqa: E402
from core.analysis import (click_score, dc_offset, loudness_curve, lufs_momentary_max,  # noqa: E402
                           peak_db, spectral_centroid, true_peak_db)
from drums_engine import spike_scan as find_clicks                     # noqa: E402  (stricter: see README)
from core.events import NoteEvent                                      # noqa: E402
from core.instrument import Instrument, PlayabilityError               # noqa: E402
from core.samples import load_sample                                   # noqa: E402
from core.paths import library                                         # noqa: E402
from core.testkit import Report, standard_battery                      # noqa: E402

from drums_engine import measure                                       # noqa: E402
from drums_patterns import GROOVES                                     # noqa: E402
from instrument import INSTRUMENTS                                     # noqa: E402

T0 = time.time()
rep = Report("drums")

# per-key loudness targets at v96 (momentary max, LUFS): REF -20 + LEVEL_DB (see README)
SPACING = {"taiko": 1.6, "bass_drum": 3.2, "snare": 0.8}     # s between hits in round-robin runs


class KeyView(Instrument):
    """One key of a key-mapped instrument seen as an instrument whose ranges are that key only."""

    def __init__(self, inst, key):
        super().__init__()
        self.inst, self.key = inst, key
        self.id = f"{inst.id}[{key}]"
        self.ranges = {a: (key, key) for a in sorted(inst.KEYMAP[key]["arts"], key=lambda a: a != "hit")}
        self.max_polyphony = inst.max_polyphony
        self.tail = inst.tail
        self.unpitched = True

    def render(self, notes, seed=0, strict=True):
        return self.inst.render(notes, seed=seed, strict=strict)


def mono(y):
    return y.mean(axis=1).astype(np.float64)


def onset_ms(y, t_event, rel_db=-30.0, look=0.06):
    """Energy onset relative to the event start: first sample whose |x| exceeds rel_db below the local
    maximum (event start - 10 ms .. + look)."""
    m = np.abs(mono(y))
    s0 = int(t_event * SR) - int(0.01 * SR)
    seg = m[max(0, s0): int(t_event * SR) + int(look * SR)]
    thr = seg.max() * 10 ** (rel_db / 20)
    i = int(np.argmax(seg > thr))
    return (max(0, s0) + i - t_event * SR) / SR * 1000.0


def slow_modulation(y, t0, t1, band=(0.3, 4.0), edge=0.25):
    """Roll evenness: 10 ms RMS envelope (dB) over [t0, t1], linear trend removed. Returns (std of its
    0.3-4 Hz part in dB, evaluated `edge` s inside both ends so the zero-phase filter's edge transients
    do not count; peak of the modulation spectrum in the band re its median over 0.3-20 Hz in dB; frequency
    of that peak). Stroke-rate modulation (> 6 Hz) is outside the band: that is the roll itself."""
    m = mono(y)[int(t0 * SR): int(t1 * SR)]
    w = int(0.01 * SR)
    nf = len(m) // w
    e = 10 * np.log10((m[: nf * w].reshape(nf, w) ** 2).mean(axis=1) + 1e-20)
    tt = np.arange(nf)
    e = e - np.polyval(np.polyfit(tt, e, 1), tt)
    sos = signal.butter(2, band, "band", fs=100.0, output="sos")
    slow = signal.sosfiltfilt(sos, e, padtype="even")
    k = int(edge * 100)
    E = np.abs(np.fft.rfft(e * np.hanning(nf), 8192))
    f = np.fft.rfftfreq(8192, 0.01)
    inb = (f >= band[0]) & (f <= band[1])
    ref = np.median(E[(f >= 0.3) & (f <= 20)]) + 1e-12
    i = int(np.argmax(E[inb]))
    return float(np.std(slow[k: nf - k])), float(20 * np.log10(E[inb][i] / ref)), float(f[inb][i])


def release_rise_50ms(y, t_off, floor_db=-80.0):
    """Largest rise (dB) of the 50 ms-window RMS envelope (10 ms hop) after t_off + 50 ms, above floor_db.
    (The battery's 10 ms windows read the 18 Hz beating of a 43 Hz + 61 Hz bass drum decay as 'rises'.)"""
    m = mono(y)
    w, h = int(0.05 * SR), int(0.01 * SR)
    starts = np.arange(int((t_off + 0.05) * SR), len(m) - w, h)
    e = np.array([10 * np.log10(np.mean(m[a: a + w] ** 2) + 1e-20) for a in starts])
    below = np.nonzero(e < floor_db)[0]
    e = e[: below[0]] if len(below) else e
    return float(np.max(e - np.minimum.accumulate(e))) if len(e) > 1 else 0.0


def attack_brightness(y, t0=0.0, win=0.04, hz=2000.0):
    """dB of energy above `hz` re total energy in the first `win` s of a stroke (the stick attack)."""
    seg = mono(y)[int(t0 * SR): int((t0 + win) * SR)]
    hf = signal.sosfilt(signal.butter(4, hz, "high", fs=SR, output="sos"), seg)
    return float(10 * np.log10((hf ** 2).sum() / ((seg ** 2).sum() + 1e-20) + 1e-20))


def per_hit_lufs(y, times, win=0.5):
    t, lk = loudness_curve(y, 0.4, 0.01)
    return [float(lk[(t >= a) & (t <= a + win)].max()) for a in times]


def rename_new(rows_before, prefix):
    for r in rep.rows[rows_before:]:
        r["check"] = f"{prefix} {r['check']}"


# ================================================================================================ run
insts = {iid: INSTRUMENTS[iid]() for iid in ("taiko", "bass_drum", "snare")}
calib = {}
for iid, inst in insts.items():
    t1 = time.time()
    inst.calibrate()
    calib[iid] = inst.calibration()
    rep.info(f"{iid} calibration time (s)", round(time.time() - t1, 2))

# ---------------------------------------------------------------------- 1. standard battery, per key
for iid, inst in insts.items():
    for key, spec in inst.KEYMAP.items():
        view = KeyView(inst, key)
        skip = ["pitch", "determinism"] + (["loudness"] if (iid, key) == ("taiko", 39) else [])
        n0 = len(rep.rows)
        standard_battery(rep, view, pitched=[], sustained=[], reference_art="hit", skip=tuple(skip))
        rename_new(n0, f"{iid}[{key}]")

# bass drum release, 50 ms windows (see release_rise_50ms)
for v in (40, 100, 127):
    y = insts["bass_drum"].render([NoteEvent(35, 0.0, 1.0, v, "hit")], seed=7)
    r = release_rise_50ms(y, 1.0)
    rep.check(f"bass_drum[35] release v{v}: no re-swell (50 ms RMS)", round(r, 2), r < 4.0, "rise < 4 dB")
    end = 20 * np.log10(np.abs(y[-int(0.05 * SR):]).max() + 1e-12)
    rep.check(f"bass_drum[35] release v{v}: tail reaches silence", round(end, 1), end < -70, "end < -70 dBFS")

# ka: documented exception (a ~60 ms click; peak-matched to the other drums, see README)
ka = insts["taiko"]
y = ka.render([NoteEvent(39, 0.0, 0.2, 96, "hit")], seed=2)
v = lufs_momentary_max(y)
ka_target = -20.0 + ka.LEVEL_DB[39]
rep.check(f"taiko[39] ka reference level vel96 (exception {ka_target:.0f})", round(v, 2), abs(v - ka_target) <= 2.0,
          f"{ka_target:.0f}+-2 LUFS(M max)")
rep.info("taiko[39] ka peak vel96 (dBFS)", round(peak_db(y), 2), "peak-matched to the drums (~ -6.5)")

# ---------------------------------------------------------------------- 2. playability of the key map
bad = {"taiko": [(40, "hit"), (39, "roll"), (43, "roll"), (36.5, "hit")], "bass_drum": [(36, "hit"), (35, "sustain")],
       "snare": [(39, "hit"), (40, "roll"), (41, "hit")]}
for iid, cases in bad.items():
    for k, a in cases:
        try:
            insts[iid].render([NoteEvent(k, 0.0, 0.5, 90, a)])
            ok = False
        except PlayabilityError:
            ok = True
        rep.check(f"{iid} rejects key {k} '{a}'", ok, ok, "PlayabilityError")

# ---------------------------------------------------------------------- 3. onsets, tails, clicks per key/art
for iid, inst in insts.items():
    worst_on = 0.0
    for key, spec in inst.KEYMAP.items():
        for art in spec["arts"]:
            for v in (30, 96, 127):
                dur = 2.0 if art == "roll" else (0.3 if art == "choke" else 0.25)
                t_ev = 0.4371
                y = inst.render([NoteEvent(key, t_ev, dur, v, art)], seed=3)
                on = onset_ms(y, t_ev)
                worst_on = max(worst_on, abs(on - 1.0))
                rep.check(f"{iid}[{key}] {art} v{v} onset (ms)", round(on, 2), -0.5 <= on <= 3.0, "0..3 ms after event")
                end_db = 20 * np.log10(np.abs(y[-int(0.05 * SR):]).max() + 1e-12)
                if v == 127:
                    rep.check(f"{iid}[{key}] {art} v127 tail ends silent (dBFS)", round(end_db, 1), end_db < -70, "< -70")
                    # no clicks after the attack / after the roll (truncated tails, cut-offs)
                    t_from = t_ev + (dur if art == "roll" else 0.0) + 0.06
                    cl = [c for c in find_clicks(y, threshold_db=15.0, floor_db=-75.0) if c[0] > t_from]
                    rep.check(f"{iid}[{key}] {art} v127 clicks in decay", len(cl), len(cl) == 0, "0", str(cl[:3]))
    rep.info(f"{iid} worst onset deviation from 1 ms (ms)", round(worst_on, 2))

# ---------------------------------------------------------------------- 4. round robins: level consistency
for iid, inst in insts.items():
    sp = SPACING[iid]
    for key, spec in inst.KEYMAP.items():
        for v in (50, 96, 120):
            times = [0.2 + i * sp for i in range(8)]
            spreads, sds = [], []
            for sd in (4, 5, 6):        # worst of three seeds: a single run can pass by luck
                y = inst.render([NoteEvent(key, t, 0.2, v, "hit") for t in times], seed=sd)
                vals = per_hit_lufs(y, times)
                spreads.append(max(vals) - min(vals))
                sds.append(float(np.std(vals)))
            rng_db = max(spreads)
            rep.check(f"{iid}[{key}] RR level spread v{v} (8 hits, worst of 3 seeds)", round(rng_db, 2), rng_db <= 3.0,
                      "<= 3 dB (+-1.5)", f"std {np.mean(sds):.2f} dB")
            if v == 96:   # successive hits must not be identical (machine gun)
                y = inst.render([NoteEvent(key, t, 0.2, v, "hit") for t in times], seed=4)
                segs = [mono(y)[int(t * SR): int(t * SR) + int(0.2 * SR)] for t in times[:4]]
                same = any(np.allclose(segs[i], segs[i + 1], atol=1e-6) for i in range(3))
                rep.check(f"{iid}[{key}] successive hits differ", not same, not same)

# ---------------------------------------------------------------------- 4b. machine gun: attack repetition
HP1K = signal.butter(4, 1000, "high", fs=SR, output="sos")


def attack_xcorr(a, b, lag=48):
    """Max normalised cross-correlation (+-1 ms) of two strokes' >1 kHz attacks (first 40 ms). Identical
    sample replays score ~1.0; two different real takes of the same layer score 0.26-0.5 (measured on the
    library: giant drum f_1/f_2 0.26, mf_1/mf_2 0.38, bass drum mf1/mf2 0.53)."""
    n = min(len(a), len(b))
    a, b = a[:n], b[:n]
    best = 0.0
    for l in range(-lag, lag + 1, 2):
        x, y_ = (a[l:], b[: n - l]) if l >= 0 else (a[:l], b[-l:])
        best = max(best, float(np.dot(x, y_) / (np.linalg.norm(x) * np.linalg.norm(y_) + 1e-20)))
    return best


for iid, inst in insts.items():
    sp = 3.2 if iid == "bass_drum" else 0.6
    for key in inst.KEYMAP:
        adj_w, frac_w = 0.0, 0.0
        for v in (50, 96, 120):
            times = [0.2 + i * sp for i in range(16)]
            y = mono(inst.render([NoteEvent(key, t, 0.1, v, "hit") for t in times], seed=4))
            segs = []
            for t in times:
                s0 = int(t * SR)
                segs.append(signal.sosfilt(HP1K, y[s0 - 480: s0 + int(0.04 * SR)])[480:])
            adj = float(np.mean([attack_xcorr(segs[i], segs[i + 1]) for i in range(15)]))
            pairs = np.array([attack_xcorr(segs[i], segs[j]) for i in range(16) for j in range(i + 1, 16)])
            adj_w, frac_w = max(adj_w, adj), max(frac_w, float(np.mean(pairs > 0.9)))
        rep.check(f"{iid}[{key}] machine gun: successive attacks correlation (worst of v50/96/120)", round(adj_w, 2),
                  adj_w <= 0.6, "<= 0.6 (real takes 0.26-0.53)")
        rep.check(f"{iid}[{key}] machine gun: near-identical attack pairs in 16 hits", round(100 * frac_w, 1),
                  frac_w <= 0.25, "<= 25 % of pairs > 0.9")

# ---------------------------------------------------------------------- 5. velocity curve + brightness
for iid, inst in insts.items():
    for key, spec in inst.KEYMAP.items():
        vels = [8, 16, 24, 32, 40, 48, 56, 64, 72, 80, 88, 96, 104, 112, 120, 127]
        L, C, H = [], [], []
        for v in vels:
            y = inst.render([NoteEvent(key, 0.0, 0.2, v, "hit")], seed=5)
            L.append(lufs_momentary_max(y))
            C.append(spectral_centroid(y[: int(0.3 * SR)]))
            H.append(attack_brightness(y))
        drops = [L[i] - L[i + 1] for i in range(len(L) - 1)]
        worst = max(drops)
        rep.check(f"{iid}[{key}] velocity curve monotonic", round(-worst, 2), worst <= 0.3,
                  "each step rises (>-0.3 dB)", f"v8 {L[0]:.1f} .. v127 {L[-1]:.1f} LUFS")
        rep.info(f"{iid}[{key}] dynamic range v8..v127 (dB)", round(L[-1] - L[0], 1))
        c = {v: C[vels.index(v)] for v in (32, 64, 96, 127)}
        hb = {v: H[vels.index(v)] for v in (32, 64, 96, 127)}
        rep.info(f"{iid}[{key}] centroid v32/v64/v96/v127 (Hz)", f"{c[32]:.0f} / {c[64]:.0f} / {c[96]:.0f} / {c[127]:.0f}")
        d_hb = hb[127] - hb[32]
        cr = c[127] / c[32]
        rep.check(f"{iid}[{key}] brighter when harder (attack HF share v32->v127, dB)", round(d_hb, 2),
                  d_hb >= 2.0 or cr >= 1.08, ">= +2 dB or centroid >= 1.08x",
                  f"{hb[32]:.1f} / {hb[64]:.1f} / {hb[96]:.1f} / {hb[127]:.1f} dB >2 kHz in first 40 ms; centroid x{cr:.2f}")

# ---------------------------------------------------------------------- 6. rolls: evenness, crescendo, into a hit
STD_LIMIT = 1.5
PULSE_LIMIT = 15.0
# reference (info): the evenness of the recorded take each sample roll is built from (layer nearest v96)
take_ref = {}
for iid, attr in (("bass_drum", {35: "roller"}), ("snare", {38: "roll_sn", 37: "roll_ns"})):
    for key, name in attr.items():
        roller = getattr(insts[iid], name)
        L = min(roller.layers, key=lambda L: abs(L.vel - 96))
        start, a, b, stop, _ = roller.geometry(L)
        x = np.asarray(load_sample(L.prep.path), dtype=np.float64)
        s_, pk_, f_ = slow_modulation(x, start + 0.3, min(b, start + 3.5))
        take_ref[(iid, key)] = (s_, pk_)
        rep.info(f"roll evenness reference: {iid}[{key}] raw take {Path(L.prep.rel).name} slow std (dB)", round(s_, 2),
                 f"pulse peak {pk_:.1f} dB at {f_:.2f} Hz")
for iid, inst in insts.items():
    for key, spec in inst.KEYMAP.items():
        if "roll" not in spec["arts"]:
            continue
        lim_s, lim_p = STD_LIMIT, PULSE_LIMIT
        for D in (4.0, 12.0):     # mean over 3 seeds: a 3 s analysis window is a noisy statistic
            ms = [slow_modulation(inst.render([NoteEvent(key, 0.0, D, 96, "roll")], seed=sd), 0.5, D - 0.3)
                  for sd in (6, 16, 26)]
            s, pk = float(np.mean([m_[0] for m_ in ms])), float(np.max([m_[1] for m_ in ms]))
            f = ms[int(np.argmax([m_[1] for m_ in ms]))][2]
            rep.check(f"{iid}[{key}] roll {D:.0f}s evenness: slow std (dB)", round(s, 2), s <= lim_s,
                      f"<= {lim_s:.2f} dB", "0.3-4 Hz envelope fluctuation, mean of 3 seeds")
            rep.check(f"{iid}[{key}] roll {D:.0f}s no loop pulse (dB)", round(pk, 1), pk <= lim_p,
                      f"<= {lim_p:.1f} dB", f"strongest 0.3-4 Hz modulation at {f:.2f} Hz")
        # crescendo roll pp -> ff: loudness rises, no dips
        D = 4.0
        y = inst.render([NoteEvent(key, 0.0, D, 120, "roll", expr=[[0.0, 0.15], [D, 1.0]])], seed=7)
        t, lk = loudness_curve(y, 0.4, 0.05)
        m = (t > 0.4) & (t < D - 0.1)
        seg = lk[m]
        rise = float(seg[-5:].mean() - seg[:5].mean())
        dip = float(np.max(np.maximum.accumulate(seg) - seg))
        rep.check(f"{iid}[{key}] crescendo roll rise (dB)", round(rise, 1), rise >= 12.0, ">= 12 dB")
        rep.check(f"{iid}[{key}] crescendo roll no dip (dB)", round(dip, 2), dip <= 3.0, "<= 3 dB below running max")
        # roll swell into a hit: the hit lands on the roll (no gap before it), clean roll release
        hit_key = {"taiko": 43 if key == 36 else key, "bass_drum": 35, "snare": 40 if key == 38 else 37}[iid]
        y = inst.render([NoteEvent(key, 0.0, 3.0, 110, "roll", expr=[[0.0, 0.2], [3.0, 1.0]]),
                         NoteEvent(hit_key, 3.0, 0.3, 120, "hit")], seed=8)
        t, lk = loudness_curve(y, 0.1, 0.01)
        before = float(lk[(t > 2.75) & (t < 2.95)].min())
        peak_roll = float(lk[(t > 2.4) & (t < 2.95)].max())
        rep.check(f"{iid}[{key}] roll into hit: no gap before the hit (dB)", round(peak_roll - before, 2),
                  peak_roll - before <= 6.0, "<= 6 dB sag in the last 250 ms")
# roll note-off clicks at other velocities (the battery checks v100)
for iid, inst in insts.items():
    for key, spec in inst.KEYMAP.items():
        if "roll" in spec["arts"]:
            for v in (40, 127):
                y = inst.render([NoteEvent(key, 0.2, 1.7, v, "roll")], seed=9)
                sc = click_score(y, 1.9)
                rep.check(f"{iid}[{key}] roll note-off click v{v}", round(sc, 2), sc < 12.0, "< 12 dB")

# ---------------------------------------------------------------------- 7. choke
bd = insts["bass_drum"]
y = bd.render([NoteEvent(35, 0.2, 0.5, 110, "choke")], seed=10)
w = int(0.01 * SR)
env = 20 * np.log10(np.sqrt((mono(y)[: len(y) // w * w].reshape(-1, w) ** 2).mean(axis=1)) + 1e-12)
at_off = env[int(0.69 / 0.01)]
after = env[int(0.88 / 0.01)]
rep.check("bass_drum choke: damped 180 ms after note-off (dB)", round(at_off - after, 1), at_off - after >= 40, ">= 40 dB")

# ---------------------------------------------------------------------- 8. grooves: headroom, DC, clicks, determinism
for iid, inst in insts.items():
    ev = GROOVES[iid]()
    a = inst.render(ev, seed=11)
    b = inst.render(ev, seed=11)
    c = inst.render(ev, seed=12)
    same = bool(np.array_equal(a, b))
    rep.check(f"{iid} groove deterministic (same seed)", same, same)
    diff = not np.array_equal(a, c)
    rep.check(f"{iid} groove differs with another seed", diff, diff)
    pk, tp = peak_db(a), true_peak_db(a)
    rep.check(f"{iid} groove peak", round(pk, 2), pk < -1.0, "< -1 dBFS")
    rep.check(f"{iid} groove true peak", round(tp, 2), tp < -0.5, "< -0.5 dBTP")
    dc = float(np.max(np.abs(dc_offset(a))))
    rep.check(f"{iid} groove DC", dc, dc < 1e-3, "< 1e-3")
    # clicks anywhere except at strokes: exclude [start-2 ms, start+60 ms] of hits and whole roll spans
    excl = []
    for e in ev:
        excl.append((e.start - 0.002, e.start + (e.duration + 0.08 if e.articulation == "roll" else 0.06)))
    cl = [c_ for c_ in find_clicks(a, threshold_db=15.0, floor_db=-70.0) if not any(x0 <= c_[0] <= x1 for x0, x1 in excl)]
    rep.check(f"{iid} groove clicks outside strokes", len(cl), len(cl) == 0, "0", str(cl[:3]))
    rep.info(f"{iid} groove loudness (M max, LUFS)", round(lufs_momentary_max(a), 1))

# simultaneous strokes (several players / two sticks at once) at ff
chords = {"taiko": [36, 38, 41], "bass_drum": [35, 35], "snare": [38, 40]}
for iid, keys in chords.items():
    evs = [NoteEvent(k, 0.1 + 0.012 * i, 0.3, 127, "hit") for i, k in enumerate(keys)]
    y = insts[iid].render(evs, seed=13)
    pk, tp = peak_db(y), true_peak_db(y)
    rep.check(f"{iid} simultaneous strokes {keys} v127 peak", round(pk, 2), pk < -1.0, "< -1 dBFS")
    rep.check(f"{iid} simultaneous strokes {keys} v127 true peak", round(tp, 2), tp < -0.5, "< -0.5 dBTP")

# ensemble hit: spread in time and space
y = insts["taiko"].render([NoteEvent(43, 0.0, 0.3, 110, "hit")], seed=14)
seg = y[: int(0.6 * SR)].astype(np.float64)
corr = float(np.corrcoef(seg[:, 0], seg[:, 1])[0, 1])
rep.check("taiko[43] ensemble is spread in space (L/R correlation)", round(corr, 3), corr < 0.97, "< 0.97")
h = signal.sosfilt(signal.butter(4, 1500, "high", fs=SR, output="sos"), mono(y))
e1 = (h[: int(0.004 * SR)] ** 2).sum()
e2 = (h[int(0.004 * SR): int(0.025 * SR)] ** 2).sum()
rep.check("taiko[43] ensemble strokes spread in time (attack energy after 4 ms)", round(float(e2 / (e1 + 1e-20)), 2),
          e2 > e1, "> energy of the first 4 ms")

# ---------------------------------------------------------------------- 9. prepared samples: no ticks in decays
from drums_engine import spike_scan as _fc                             # noqa: E402
from drums_engine import prepare as _prep                               # noqa: E402
n_bad, n_all, bad_names = 0, 0, []
for iid, inst in insts.items():
    for attr in dir(inst):
        sset = getattr(inst, attr, None)
        if hasattr(sset, "all_preps"):
            for p in sset.all_preps():
                n_all += 1
                cl = [c for c in _fc(np.asarray(_prep(p), dtype=np.float64), threshold_db=15.0, floor_db=-90.0) if c[0] > 0.02]
                if cl:
                    n_bad += 1
                    bad_names.append(Path(p.rel).name)
rep.check(f"prepared one-shots with HF spikes after the attack (of {n_all})", n_bad, n_bad == 0, "0", str(bad_names[:4]))
# every prepared one-shot starts on the grid: -30 dB crossing 0.5..2.5 ms into the array (1 ms pre-roll)
late = []
for iid, inst in insts.items():
    for attr in dir(inst):
        sset = getattr(inst, attr, None)
        if hasattr(sset, "all_preps"):
            for p in sset.all_preps():
                x = np.abs(np.asarray(_prep(p), dtype=np.float64)).max(axis=1)
                on = float(np.argmax(x > x.max() * 10 ** (-30 / 20)) / SR * 1000)
                if not 0.5 <= on <= 2.5:
                    late.append((Path(p.rel).name, round(on, 2)))
rep.check(f"prepared one-shots starting 0.5-2.5 ms into the sample (of {n_all})", n_all - len(late), not late,
          "all", str(late[:4]))

# ---------------------------------------------------------------------- 10. bookkeeping
for iid, inst in insts.items():
    for key in inst.KEYMAP:
        y = inst.render([NoteEvent(key, 0.0, 0.3, 96, "hit")], seed=15)
        rep.info(f"{iid}[{key}] v96 hit: M max LUFS / peak dBFS", f"{lufs_momentary_max(y):.1f} / {peak_db(y):.1f}")

# punch of the big drums: attack prominence in the 200 Hz-4 kHz band (max 5 ms energy in the first 30 ms re
# the mean of 100-400 ms). Raw library references: giant drum f_1 31.5, f_2 29.5, Bass Drum 2 ff 15.4 dB.
BP = signal.butter(4, (200, 4000), "band", fs=SR, output="sos")
for iid, key in (("taiko", 36), ("taiko", 38), ("taiko", 43), ("bass_drum", 35)):
    vals = []
    for sd in (1, 2, 3):
        h = signal.sosfilt(BP, mono(insts[iid].render([NoteEvent(key, 0.0, 0.2, 110, "hit")], seed=sd)))
        w5 = int(0.005 * SR)
        e5 = max(np.mean(h[i: i + w5] ** 2) for i in range(0, int(0.03 * SR), w5 // 2))
        vals.append(10 * np.log10(e5 / (np.mean(h[int(0.1 * SR): int(0.4 * SR)] ** 2) + 1e-20)))
    rep.info(f"{iid}[{key}] v110 attack prominence 200-4k (dB)", round(float(np.mean(vals)), 1))

samples = {}
for iid, inst in insts.items():
    sets = [getattr(inst, a) for a in dir(inst) if hasattr(getattr(inst, a, None), "all_preps")]
    for s in sets:
        for p in s.all_preps():
            lu, pk = measure(p)
            samples[f"{p.lib}:{p.rel} ({p.semis:+.1f} st)"] = {"lufs_m_max": round(lu, 2), "peak_dbfs": round(pk, 2)}
(HERE / "calibration.json").write_text(json.dumps({"note": "per-key trims measured at run time (deterministic); "
                                                   "per-sample loudness after preparation (before normalisation)",
                                                   "instruments": calib, "samples": samples}, indent=1), encoding="utf-8", newline="\n")
dt = time.time() - T0
rep.check("test run time (s)", round(dt, 1), dt < 180.0, "< 180 s")
rep.finish(HERE / "test_results.json")
