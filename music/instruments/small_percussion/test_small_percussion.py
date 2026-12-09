"""Tests for the small_percussion folder (aux_percussion, hand_drums, toms). Run from the repo root:

    python music/instruments/small_percussion/test_small_percussion.py        (or: python music/vo.py test small_percussion)

core.testkit.standard_battery runs once per KEY through a one-key view of the instrument (the battery probes
pitches across a range; on a key map most of them are unmapped keys). Skipped there and done here instead:
"pitch" (unpitched), "determinism" (the battery's second note is key +- 2: unmapped), and "loudness" for the keys
whose level is peak-matched below the reference (each is checked against its own documented target).

Own checks, for EVERY key of every map: the attack within 2 ms of the event time (every velocity layer, several
seeds, measured on the output with this file's own detectors), the level at velocity 96, the velocity curve
without a step down, headroom (sample and true peak), alternating takes, tails that end silent, no click that
the source recording does not have; for every roll: first stroke on the event, level, evenness, crescendo,
note-off, any length; choke; key-map playability; grooves (determinism in this and in a fresh process, seeds,
headroom, DC). Exits 1 on any failure; writes test_results.json and calibration.json.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np                                                     # noqa: E402
from scipy import signal                                               # noqa: E402

from core import SR                                                    # noqa: E402
from core.analysis import (click_score, dc_offset, find_clicks, loudness_curve, lufs_momentary_max,  # noqa: E402
                           peak_db, spectral_centroid, true_peak_db)
from core.events import NoteEvent                                      # noqa: E402
from core.instrument import Instrument, PlayabilityError               # noqa: E402
from core.samples import load_sample                                   # noqa: E402
from core.testkit import Report, standard_battery                      # noqa: E402

from instrument import INSTRUMENTS                                     # noqa: E402
from small_percussion_engine import (MAX_LIMIT_DB, PEAK_STROKE_DB, REF_LUFS, ROLL_REL_DB, RecordedRoll,  # noqa: E402
                                     prepare, vel_db)
from small_percussion_patterns import GROOVES, demo                    # noqa: E402

IDS = ("aux_percussion", "hand_drums", "toms")
ATTACK_TOL_MS = 2.0
# sounds made of many small impacts (jingles, beads, a scraped or rattling body): their decays are full of real
# transients, so the click scan compares them with the source recording instead of expecting none
RATTLE = {"aux_percussion": {30, 40, 44, 54, 55, 58, 69, 70, 73, 74, 82, 83}, "hand_drums": set(), "toms": set()}


def groove_hashes() -> dict:
    out = {}
    for iid in IDS:
        y = INSTRUMENTS[iid]().render(GROOVES[iid](), seed=11)
        out[iid] = hashlib.sha256(np.ascontiguousarray(y).tobytes()).hexdigest()
    return out


if __name__ == "__main__" and "--hashes" in sys.argv:      # the fresh-process half of the determinism check
    print(json.dumps(groove_hashes()))
    sys.exit(0)

T0 = time.time()
rep = Report("small_percussion")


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


def cpu_seconds() -> float:
    """CPU time of this process and its children: 16 sessions share this machine, wall time says little."""
    t = os.times()
    return float(t[0] + t[1] + t[2] + t[3])


# ---- this file's own attack detectors (same definitions as the engine, other code) ----------------------------
def envelope(x: np.ndarray, win: float) -> np.ndarray:
    m = np.abs(x).max(axis=1).astype(np.float64) ** 2
    k = max(1, int(round(win * SR)))
    c = np.concatenate([[0.0], np.cumsum(m)])
    lo = np.clip(np.arange(len(m)) - k // 2, 0, len(m))
    hi = np.clip(np.arange(len(m)) - k // 2 + k, 0, len(m))
    return np.sqrt(np.maximum(c[hi] - c[lo], 0.0) / k)


def attack_ms(y: np.ndarray, t_ev: float, kind: str, search: float = 0.0, before: float = 0.35, after: float = 0.6) -> float:
    """Where the attack of the stroke written at t_ev is, in ms relative to t_ev.
    strike: the 0.5 ms envelope first reaches -20 dB of its maximum. gesture: the 10 ms envelope first reaches
    -6 dB (half) of its maximum (the half-rise). The marks are in dB: a shaker's up-stroke sits within 0.5 % of its
    half-way level for 4 ms, and '0.5' against '-6 dB = 0.5012' moved its attack by 1.9 ms (README, iteration 8)."""
    s0 = max(0, int(round(t_ev * SR)) - int(before * SR))
    seg = y[s0: int(round(t_ev * SR)) + int(after * SR)]
    if kind == "gesture":
        e = envelope(seg, 0.010)
        n = len(e) if search <= 0 else min(len(e), int(round(t_ev * SR)) - s0 + int(search * SR))
        i = int(np.argmax(e[:n] >= 10.0 ** (-6.0 / 20.0) * e[:n].max()))
    else:
        e = envelope(seg, 0.0005)
        i = int(np.argmax(e >= 10.0 ** (-20.0 / 20.0) * e.max()))
    return (s0 + i - t_ev * SR) / SR * 1000.0


def slow_modulation(y, t0, t1, band=(0.3, 4.0), edge=0.25):
    """Roll evenness: 10 ms RMS envelope (dB) over [t0, t1], linear trend removed. Returns (std of its 0.3-4 Hz
    part in dB, `edge` s inside both ends; peak of the modulation spectrum in that band re its median over
    0.3-20 Hz in dB; frequency of that peak). Faster modulation is the roll itself."""
    m = mono(y)[int(t0 * SR): int(t1 * SR)]
    w = int(0.01 * SR)
    nf = len(m) // w
    e = 10 * np.log10((m[: nf * w].reshape(nf, w) ** 2).mean(axis=1) + 1e-20)
    tt = np.arange(nf)
    e = e - np.polyval(np.polyfit(tt, e, 1), tt)
    slow = signal.sosfiltfilt(signal.butter(2, band, "band", fs=100.0, output="sos"), e, padtype="even")
    k = int(edge * 100)
    E = np.abs(np.fft.rfft(e * np.hanning(nf), 8192))
    f = np.fft.rfftfreq(8192, 0.01)
    inb = (f >= band[0]) & (f <= band[1])
    ref = np.median(E[(f >= 0.3) & (f <= 20)]) + 1e-12
    i = int(np.argmax(E[inb]))
    return float(np.std(slow[k: nf - k])), float(20 * np.log10(E[inb][i] / ref)), float(f[inb][i])


def attack_brightness(y, win=0.04, hz=2000.0):
    """dB of energy above `hz` re the total energy in the first `win` s after the event (the event is at 0)."""
    seg = mono(y)[: int(win * SR)]
    hf = signal.sosfilt(signal.butter(4, hz, "high", fs=SR, output="sos"), seg)
    return float(10 * np.log10((hf ** 2).sum() / ((seg ** 2).sum() + 1e-20) + 1e-20))


def per_hit_lufs(y, times, win=0.5):
    t, lk = loudness_curve(y, 0.4, 0.01)
    return [float(lk[(t >= a) & (t <= a + win)].max()) for a in times]


HP1K = signal.butter(4, 1000, "high", fs=SR, output="sos")


def attack_xcorr(a, b, lag=48):
    """Max normalised cross-correlation (+-1 ms) of two strokes' >1 kHz attacks (first 40 ms): a replayed sample
    scores ~1.0, two real takes of one stroke far less."""
    n = min(len(a), len(b))
    a, b = a[:n], b[:n]
    best = 0.0
    for lg in range(-lag, lag + 1, 2):
        x, y_ = (a[lg:], b[: n - lg]) if lg >= 0 else (a[:lg], b[-lg:])
        best = max(best, float(np.dot(x, y_) / (np.linalg.norm(x) * np.linalg.norm(y_) + 1e-20)))
    return best


def rename_new(rows_before, prefix):
    for r in rep.rows[rows_before:]:
        r["check"] = f"{prefix} {r['check']}"


def worst(rows_before) -> int:
    return sum(1 for r in rep.rows[rows_before:] if r["ok"] is False)


# ================================================================================================ run
CPU0 = cpu_seconds()
insts = {iid: INSTRUMENTS[iid]() for iid in IDS}
calib = {}
for iid, inst in insts.items():
    t1 = time.time()
    calib[iid] = inst.calibration()                     # prepares every take once (cached for the rest of the run)
    rep.info(f"{iid} take preparation (s)", round(time.time() - t1, 2), f"{len(inst.KEYMAP)} keys")
level = {iid: {k: (insts[iid].sounds[k].level_db()) for k in insts[iid].KEYMAP} for iid in IDS}

# ---------------------------------------------------------------------- 1. standard battery, per key
rep.info("time before section 1 (s)", round(time.time() - T0, 1))
for iid, inst in insts.items():
    n0 = len(rep.rows)
    for key in sorted(inst.KEYMAP):
        skip = ["pitch", "determinism"] + (["loudness"] if level[iid][key] < -1.5 else [])
        if (iid, key) == ("aux_percussion", 58):    # the vibraslap's rattle comes in bursts: its 50 ms envelope rises
            skip.append("release")                  # by more than 4 dB between them (its tail is checked in section 7)
        n1 = len(rep.rows)
        standard_battery(rep, KeyView(inst, key), pitched=[], sustained=[], reference_art="hit", skip=tuple(skip))
        rename_new(n1, f"{iid}[{key}]")
    rep.info(f"{iid} standard battery: rows / failures", f"{len(rep.rows) - n0} / {worst(n0)}")

# ---------------------------------------------------------------------- 2. playability of the key maps
rep.info("time before section 2 (s)", round(time.time() - T0, 1))
bad = {"aux_percussion": [(41, "hit"), (75, "roll"), (42, "choke"), (81.5, "hit"), (81, "sustain")],
       "hand_drums": [(58, "hit"), (68, "roll"), (60, "choke"), (77, "hit")],
       "toms": [(43, "hit"), (48, "roll"), (50, "choke"), (50.3, "hit")]}
for iid, cases in bad.items():
    for k, a in cases:
        try:
            insts[iid].render([NoteEvent(k, 0.0, 0.5, 90, a)])
            ok = False
        except PlayabilityError:
            ok = True
        rep.check(f"{iid} rejects key {k} '{a}'", ok, ok, "PlayabilityError")
    d = insts[iid].describe()
    ok = set(d.get("keymap", {})) == set(insts[iid].KEYMAP) and all(insts[iid].KEYS[n] in insts[iid].KEYMAP for n in insts[iid].KEYS)
    rep.check(f"{iid} describe() lists the key map ({len(d.get('keymap', {}))} keys), KEYS names resolve", ok, ok)

# ---------------------------------------------------------------------- 3. timing: the attack on the event time
rep.info("time before section 3 (s)", round(time.time() - T0, 1))
T_EV = 0.4371                                           # not on any grid
VELS = (12, 36, 60, 84, 104, 120, 127)
for iid, inst in insts.items():
    worst_id, n_all, n_seen = 0.0, 0, 0
    for key in sorted(inst.KEYMAP):
        errs, seen = [], set()
        takes = set(inst.sounds[key].all_takes())
        for v in VELS:
            for sd in range(3):
                y = inst.render([NoteEvent(key, T_EV, 0.2, v, "hit")], seed=300 + sd)
                t = inst.last_takes[0]
                seen.add(t)
                errs.append(attack_ms(y, T_EV, t.kind))
        tries = 0
        while takes - seen and tries < 80:              # every recording is heard: go on at the velocity of a missing take
            miss = next(iter(sorted(takes - seen, key=lambda t: t.rel)))
            v = next(L.vel for L in inst.sounds[key].layers if miss in L.takes)
            y = inst.render([NoteEvent(key, T_EV, 0.2, v, "hit")], seed=400 + tries)
            t = inst.last_takes[0]
            seen.add(t)
            errs.append(attack_ms(y, T_EV, t.kind))
            tries += 1
        n_all += len(takes)
        n_seen += len(seen & takes)
        w = float(np.max(np.abs(errs)))
        worst_id = max(worst_id, w)
        kinds = "/".join(sorted({t.kind for t in takes}))
        rep.check(f"{iid}[{key}] hit attack on the event (worst |ms| of {len(errs)} strokes)", round(w, 2), w <= ATTACK_TOL_MS,
                  f"<= {ATTACK_TOL_MS} ms", f"{kinds}; mean {np.mean(errs):+.2f} ms; {len(seen & takes)}/{len(takes)} takes heard")
        if "roll" in inst.KEYMAP[key]["arts"]:
            r = inst.rolls[key]              # a roll of shaken strokes starts on a half-rise, every other roll on a strike
            shaken = not isinstance(r, RecordedRoll) and all(t.kind == "gesture" for t in r.shots.all_takes())
            how = dict(kind="gesture", search=0.07, before=0.2, after=0.3) if shaken else dict(kind="strike", before=0.05, after=0.24)
            re_ = [attack_ms(inst.render([NoteEvent(key, T_EV, 1.0, v, "roll")], seed=310 + i), T_EV, **how)
                   for i, v in enumerate((40, 96, 127))]
            w = float(np.max(np.abs(re_)))
            rep.check(f"{iid}[{key}] roll: first stroke on the event (worst |ms|)", round(w, 2), w <= ATTACK_TOL_MS, f"<= {ATTACK_TOL_MS} ms")
        if "choke" in inst.KEYMAP[key]["arts"]:
            y = inst.render([NoteEvent(key, T_EV, 0.3, 100, "choke")], seed=320)
            w = abs(attack_ms(y, T_EV, inst.last_takes[0].kind))
            rep.check(f"{iid}[{key}] choke attack on the event (|ms|)", round(w, 2), w <= ATTACK_TOL_MS, f"<= {ATTACK_TOL_MS} ms")
    rep.info(f"{iid} worst hit attack error (ms) / takes heard", f"{worst_id:.2f} / {n_seen} of {n_all}")
# a lead-in that would start before 0 s is faded in at 0, and the attack stays on the event
aux = insts["aux_percussion"]
for key in (55, 82, 69):
    y = aux.render([NoteEvent(key, 0.01, 0.2, 80, "hit")], seed=330)
    e = attack_ms(y, 0.01, aux.last_takes[0].kind, before=0.01)
    ok = abs(e) <= ATTACK_TOL_MS and abs(float(y[0].max())) < 1e-3
    rep.check(f"aux_percussion[{key}] at t = 10 ms: lead-in cut cleanly, attack on the event (ms)", round(e, 2), ok,
              f"|ms| <= {ATTACK_TOL_MS}, first sample ~0")

# ---------------------------------------------------------------------- 4. levels at velocity 96, headroom
rep.info("time before section 4 (s)", round(time.time() - T0, 1))
for iid, inst in insts.items():
    at_ref = 0
    for key in sorted(inst.KEYMAP):
        s = inst.sounds[key]
        target = REF_LUFS + level[iid][key]
        ys = [inst.render([NoteEvent(key, 0.0, 0.2, 96, "hit")], seed=sd) for sd in range(6)]
        L = [lufs_momentary_max(y) for y in ys]
        m = float(np.mean(L))
        cr = max(prepare(t).peak_db - prepare(t).lufs for t in s.layers[-1].takes)
        note = "reference level" if level[iid][key] > -0.05 else f"peak-matched: top-layer crest {cr:.1f} dB"
        at_ref += level[iid][key] > -1.5
        rep.check(f"{iid}[{key}] hit level v96 (M max, LUFS; target {target:.1f})", round(m, 2), abs(m - target) <= 1.0,
                  "target +-1", f"{note}; v96 peak {max(peak_db(y) for y in ys):.1f} dBFS; spread of 6 {max(L) - min(L):.2f} dB")
        pk = [inst.render([NoteEvent(key, 0.0, 0.2, 127, "hit")], seed=40 + sd)[: SR] for sd in range(6)]   # (the peak is in the first second)
        p, tp = max(peak_db(y) for y in pk), max(true_peak_db(y) for y in pk)
        rep.check(f"{iid}[{key}] hit v127 peak / true peak (6 strokes)", f"{p:.2f} / {tp:.2f}", p <= -3.0 and tp <= -3.0, "<= -3 dBFS, <= -3 dBTP")
        # how far the loudest stroke is limited: must stay within the rule
        need = [prepare(t).peak_at_ref + level[iid][key] + float(vel_db(127.0)) - PEAK_STROKE_DB for t in s.layers[-1].takes]
        over = max(n - prepare(t).limit_db for n, t in zip(need, s.layers[-1].takes))
        rep.check(f"{iid}[{key}] transient limiting of the hardest v127 stroke (dB)", round(max(0.0, max(need)), 2),
                  max(need) <= MAX_LIMIT_DB + 0.05 and over <= 0.05, f"<= {MAX_LIMIT_DB} and <= what the take allows",
                  "allowed per take (costs < 1 dB of loudness): " + ", ".join(f"{prepare(t).limit_db:.1f}" for t in s.layers[-1].takes))
    rep.info(f"{iid} keys at the reference level (within 1.5 dB) / peak-matched lower", f"{at_ref} / {len(inst.KEYMAP) - at_ref}")
chords = {"aux_percussion": [81, 54, 56, 76, 42, 75], "hand_drums": [60, 63, 68, 75], "toms": [50, 47, 45, 41]}
for iid, keys in chords.items():
    evs = [NoteEvent(k, 0.1 + 0.004 * i, 0.3, 127, "hit") for i, k in enumerate(keys)]
    y = insts[iid].render(evs, seed=13)
    pk, tp = peak_db(y), true_peak_db(y)
    rep.check(f"{iid} simultaneous ff strokes {keys}: peak / true peak", f"{pk:.2f} / {tp:.2f}", pk < -1.0 and tp < -0.5,
              "< -1 dBFS, < -0.5 dBTP", f"bus limiter {insts[iid].last_gain_reduction_db:.1f} dB")

# ---------------------------------------------------------------------- 5. velocity curve, brightness
rep.info("time before section 5 (s)", round(time.time() - T0, 1))
brighter, darker = 0, []
VC = [8, 16, 24, 32, 40, 48, 56, 64, 72, 80, 88, 96, 104, 112, 120, 127]
for iid, inst in insts.items():
    for key in sorted(inst.KEYMAP):
        L, C, H = [], [], []
        for v in VC:
            y = inst.render([NoteEvent(key, 0.0, 0.2, v, "hit")], seed=5)
            L.append(lufs_momentary_max(y))
            C.append(spectral_centroid(y[: int(0.4 * SR)]))
            H.append(attack_brightness(y))
        drop = max(L[i] - L[i + 1] for i in range(len(L) - 1))
        rep.check(f"{iid}[{key}] loudness rises with velocity (largest step down, dB)", round(max(drop, 0.0), 2), drop <= 0.3,
                  "<= 0.3 dB", f"v8 {L[0]:.1f} .. v127 {L[-1]:.1f} LUFS; v30->v120 {np.interp(120, VC, L) - np.interp(30, VC, L):.1f} dB")
        cr = C[VC.index(127)] / C[VC.index(32)]
        dh = H[VC.index(127)] - H[VC.index(32)]
        info = (f"centroid {C[VC.index(32)]:.0f} -> {C[VC.index(96)]:.0f} -> {C[VC.index(127)]:.0f} Hz; share above 2 kHz in the "
                f"first 40 ms {H[VC.index(32)]:.1f} -> {H[VC.index(127)]:.1f} dB")
        ok = cr >= 1.0 or dh >= 0.5
        brighter += ok
        if not ok:
            darker.append(f"{iid}[{key}]")
        rep.info(f"{iid}[{key}] brightness v32 -> v127: centroid ratio / attack HF share (dB)", f"{cr:.2f} / {dh:+.1f}",
                 ("brighter when harder; " if ok else "NOT brighter: the library's loud takes are darker; ") + info)
n_keys = sum(len(i.KEYMAP) for i in insts.values())
rep.check(f"keys that are brighter when harder (of {n_keys}; one stroke each at v32 and v127)", brighter, brighter >= 0.75 * n_keys,
          ">= 75 %", "not brighter: " + ", ".join(darker))

# ---------------------------------------------------------------------- 6. alternating takes: level, no machine gun
rep.info("time before section 6 (s)", round(time.time() - T0, 1))
SPACE = {"aux_percussion": 0.9, "hand_drums": 0.7, "toms": 0.8}
for iid, inst in insts.items():
    for key in sorted(inst.KEYMAP):
        s = inst.sounds[key]
        nd = s.n_distinct()                             # really different takes per layer (near-identical files count once)
        two = min(nd) >= 2
        spread_w, adj_w = 0.0, 0.0
        sp = 2.8 if (iid, key) == ("aux_percussion", 58) else SPACE[iid]      # the vibraslap rattles for 2.5 s
        for v in (50, 96, 120):
            times = [0.2 + i * sp for i in range(10)]
            y = inst.render([NoteEvent(key, t, 0.1, v, "hit") for t in times], seed=4)
            vals = per_hit_lufs(y, times)
            spread_w = max(spread_w, max(vals) - min(vals))
            m = mono(y)
            segs = [signal.sosfilt(HP1K, m[int(t * SR) - 480: int(t * SR) + int(0.04 * SR)])[480:] for t in times]
            adj_w = max(adj_w, float(np.mean([attack_xcorr(segs[i], segs[i + 1]) for i in range(9)])))
            if v == 96:
                raw = [m[int(t * SR): int(t * SR) + int(0.15 * SR)] for t in times]
                same = any(np.allclose(raw[i], raw[i + 1], atol=1e-6) for i in range(9))
                rep.check(f"{iid}[{key}] successive hits are not identical", not same, not same, "", f"{s.n_takes()} takes")
        rep.check(f"{iid}[{key}] level spread of 10 repeated hits (worst of v50/96/120, dB)", round(spread_w, 2), spread_w <= 3.0, "<= 3 dB")
        if two:
            rep.check(f"{iid}[{key}] machine gun: correlation of successive attacks (worst of v50/96/120)", round(adj_w, 2),
                      adj_w <= 0.80, "<= 0.80", f"distinct takes per layer {nd}")
        else:
            rep.info(f"{iid}[{key}] machine gun: correlation of successive attacks", round(adj_w, 2),
                     f"the library has ONE distinct take in a layer (distinct per layer {nd}, files {[len(L.takes) for L in s.layers]}): "
                     "there the variety is neighbour layers, detune and colour")

# ---------------------------------------------------------------------- 7. tails and clicks, every key and articulation
rep.info("time before section 7 (s)", round(time.time() - T0, 1))
def source_clicks(take) -> int:
    x = np.asarray(load_sample(take.path), dtype=np.float64)
    p = dict(prepare(take).info)
    return len([c for c in find_clicks(x, threshold_db=12.0, floor_db=-90.0) if c[0] > p["file_attack_ms"] / 1000.0 + 0.06])


for iid, inst in insts.items():
    for key in sorted(inst.KEYMAP):
        for art in inst.KEYMAP[key]["arts"]:
            dur = 2.0 if art == "roll" else 0.3
            y = inst.render([NoteEvent(key, T_EV, dur, 127, art)], seed=3)
            end_db = 20 * np.log10(np.abs(y[-int(0.05 * SR):]).max() + 1e-12)
            rep.check(f"{iid}[{key}] {art} v127 tail ends silent (dBFS)", round(end_db, 1), end_db < -70, "< -70")
            t_from = T_EV + (dur + 0.08 if art in ("roll", "choke") else 0.06)
            cl = [c for c in find_clicks(y, threshold_db=15.0, floor_db=-70.0) if c[0] > t_from]
            if key in RATTLE[iid] or art == "roll":
                n_src = 99 if art == "roll" else source_clicks(inst.last_takes[0])
                if art == "roll":
                    rep.check(f"{iid}[{key}] roll v127: clicks after the note-off", len(cl), len(cl) <= 2, "<= 2 (a ringing rattle)", str(cl[:3]))
                else:
                    rep.check(f"{iid}[{key}] {art} v127: clicks in the decay vs the source take's own", f"{len(cl)} vs {n_src}",
                              len(cl) <= n_src, "<= source (12 dB scan)", "a rattling sound: its decay is made of impacts")
            else:
                rep.check(f"{iid}[{key}] {art} v127 clicks in the decay", len(cl), len(cl) == 0, "0", str(cl[:3]))
        # the buffer starts without a click: nothing before the lead-in, and the lead-in fades in
        y = inst.render([NoteEvent(key, T_EV, 0.2, 110, "hit")], seed=3)
        t = inst.last_takes[0]
        lead = prepare(t).attack
        i0 = int(round(T_EV * SR)) - lead
        before = float(np.abs(y[: max(1, i0 - 96)]).max()) if i0 > 96 else 0.0      # (2 ms of slack: the played take is detuned)
        first = float(np.abs(y[i0: i0 + 12]).max()) / (float(np.abs(y).max()) + 1e-12)
        rep.check(f"{iid}[{key}] hit starts from silence (first 0.25 ms re peak, dB)", round(20 * np.log10(first + 1e-9), 1),
                  before < 1e-6 and first < 10 ** (-30 / 20), "< -30 dB, nothing earlier", f"lead-in {lead / SR * 1000:.1f} ms")

# ---------------------------------------------------------------------- 8. rolls and shakes
rep.info("time before section 8 (s)", round(time.time() - T0, 1))
STD_LIMIT, PULSE_LIMIT = 1.5, 18.0
for iid, inst in insts.items():
    for key in sorted(inst.rolls):
        r = inst.rolls[key]
        recorded = isinstance(r, RecordedRoll)
        if recorded:                                    # reference: the recorded take itself
            Lr = min(r.layers, key=lambda L: abs(L.vel - 96))
            _, a, b, stop, _, minima = r.geom(Lr)
            f = 2.0 ** (-Lr.take.semis / 12.0)
            x = np.asarray(load_sample(Lr.take.path), dtype=np.float64)
            s_, pk_, f_ = slow_modulation(x, a / SR / f + 0.3, b / SR / f)
            rep.info(f"{iid}[{key}] roll reference: the raw take's evenness (dB) / pulse", f"{s_:.2f} / {pk_:.1f} dB at {f_:.2f} Hz",
                     f"{Path(Lr.take.rel).name}: body {a / SR:.1f}-{b / SR:.1f} s, {len(minima)} splice points")
            target = REF_LUFS + ROLL_REL_DB + r.level_db()
        else:
            target = REF_LUFS + ROLL_REL_DB + r.shots.level_db()
        for D in (4.0, 12.0):
            ms = [slow_modulation(inst.render([NoteEvent(key, 0.0, D, 96, "roll")], seed=sd), 0.6, D - 0.3) for sd in (6, 16)]
            sdev, pk = float(np.mean([m_[0] for m_ in ms])), float(np.max([m_[1] for m_ in ms]))
            rep.check(f"{iid}[{key}] roll {D:.0f} s evenness: slow std (dB)", round(sdev, 2), sdev <= STD_LIMIT, f"<= {STD_LIMIT}",
                      "0.3-4 Hz envelope fluctuation, mean of 2 seeds")
            rep.check(f"{iid}[{key}] roll {D:.0f} s no loop pulse (dB)", round(pk, 1), pk <= PULSE_LIMIT, f"<= {PULSE_LIMIT}")
        y = inst.render([NoteEvent(key, 0.0, 4.0, 96, "roll")], seed=3)
        t, lk = loudness_curve(y, 0.4, 0.05)
        body = float(np.median(lk[(t > 0.8) & (t < 3.8)]))
        rep.check(f"{iid}[{key}] roll level v96, steady part (LUFS; target {target:.1f})", round(body, 2), abs(body - target) <= 1.5, "target +-1.5")
        y127 = inst.render([NoteEvent(key, 0.0, 3.0, 127, "roll")], seed=4)
        tp127 = true_peak_db(y127[: int(3.5 * SR)])
        rep.check(f"{iid}[{key}] roll v127 peak / true peak", f"{peak_db(y127):.2f} / {tp127:.2f}",
                  peak_db(y127) <= -3.0 and tp127 <= -3.0, "<= -3 dBFS, <= -3 dBTP")
        # any length: 20 s holds its level to the end, 0.25 s works, and the roll stops at the note-off
        y = inst.render([NoteEvent(key, 0.0, 20.0, 96, "roll")], seed=5)
        t, lk = loudness_curve(y, 0.4, 0.05)
        seg = lk[(t > 1.0) & (t < 19.7)]
        dev = float(np.max(np.abs(seg - np.median(seg))))
        after = float(lk[(t > 20.25) & (t < 20.5)].max() - np.median(seg))
        rep.check(f"{iid}[{key}] roll 20 s holds its level (largest deviation of momentary loudness, dB)", round(dev, 2), dev <= 3.0, "<= 3 dB",
                  f"0.25-0.5 s after the note-off: {after:+.1f} dB")
        ys = inst.render([NoteEvent(key, 0.2, 0.25, 96, "roll")], seed=6)
        e_db = 20 * np.log10(np.abs(ys[-int(0.05 * SR):]).max() + 1e-12)
        on_db = 20 * np.log10(np.abs(ys[int(0.2 * SR): int(0.45 * SR)]).max() + 1e-12)
        rep.check(f"{iid}[{key}] roll 0.25 s sounds and ends silent (peak in the note / end, dBFS)", f"{on_db:.1f} / {e_db:.0f}",
                  on_db > -40 and e_db < -70, "> -40 / < -70")
        # crescendo pp -> ff
        D = 4.0
        y = inst.render([NoteEvent(key, 0.0, D, 120, "roll", expr=[[0.0, 0.15], [D, 1.0]])], seed=7)
        t, lk = loudness_curve(y, 0.4, 0.05)
        seg = lk[(t > 0.4) & (t < D - 0.1)]
        rise = float(seg[-5:].mean() - seg[:5].mean())
        dip = float(np.max(np.maximum.accumulate(seg) - seg))
        rep.check(f"{iid}[{key}] crescendo roll rise (dB)", round(rise, 1), rise >= 12.0, ">= 12 dB")
        rep.check(f"{iid}[{key}] crescendo roll no dip (dB)", round(dip, 2), dip <= 3.0, "<= 3 dB below running max")
        for v in (40, 127):
            y = inst.render([NoteEvent(key, 0.2, 1.7, v, "roll")], seed=9)
            sc = click_score(y, 1.9)
            rep.check(f"{iid}[{key}] roll note-off click v{v}", round(sc, 2), sc < 12.0, "< 12 dB")

# ---------------------------------------------------------------------- 9. choke
rep.info("time before section 9 (s)", round(time.time() - T0, 1))
for key in (81, 46):
    y = aux.render([NoteEvent(key, 0.2, 0.5, 110, "choke")], seed=10)
    w = int(0.01 * SR)
    env = 20 * np.log10(np.sqrt((mono(y)[: len(y) // w * w].reshape(-1, w) ** 2).mean(axis=1)) + 1e-12)
    at_off, after = env[int(0.69 / 0.01)], env[int(0.86 / 0.01)]
    rep.check(f"aux_percussion[{key}] choke: damped 160 ms after the note-off (dB)", round(float(at_off - after), 1), at_off - after >= 40, ">= 40 dB")

# ---------------------------------------------------------------------- 10. grooves and auditions: determinism, headroom
rep.info("time before section 10 (s)", round(time.time() - T0, 1))
here_hashes = {}
for iid, inst in insts.items():
    ev = GROOVES[iid]()
    probs = inst.problems(ev)
    rep.check(f"{iid} groove is playable ({len(ev)} events)", len(probs), not probs, "0 problems", str(probs[:2]))
    a = inst.render(ev, seed=11)
    gr = inst.last_gain_reduction_db
    c = inst.render(ev, seed=12)
    here_hashes[iid] = hashlib.sha256(np.ascontiguousarray(a).tobytes()).hexdigest()
    diff = not np.array_equal(a, c)
    rep.check(f"{iid} groove differs with another seed", diff, diff)
    pk, tp = peak_db(a), true_peak_db(a)
    rep.check(f"{iid} groove peak / true peak", f"{pk:.2f} / {tp:.2f}", pk < -1.0 and tp < -0.5, "< -1 dBFS, < -0.5 dBTP", f"bus limiter {gr:.1f} dB")
    dc = float(np.max(np.abs(dc_offset(a))))
    rep.check(f"{iid} groove DC", dc, dc < 1e-3, "< 1e-3")
    rep.info(f"{iid} groove loudness (M max, LUFS)", round(lufs_momentary_max(a), 1))
    dev, marks, _ = demo(inst)                           # every key and articulation, twice in this process
    k0 = len(dev) // 2
    y1, y2 = inst.render(dev[:k0], seed=0), inst.render(dev[:k0], seed=0)
    same = bool(np.array_equal(y1, y2))
    rep.check(f"{iid} same notes, same seed, same samples (first half of the audition, {k0} events)", same, same)
t1 = time.time()
r = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--hashes"], capture_output=True, text=True)
try:
    other = json.loads(r.stdout.strip().splitlines()[-1])
except (ValueError, IndexError):
    other = {"error": (r.stderr or r.stdout)[-300:]}
ok = other == here_hashes
rep.check("grooves identical in a fresh process: same notes, same seed, same samples (sha256)", ok, ok, "",
          f"{time.time() - t1:.1f} s" if ok else str(other)[:200])

# ---------------------------------------------------------------------- 11. bookkeeping
rep.info("time before section 11 (s)", round(time.time() - T0, 1))
(HERE / "calibration.json").write_text(json.dumps({
    "note": "written by test_small_percussion.py: per key the level rule's result (hit_level_db: 0 = reference level, "
            "negative = peak-matched), per take where its attack was found in the file, its lead-in, loudness and peak "
            "after preparation (before normalisation)", "instruments": calib}, indent=1), encoding="utf-8", newline="\n")
dt = time.time() - T0
cpu = cpu_seconds() - CPU0
rep.check("test run: CPU seconds (this process and the fresh one)", round(cpu, 1), cpu < 180.0, "< 180 s",
          f"wall {dt:.0f} s on a machine shared with other sessions")
rep.finish(HERE / "test_results.json")
