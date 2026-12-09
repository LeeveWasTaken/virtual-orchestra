"""Tests for the ukulele_banjo folder: core.testkit.standard_battery on both ids + their own checks.

    python music/instruments/ukulele_banjo/test_ukulele_banjo.py            # ukulele, banjo
    python music/instruments/ukulele_banjo/test_ukulele_banjo.py banjo      # one

Own checks: the pitch of EVERY note with EVERY take that can play it (both contract windows; the damped stroke
too), the pitch of the first tenth of a second, the reference level at every semitone, velocity steps (no step
down, the range, the colour), the level law and the force filter against the calibration, clicks in a phrase,
natural decay, notes stopped by their end / by the next pluck on their string / by a chuck, the fingering, strum
order and timing, repeated notes, the banjo's rolls, chuck and tap, what is refused, the limiters, speed.
Writes test_results.json (when both ran) and exits 1 on any failure.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np
from scipy import signal

from core import SR
from core.analysis import (_kweight, find_clicks, lufs_momentary_max, measure_f0, peak_db, release_report,
                           true_peak_db)
from core.events import NoteEvent
from core.instrument import PlayabilityError
from core.testkit import Report, standard_battery
from core.theory import midi_to_hz, midi_to_name

import instrument as ub
import ukulele_banjo_takes as T
from ukulele_banjo_common import load_calibration, tilt_db

N = NoteEvent
IDS = ["ukulele", "banjo"]
D_REF = 96.0 / 127.0


# ------------------------------------------------------------------------------------------ measures
def share_above_db(y, f_cut, t0=0.0, t1=0.25):
    """Energy above f_cut re the whole, dB."""
    m = np.asarray(y[int(t0 * SR): int(t1 * SR)], dtype=np.float64).mean(axis=1)
    f, P = signal.welch(m, SR, nperseg=min(4096, len(m)))
    return float(10 * np.log10(P[f >= f_cut].sum() / (P.sum() + 1e-30) + 1e-30))


def tone_db(y, f, t0, t1):
    """Level of the partial at f (+-6 Hz) between t0 and t1: Blackman-Harris window (side lobes -92 dB), so a
    louder note a tone away does not leak in."""
    m = np.asarray(y, dtype=np.float64).mean(axis=1)[int(t0 * SR): int(t1 * SR)]
    w = signal.windows.blackmanharris(len(m))
    nfft = 1 << 18
    S = np.abs(np.fft.rfft(m * w, nfft)) / w.sum()
    df = SR / nfft
    return float(20 * np.log10(S[int((f - 6.0) / df): int((f + 6.0) / df) + 1].max() + 1e-12))


def decay_rise_db(y, floor_db=40.0):
    """Largest rise of the 50 ms envelope after its peak, while the note is within floor_db of that peak."""
    e = T.envelope_db(np.asarray(y, dtype=np.float64).mean(axis=1), 0.05, 0.01)
    ip = int(np.argmax(e))
    seg = e[ip:]
    below = np.nonzero(seg < seg[0] - floor_db)[0]
    seg = seg[: below[0]] if len(below) else seg
    return float(np.max(seg - np.minimum.accumulate(seg))) if len(seg) > 1 else 0.0


def attack_lufs(y, t, win=0.06):
    seg = _kweight(np.asarray(y[int(t * SR): int((t + win) * SR)], dtype=np.float64))
    return float(-0.691 + 10 * np.log10(np.sum(seg ** 2) / (win * SR) + 1e-20))


def flux_onsets(y, t0, t1, min_gap):
    """Onsets by spectral flux (STFT 512 / hop 48 = 1 ms, bins above 1.5 kHz), refined to the steepest rise."""
    m = np.asarray(y, dtype=np.float64).mean(axis=1)[int(t0 * SR): int(t1 * SR)]
    hop = 48
    f, _, Z = signal.stft(m, SR, nperseg=512, noverlap=512 - hop, boundary=None, padded=False)
    L = 20 * np.log10(np.abs(Z[f >= 1500.0]) + 1e-7)
    d = np.maximum(0.0, np.diff(L, axis=1)).mean(axis=0)
    pk, _ = signal.find_peaks(d, height=0.35 * np.percentile(d, 99), distance=max(1, int(min_gap * SR / hop)))
    return t0 + (pk + 1) * hop / SR + 256 / SR


def corr(a, b):
    a, b = np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64)
    n = min(len(a), len(b))
    return float(np.dot(a[:n], b[:n]) / np.sqrt(np.dot(a[:n], a[:n]) * np.dot(b[:n], b[:n]) + 1e-30))


def rejected(inst, notes) -> bool:
    try:
        inst.render(notes)
        return False
    except PlayabilityError:
        return True


# ------------------------------------------------------------------------------------------ shared checks
def check_pitch_everywhere(rep, inst):
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    worst = {"sustain, held-note window": (0.0, ""), "sustain, plucked window": (0.0, ""), "staccato": (0.0, "")}
    n = 0
    for p in range(lo, hi + 1):
        for z in inst.pool(p):
            n += 1
            y = inst.render([N(p, 0.0, 2.0, 96, "sustain", params={"_take": z.key})], seed=1)
            ys = inst.render([N(p, 0.0, 2.0, 96, "staccato", params={"_take": z.key})], seed=1)
            for name, c in (("sustain, held-note window", measure_f0(y, midi_to_hz(p), t0=0.12, t1=2.0)["cents"]),
                            ("sustain, plucked window", measure_f0(y, midi_to_hz(p), t0=0.03, t1=0.6)["cents"]),
                            ("staccato", measure_f0(ys, midi_to_hz(p), t0=0.03, t1=0.6)["cents"])):
                if abs(c) > abs(worst[name][0]):
                    worst[name] = (c, f"{midi_to_name(p)} take {z.key.split('/')[1]}")
    for name, (c, where) in worst.items():
        rep.check(f"pitch, every note x every take ({n}): {name} (worst)", round(c, 2), abs(c) <= 5.0, "|c|<=5", where)
    # soft and loud strokes are the same take filtered: the pitch must not move
    w = 0.0
    for p in range(lo, hi + 1, 3):
        for v in (30, 127):
            y = inst.render([N(p, 0.0, 2.0, v, "sustain")], seed=2)
            w = max(w, abs(measure_f0(y, midi_to_hz(p), t0=0.03, t1=0.6)["cents"]))
    rep.check("pitch at velocity 30 and 127, every 3rd semitone (worst)", round(w, 2), w <= 5.0, "|c|<=5")
    # the first tenth of a second against the ringing part, per take
    cal = load_calibration().get("takes", {})
    rec = [abs(cal[z.key]["attack_cents_recorded"]) for z in inst.zones]
    now = []
    for z in inst.zones:
        x = T.prepared(z.key, round(z.hz, 3), round(z.stiff, 6))
        c = T.flatten_curve(x.mean(axis=1), z.hz, z.stiff)
        now.append(abs(float(np.mean(c[T.LEAD + int(0.012 * SR): T.LEAD + int(0.09 * SR)]))))
    rep.check("pitch of the first 12-90 ms against the ringing part, per take (worst mean)", round(max(now), 2), max(now) <= 5.0,
              "|c|<=5", f"as recorded: worst {max(rec):.1f}, median {np.median(rec):.1f} cents; now median {np.median(now):.2f}")


def check_levels(rep, inst, target):
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    per_pitch, every = {}, []
    for p in range(lo, hi + 1):
        v = [lufs_momentary_max(inst.render([N(p, 0.0, 2.0, 96, "sustain", params={"_take": z.key})], seed=2)) for z in inst.pool(p)]
        per_pitch[p] = float(np.mean(v))
        every += v
    a = np.array(list(per_pitch.values()))
    rep.check("reference level vel 96, every semitone (median)", round(float(np.median(a)), 2), abs(np.median(a) - target) <= 1.0,
              f"{target}+-1 LUFS (contract: -20+-2)")
    rep.check("loudness vel 96, every semitone: spread", round(float(a.max() - a.min()), 2), a.max() - a.min() <= 6.0, "<= 6 dB",
              f"min {midi_to_name(min(per_pitch, key=per_pitch.get))} max {midi_to_name(max(per_pitch, key=per_pitch.get))}")
    rep.check("loudness vel 96, every note x every take: spread", round(max(every) - min(every), 2), max(every) - min(every) <= 4.0, "<= 4 dB")
    # the seat narrows the image (width 0.3..0.6): what does folding to mono cost, note by note?
    fold = []
    for p in range(lo, hi + 1):
        for z in inst.pool(p):
            y = inst.render([N(p, 0.0, 2.0, 96, "sustain", params={"_take": z.key})], seed=2)
            mono = np.repeat(y.mean(axis=1, keepdims=True), 2, axis=1)
            fold.append(lufs_momentary_max(mono) - lufs_momentary_max(y))
    rep.check("folded to mono: loudness change, every note x every take (worst)", round(min(fold), 2), min(fold) >= -1.5, ">= -1.5 LU",
              f"{min(fold):+.2f} .. {max(fold):+.2f} LU (the channels never cancel)")
    st = []
    for p in range(lo, hi + 1):
        st.append(lufs_momentary_max(inst.render([N(p, 0.0, 2.0, 96, "staccato")], seed=2)) - per_pitch[p])
    rep.check("damped stroke against a ringing note, vel 96, every semitone (median)", round(float(np.median(st)), 2),
              -7.5 <= np.median(st) <= -2.5, "-5+-2.5 dB", f"range {min(st):+.1f} .. {max(st):+.1f} dB")


def check_velocity(rep, inst):
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    vels = [10, 20, 30, 40, 50, 64, 72, 80, 88, 96, 104, 112, 120, 127]
    probes = [lo + 2, (lo + hi) // 2, hi - 2]
    table = {}
    for p in probes:
        ls, us, pk = [], [], []
        for v in vels:
            y = inst.render([N(p, 0.0, 2.0, v, "sustain")], seed=3)
            ls.append(lufs_momentary_max(y))
            us.append(share_above_db(y, max(3.5 * midi_to_hz(p), 1200.0)))
            pk.append(peak_db(y))
        table[p] = (ls, us, pk)
        steps = np.diff(ls)
        nm = midi_to_name(p)
        rep.check(f"velocity steps {nm}: smallest step up", round(float(steps.min()), 2), steps.min() > 0.0, "> 0 dB (no step down)",
                  "vel " + "/".join(str(v) for v in vels))
        rep.info(f"velocity -> loudness {nm} (LUFS M max)", " ".join(f"{x:.1f}" for x in ls))
        rep.info(f"velocity -> energy above {max(3.5 * midi_to_hz(p), 1200.0):.0f} Hz re the whole, {nm} (dB)", " ".join(f"{x:.1f}" for x in us))
        rep.info(f"velocity -> sample peak {nm} (dBFS)", " ".join(f"{x:.1f}" for x in pk))
        i30, i120 = vels.index(30), vels.index(120)
        rep.check(f"dynamics {nm}: vel 30 -> 120", round(ls[i120] - ls[i30], 2), ls[i120] - ls[i30] >= 12.0, ">= 12 dB")
        rep.check(f"a softer stroke is duller {nm}: energy above {max(3.5 * midi_to_hz(p), 1200.0):.0f} Hz, vel 30 -> 120", round(us[i120] - us[i30], 2),
                  us[i120] - us[i30] >= 2.0, ">= +2 dB", f"{us[i30]:.1f} -> {us[i120]:.1f} dB re the whole")
        dus = np.diff(us)
        rep.check(f"colour rises with velocity {nm}: largest step back", round(float(-dus.min()), 2), dus.min() >= -0.5, "<= 0.5 dB")
    # the level law is exact (the filter's own loudness change is taken out), without the per-pluck variation
    plain = ub.INSTRUMENTS[inst.id](humanize=False)
    p = probes[1]
    ref = lufs_momentary_max(plain.render([N(p, 0.0, 2.0, 96, "sustain")]))
    err = max(abs(lufs_momentary_max(plain.render([N(p, 0.0, 2.0, v, "sustain")])) - ref - plain.dyn_db(v / 127.0)) for v in (20, 40, 64, 80, 112))
    rep.check(f"level law {midi_to_name(p)}: loudness - law, vel 20..112 (worst)", round(err, 2), err <= 0.5, "<= 0.5 dB",
              f"20 x {plain.P_LO} log10(d / d_ref) below vel 96, 20 x {plain.P_HI} log10 above")
    # the force filter: the tilt of a velocity-40 stroke against the velocity-96 stroke of the same take
    z = plain.pool(p)[0]
    f0 = midi_to_hz(p)
    spec = {}
    for v in (40, 96):
        y = plain.render([N(p, 0.0, 2.0, v, "sustain", params={"_take": z.key})]).mean(axis=1)[: int(0.3 * SR)]
        S = np.abs(np.fft.rfft(y * np.hanning(len(y)), 1 << 16))
        spec[v] = [20 * np.log10(S[int(k * f0 * 0.97 / (SR / 65536)): int(k * f0 * 1.03 / (SR / 65536)) + 1].max() + 1e-12) for k in range(1, 13) if k * f0 < 9000]
    d = np.array(spec[40]) - np.array(spec[96])
    k = np.arange(1, len(d) + 1)
    slope = plain.tilt_slope(40 / 127.0)
    want = tilt_db(k * f0, f0, slope, plain.force["pivot"], plain.force["octaves"])
    res = (d - d[0]) - (want - want[0])
    rep.check(f"force filter {midi_to_name(p)}: partials 1-{len(d)} of vel 40 against vel 96, deviation from the fitted tilt (rms)",
              round(float(np.sqrt(np.mean(res ** 2))), 2), np.sqrt(np.mean(res ** 2)) <= 1.0, "<= 1 dB",
              f"tilt {slope:.2f} dB/octave from {plain.force['pivot']} x f0; partial {len(d)} is {d[-1] - d[0]:+.1f} dB re the fundamental")


def check_clicks(rep, inst):
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    mid = (lo + hi) // 2
    seq = [N(mid, 0.2 + 0.11 * k, 0.1, 90, "sustain") for k in range(8)]                     # fast repeats (chokes)
    seq += [N(p, 1.3 + 0.25 * k, 0.24, 84, "sustain") for k, p in enumerate([mid, mid + 2, mid + 4, mid + 5, mid + 7, mid + 5, mid + 4, mid])]
    seq += [N(p, 3.5 + 0.2 * k, 0.12, 100, "staccato") for k, p in enumerate([mid - 5, mid, mid + 4, mid])]
    chord = _chord(inst)
    seq += [N(p, 4.6, 0.5, 96, "sustain", params={"strum": "down"}) for p in chord]
    seq += [N(p, 5.1, 0.5, 80, "sustain", params={"strum": "up"}) for p in chord]
    seq += [N(p, 5.6, 1.2, 110, "sustain", params={"let_ring": True}) for p in chord]
    if "chuck" in inst.ranges:
        seq += [N(mid, 6.2, 0.2, 100, "chuck"), N(mid, 6.5, 0.2, 90, "tap")]
    y = inst.render(seq, seed=8)
    onsets = [pl["t"] for pl in inst.last_plan if pl is not None]
    bad = [(round(t, 3), round(ex, 1)) for (t, ex) in find_clicks(y) if min(abs(t - o) for o in onsets) > 0.015]
    rep.check("clicks away from plucks (repeats, line, damped, strums, let ring, noises)", len(bad), len(bad) == 0, "0", str(bad[:3]))
    rep.check("that phrase: peak / true peak", f"{peak_db(y):.2f}/{true_peak_db(y):.2f}", peak_db(y) < -1.0 and true_peak_db(y) < -0.5,
              "< -1 dBFS / -0.5 dBTP")


def _chord(inst):
    """A full chord on open strings and low frets: one note per string."""
    return {"ukulele": [67, 60, 64, 72], "banjo": [40, 47, 52, 56, 59, 64]}[inst.id]     # C major / E major


def check_decay_and_stops(rep, inst):
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    mid = (lo + hi) // 2
    # natural decay: falls without swelling again, the low register rings longer than the top
    t20 = {}
    for p in (lo, mid, hi):
        y = inst.render([N(p, 0.0, 3.0, 96, "sustain")], seed=5)
        rise_db = decay_rise_db(y)
        e = T.envelope_db(y.mean(axis=1), 0.02, 0.005)
        below = np.nonzero(e < e.max() - 20.0)[0]
        t20[p] = float(below[0]) * 0.005 if len(below) else 9.9
        rep.info(f"natural decay {midi_to_name(p)}: time to -20 dB (s)", round(t20[p], 2), f"largest swell on the way to -40 dB: {rise_db:.1f} dB")
    rep.check("the low register rings longer than the top (time to -20 dB)", " / ".join(f"{t20[p]:.2f}" for p in (lo, mid, hi)),
              t20[lo] > t20[hi], "first > last")
    swell = {z.key.split("/")[1]: decay_rise_db(T.prepared(z.key, round(z.hz, 3), round(z.stiff, 6)), 30.0) for z in inst.zones}
    lim = {"ukulele": 4.0, "banjo": 4.5}[inst.id]
    big = {k: round(v, 1) for k, v in swell.items() if v >= 3.0}
    rep.check(f"every take ({len(swell)}): largest swell of the ringing note down to -30 dB (a beat in the recording)", round(max(swell.values()), 2),
              max(swell.values()) <= lim, f"<= {lim:g} dB", f"takes at 3 dB or more: {big or 'none'}")
    # stopped at the written end against let ring
    p = lo + 2
    f = midi_to_hz(p) * (2 if inst.id == "banjo" else 1)          # the banjo's low fundamentals are 30 dB down
    held = inst.render([N(p, 0.0, 0.25, 96, "sustain"), N(hi, 1.0, 0.1, 20, "staccato")], seed=6)
    ring = inst.render([N(p, 0.0, 0.25, 96, "sustain", params={"let_ring": True}), N(hi, 1.0, 0.1, 20, "staccato")], seed=6)
    a = tone_db(held, f, 0.45, 0.60)
    b = tone_db(ring, f, 0.45, 0.60)
    at = tone_db(ring, f, 0.15, 0.25)
    rep.check(f"stopped note {midi_to_name(p)} (0.25 s): level 0.2-0.35 s after its end, against let ring", round(a - b, 1), a - b <= -30.0,
              "<= -30 dB", f"let ring is {b - at:+.1f} dB there re 0.15-0.25 s")
    rep.check(f"let ring {midi_to_name(p)}: still sounding 0.2-0.35 s after the written end", round(b - at, 1), b - at >= -15.0, ">= -15 dB")
    r = release_report(held, 0.25)
    rep.check("stopped note: the stop is not a cut (click score < 12 is in the battery); time to -60 dB (s)", r["t60_s"],
              r["t60_s"] is not None and r["t60_s"] <= 0.35, "<= 0.35 s")
    # the next pluck on the SAME string stops a note; a pluck on another string does not. The second note alone
    # is taken out of the pair (exactly: no variation, no limiter): what is left is the first note as it sounds
    opens = inst.TUNINGS[inst.DEFAULT_TUNING]
    s_lo = min(opens)
    pa, pb = s_lo + 1, s_lo + 3                                    # both only on the lowest string
    other = next(o for o in sorted(opens) if o > s_lo + 3)        # an open string above
    plain = ub.INSTRUMENTS[inst.id](humanize=False, limiter=False)
    alone = plain.render([N(pa, 0.0, 2.0, 96, "sustain")]).astype(np.float64)

    def first_note_left(second):
        pair = plain.render([N(pa, 0.0, 2.0, 96, "sustain"), N(second, 0.3, 1.7, 96, "sustain")]).astype(np.float64)
        return pair - plain.render([N(second, 0.3, 1.7, 96, "sustain")])

    def lvl(x, t0, t1):
        return float(10 * np.log10(np.mean(x[int(t0 * SR): int(t1 * SR)] ** 2) + 1e-30))

    d_same = lvl(first_note_left(pb), 0.35, 0.60) - lvl(alone, 0.35, 0.60)
    d_diff = lvl(first_note_left(other), 0.35, 0.60) - lvl(alone, 0.35, 0.60)
    rep.check(f"{midi_to_name(pa)} then {midi_to_name(pb)} (same string): the first note 50-300 ms after the second pluck",
              round(d_same, 1), d_same <= -40.0, "<= -40 dB re alone")
    rep.check(f"{midi_to_name(pa)} then {midi_to_name(other)} (another string): the first note rings on",
              round(d_diff, 2), abs(d_diff) <= 0.1, "+-0.1 dB re alone")
    fg = inst.fingering([N(pa, 0.0, 2.0), N(pb, 0.3, 1.0)])
    rep.check("fingering(): the first note is reported as stopped by the next pluck", f"{fg[0]['stopped_by']} at {fg[0]['stop']}",
              fg[0]["stopped_by"] == "choke" and abs(fg[0]["stop"] - (0.3 - inst.CHOKE_PRE)) < 1e-6, "choke at 0.296")
    # the damped stroke: short and dull
    ys = inst.render([N(mid, 0.0, 1.0, 96, "staccato")], seed=5)
    yl = inst.render([N(mid, 0.0, 1.0, 96, "sustain")], seed=5)
    e = T.envelope_db(ys.mean(axis=1), 0.02, 0.005)
    below = np.nonzero(e < e.max() - 30.0)[0]
    t30 = float(below[0]) * 0.005 if len(below) else 9.9
    rep.check(f"damped stroke {midi_to_name(mid)}: time to -30 dB", round(t30, 3), t30 <= 0.25, "<= 0.25 s")
    fc = 1.3 * inst.MUTE_SPLIT * midi_to_hz(mid)
    du = share_above_db(ys, fc, 0.06, 0.2) - share_above_db(yl, fc, 0.06, 0.2)
    rep.check(f"damped stroke {midi_to_name(mid)}: energy above {1.3 * inst.MUTE_SPLIT:.1f} x f0, 60-200 ms, against a ringing note",
              round(du, 1), du <= -6.0, "<= -6 dB")


def check_strums(rep, inst):
    """A strum must be exactly the sum of its notes, each plucked alone at the time the instrument's plan gives
    (the variation of level and colour switched off for this, the seeded jitter of the strum left on). The
    difference is silence if the plucks are where the plan says, and -3 dB already if one string is 1 ms off."""
    chord = _chord(inst)
    opens = inst.TUNINGS[inst.DEFAULT_TUNING]
    base = type(inst)

    class TimingOnly(base):
        COMB_A, ATTACK_VAR, LEVEL_JIT, FORCE_JIT = (0.0, 0.0), 0.0, 0.0, 0.0

    timed = TimingOnly(limiter=False)
    plain = base(humanize=False, limiter=False)

    def rebuilt(y, notes, plan, late=None):
        tot = np.zeros(y.shape, dtype=np.float64)
        for i, (e, pl) in enumerate(zip(notes, plan)):
            t = pl["t"] + (0.001 if i == late else 0.0)
            solo = plain.render([N(e.pitch, t, 1.5 - t, e.velocity * pl["vscale"], "sustain", params={"_take": pl["take"], "let_ring": True})])
            n = min(len(solo), len(tot))
            tot[:n] += solo[:n]
        a, b = int(0.45 * SR), int(1.2 * SR)
        return float(10 * np.log10(np.mean((y[a:b] - tot[a:b]) ** 2) / np.mean(y[a:b] ** 2) + 1e-30))

    gap = 0.012
    for direction in ("down", "up"):
        ev = sorted([N(p, 0.5, 1.0, 96, "sustain", params={"strum": direction, "strum_ms": 1000 * gap, "let_ring": True}) for p in chord],
                    key=lambda e: e.pitch)
        y = timed.render(ev, seed=4)
        plan = [dict(pl) for pl in timed.last_plan]
        res = rebuilt(y, ev, plan)
        rep.check(f"strum {direction}: the audio against its notes placed at the planned times (difference)", round(res, 1), res <= -60.0, "<= -60 dB",
                  f"with one string 1 ms late: {rebuilt(y, ev, plan, late=1):.1f} dB")
        fg = {round(d["pitch"]): d["string"] for d in timed.fingering(ev)}
        seq = sorted(range(len(ev)), key=lambda i: fg[round(ev[i].pitch)], reverse=(direction == "down"))     # down: from the highest string number
        ts = [plan[i]["t"] for i in seq]
        gaps = np.diff(ts)
        rep.check(f"strum {direction}: strings in order ({' '.join(midi_to_name(int(ev[i].pitch)) for i in seq)}), ms after the written start",
                  [round(1000 * (t - 0.5), 1) for t in ts], bool(np.all(gaps > 0.002)), "each later than the one before")
        rep.check(f"strum {direction}: gaps between neighbouring strings, written 12 ms", " ".join(f"{1000 * g:.1f}" for g in gaps),
                  bool(np.all(np.abs(gaps - gap) <= 0.25 * gap + 1e-9)) and float(np.ptp(gaps)) > 0.0002, "12 ms +-25 %, not all the same")
        rep.check(f"strum {direction}: the first string is on the written start", round(1000 * (ts[0] - 0.5), 3), abs(ts[0] - 0.5) < 1e-9, "0 ms")
        vs = [plan[i]["vscale"] for i in seq]
        rep.check(f"strum {direction}: each later string is plucked lighter (share of the dynamic)", " ".join(f"{v:.2f}" for v in vs),
                  all(a > b for a, b in zip(vs, vs[1:])), "falling")
    ev = [N(p, 0.5, 1.0, 96, "sustain", params={"strum": "down", "strum_ms": 12}) for p in chord]
    a, b = inst.render(ev, seed=4), inst.render(ev, seed=4)
    ta = [pl["t"] for pl in inst.last_plan]
    c = inst.render(ev, seed=5)
    tb = [pl["t"] for pl in inst.last_plan]
    rep.check("strum: same seed, same samples", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))
    rep.check("strum: another seed, other gaps (largest difference, ms)", round(1000 * max(abs(x - y) for x, y in zip(ta, tb)), 2),
              max(abs(x - y) for x, y in zip(ta, tb)) > 0.0002 and not np.array_equal(a, c), "> 0.2 ms")
    quiet = base(humanize=False)
    down = lufs_momentary_max(quiet.render([N(p, 0.2, 1.0, 96, "sustain", params={"strum": "down"}) for p in chord]))
    up = lufs_momentary_max(quiet.render([N(p, 0.2, 1.0, 96, "sustain", params={"strum": "up"}) for p in chord]))
    rep.check("an up stroke is lighter than a down stroke", round(up - down, 2), -3.5 <= up - down <= -0.3, "-0.3 .. -3.5 dB")
    one = lufs_momentary_max(quiet.render([N(chord[0], 0.2, 1.0, 96, "sustain")]))
    rep.info(f"a {len(chord)}-string down strum against one note, vel 96 (dB)", round(down - one, 2))
    quiet.render([N(p, 0.5, 1.0, 96, "sustain", params={"strum": "down"}) for p in chord])
    t = sorted(pl["t"] for pl in quiet.last_plan)
    rep.check("default strum: first to last string (ms)", round(1000 * (t[-1] - t[0]), 1),
              abs((t[-1] - t[0]) - quiet.STRUM_GAP * (len(opens) - 1)) < 1e-6, f"{1000 * quiet.STRUM_GAP:.0f} ms per string")
    quiet.render([N(p, 0.5, 1.0, 96, "sustain", params={"strum": "down", "strum_ms": 0}) for p in chord])
    t = [pl["t"] for pl in quiet.last_plan]
    rep.check("strum_ms = 0: all strings at once (spread, ms)", round(1000 * (max(t) - min(t)), 3), max(t) - min(t) < 1e-9, "0 ms")
    # chord without a strum: plucked together, within PINCH
    inst.render([N(p, 0.5, 1.0, 96, "sustain") for p in chord], seed=4)
    t = [pl["t"] for pl in inst.last_plan]
    rep.check("a chord without params.strum: plucks within (ms)", round(1000 * (max(t) - min(t)), 2), 0.0 < max(t) - min(t) <= inst.PINCH + 1e-9,
              f"<= {1000 * inst.PINCH:.0f} ms, not 0")


def check_repeats(rep, inst):
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    p = (lo + hi) // 2 + 1
    both = inst.render([N(p, 0.0, 0.45, 96, "sustain"), N(p, 0.5, 0.45, 96, "sustain")], seed=1)
    takes = [pl["take"] for pl in inst.last_plan]
    one = inst.render([N(p, 0.0, 0.45, 96, "sustain")], seed=1)
    n = min(len(both), len(one))
    second = (both[:n] - one[:n])[int(0.5 * SR) - 96:]
    first = one[: int(0.45 * SR)]
    k = int(0.3 * SR)
    rho = max(abs(corr(first[max(0, 96 - s): 96 - s + k].mean(axis=1), second[max(0, s): s + k].mean(axis=1))) for s in range(0, 192, 4))
    two = takes[0] != takes[1]
    if two:
        rep.check(f"repeated note {midi_to_name(p)}: the second pluck is another take (waveform correlation, best lag)", round(rho, 3),
                  rho < 0.98, "< 0.98", f"takes {takes[0].split('/')[1]}, {takes[1].split('/')[1]}")
    else:
        rep.info(f"repeated note {midi_to_name(p)}: one recording, waveform correlation of two plucks", round(rho, 3),
                 "the fundamental keeps its phase; the colour differs (next row)")
    la, lb = lufs_momentary_max(one), lufs_momentary_max(second)
    rep.check("repeated note: level of the two plucks", round(abs(la - lb), 2), abs(la - lb) <= 1.5, "|dL| <= 1.5 dB")
    f0 = midi_to_hz(p)

    def parts(x):
        m = x.mean(axis=1)[: int(0.25 * SR)]
        S = np.abs(np.fft.rfft(m * np.hanning(len(m)), 1 << 16))
        return np.array([20 * np.log10(S[int(j * f0 * 0.97 / (SR / 65536)): int(j * f0 * 1.03 / (SR / 65536)) + 1].max() + 1e-12) for j in range(1, 9)])
    dp = np.abs(parts(one) - parts(second[96:]))
    rep.check("repeated note: largest difference of partials 1-8 between the two plucks", round(float(dp.max()), 2),
              dp.max() >= 1.0 and (two or dp.max() <= 8.0), ">= 1 dB" + ("" if two else ", <= 8 dB (a variation, not another note)"),
              "partials 1-8: " + " ".join(f"{x:.1f}" for x in dp))
    # eight in a row
    ev = [N(p, 0.25 * j, 0.24, 96, "sustain") for j in range(8)]
    inst.render(ev, seed=2)
    takes = [pl["take"] for pl in inst.last_plan]
    pool = len(inst.pool(p))
    rep.check(f"eight {midi_to_name(p)} in a row: takes used / in the pool", f"{len(set(takes))}/{pool}",
              len(set(takes)) == min(pool, 8) and (pool < 2 or all(a != b for a, b in zip(takes, takes[1:]))),
              "all of the pool, never the same take twice running" if pool > 1 else "one recording: the seeded variation does the work")
    # how many notes have how many takes
    sizes = [len(inst.pool(q)) for q in range(lo, hi + 1)]
    rep.info("takes per note: notes with 1 / 2 / 3 or more", f"{sizes.count(1)} / {sizes.count(2)} / {sum(1 for s in sizes if s >= 3)}")


def check_refused(rep, inst):
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    opens = inst.TUNINGS[inst.DEFAULT_TUNING]
    ns = len(opens)
    rep.check(f"{ns + 1} notes at once refused ({ns} strings)", True, rejected(inst, [N(lo + 5 + 2 * k, 0, 1.0, 80) for k in range(ns + 1)]), "PlayabilityError")
    s_lo = min(opens)
    rep.check(f"{midi_to_name(s_lo)} + {midi_to_name(s_lo + 2)} together refused (both need the lowest string)", True,
              rejected(inst, [N(s_lo, 0, 1.0, 80), N(s_lo + 2, 0, 1.0, 80)]), "PlayabilityError")
    rep.check("the same two one after the other are played", True, not rejected(inst, [N(s_lo, 0, 1.0, 80), N(s_lo + 2, 0.5, 1.0, 80)]), "no error")
    rep.check("params.string that cannot play the note refused", True, rejected(inst, [N(s_lo, 0, 1.0, 80, params={"string": 1})]), "PlayabilityError")
    rep.check("params.strum = 'sideways' refused", True, rejected(inst, [N(lo + 7, 0, 1.0, 80, params={"strum": "sideways"}), N(lo + 12, 0, 1.0, 80)]), "PlayabilityError")
    rep.check("unknown params.tuning refused", True, rejected(inst, [N(lo + 7, 0, 1.0, 80, params={"tuning": "dadgad"})]), "PlayabilityError")
    rep.check("unknown articulation refused", True, rejected(inst, [N(lo + 7, 0, 1.0, 80, "tremolo")]), "PlayabilityError")
    rep.check("velocity 0 refused", True, rejected(inst, [N(lo + 7, 0, 1.0, 0)]), "PlayabilityError")
    d = inst.describe()
    rep.check("describe(): ranges, polyphony = strings, family", f"{d['family']}, {d['max_polyphony']} strings, {d['ranges']['sustain']}",
              d["family"] == "plucked" and d["max_polyphony"] == ns and d["ranges"]["sustain"] == [lo, hi], "plucked")


def check_limiters_and_speed(rep, inst, dense):
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    worst_pk, worst_dip = -99.0, 0.0
    for p in range(lo, hi + 1):
        y = inst.render([N(p, 0.0, 1.0, 127, "sustain")], seed=4)
        worst_pk, worst_dip = max(worst_pk, peak_db(y)), max(worst_dip, inst.last_ceiling_db)
        if inst.last_gr_db != 0.0:
            rep.check(f"output limiter idle on one note vel 127 ({midi_to_name(p)})", inst.last_gr_db, False, "0 dB")
    rep.check("one note vel 127, every semitone: loudest sample peak", round(worst_pk, 2), worst_pk <= -3.0, "<= -3 dBFS",
              f"the pluck ceiling dipped by up to {worst_dip:.2f} dB")
    dip96 = 0.0
    for p in range(lo, hi + 1):
        inst.render([N(p, 0.0, 1.0, 96, "sustain")], seed=4)
        dip96 = max(dip96, inst.last_ceiling_db)
    rep.check("the pluck ceiling at velocity 96, every semitone (largest dip)", round(dip96, 2), dip96 <= 1.0, "<= 1 dB")
    chord = _chord(inst)
    inst.render([N(p, 0.0, 1.5, 100, "sustain", params={"strum": "down"}) for p in chord], seed=4)
    lim = {"ukulele": 0.0, "banjo": 2.0}[inst.id]
    rep.check(f"output limiter: {len(chord)}-string strum vel 100", round(inst.last_gr_db, 2), inst.last_gr_db <= lim, f"<= {lim:g} dB")
    inst.render([N(p, 0.0, 1.5, 80, "sustain", params={"strum": "down"}) for p in chord], seed=4)
    rep.check(f"output limiter idle: {len(chord)}-string strum vel 80", round(inst.last_gr_db, 2), inst.last_gr_db == 0.0, "0 dB")
    y = inst.render([N(p, 0.0, 1.5, 127, "sustain") for p in chord], seed=4)
    rep.check(f"{len(chord)} strings plucked together vel 127: peak / true peak", f"{peak_db(y):.2f}/{true_peak_db(y):.2f}",
              peak_db(y) < -1.0 and true_peak_db(y) < -0.5, "< -1 dBFS / -0.5 dBTP", f"output limiter: {inst.last_gr_db:.2f} dB")
    t0 = time.time()
    y = inst.render(dense, seed=1)
    dt = time.time() - t0
    rep.check(f"render speed: 60 s, {len(dense)} notes", round(dt, 2), dt < 30.0, "< 30 s")
    rep.check("that minute: peak / true peak", f"{peak_db(y):.2f}/{true_peak_db(y):.2f}", peak_db(y) < -1.0 and true_peak_db(y) < -0.5,
              "< -1 dBFS / -0.5 dBTP", f"output limiter: {inst.last_gr_db:.2f} dB")
    free = type(inst)(limiter=False).render(dense, seed=1).astype(np.float64)       # the pluck ceiling is off too
    over = np.abs(free).max(axis=1) > 10 ** (-1.5 / 20.0)
    hot = np.convolve(over, np.ones(int(0.05 * SR)), mode="same") > 0                # within 50 ms of a sample over the threshold
    rep.check("that minute: share of the time within 50 ms of a sample the output limiter has to hold", round(100 * float(hot.mean()), 2),
              hot.mean() <= {"ukulele": 0.01, "banjo": 0.08}[inst.id], f"<= {({'ukulele': 1, 'banjo': 8}[inst.id])} %",
              f"unlimited peak {peak_db(free):+.2f} dBFS")
    a = inst.render(dense[:60], seed=3)
    b = inst.render(dense[:60], seed=3)
    rep.check("that passage: same seed, same samples", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))


# ------------------------------------------------------------------------------------------ instruments
def test_ukulele(rep):
    inst = ub.INSTRUMENTS["ukulele"]()
    standard_battery(rep, inst, pitched=["sustain", "staccato"], sustained=["sustain"], reference_art="sustain")
    check_pitch_everywhere(rep, inst)
    check_levels(rep, inst, -20.0)
    check_velocity(rep, inst)
    check_clicks(rep, inst)
    check_decay_and_stops(rep, inst)
    check_strums(rep, inst)
    check_repeats(rep, inst)
    check_refused(rep, inst)
    # the fingering of a scale and of the four open strings (re-entrant: G4 is string 4)
    fg = inst.fingering([N(p, 0.5 * k, 0.5) for k, p in enumerate([60, 62, 64, 65, 67, 69, 71, 72])])
    got = [(d["string"], int(d["fret"])) for d in fg]
    want = [(3, 0), (3, 2), (2, 0), (2, 1), (4, 0), (1, 0), (1, 2), (1, 3)]
    rep.check("fingering of the C major scale (string, fret)", str(got), got == want, str(want))
    # chuck and tap
    plain = ub.INSTRUMENTS["ukulele"](humanize=False)
    for art in ("chuck", "tap"):
        y = plain.render([N(60, 0.1, 0.2, 96, art)])
        rep.check(f"{art} vel 96: sample peak", round(peak_db(y), 2), abs(peak_db(y) + 8.0) <= 1.0, "-8+-1 dBFS", f"{lufs_momentary_max(y):.1f} LUFS M max")
        y127 = inst.render([N(60, 0.1, 0.2, 127, art)], seed=3)
        rep.check(f"{art} vel 127: sample peak", round(peak_db(y127), 2), peak_db(y127) <= -3.0, "<= -3 dBFS")
        ys = plain.render([N(60, 0.1, 0.2, 30, art)])
        rep.check(f"{art}: vel 30 -> 96", round(lufs_momentary_max(y) - lufs_momentary_max(ys), 2), lufs_momentary_max(y) - lufs_momentary_max(ys) >= 10.0, ">= 10 dB")
        m = y.mean(axis=1)
        e = np.cumsum(m ** 2)
        t90 = float(np.argmax(e >= 0.9 * e[-1])) / SR - 0.1
        rep.check(f"{art}: 90 % of its energy within", round(t90, 3), t90 <= 0.15, "<= 0.15 s")
        a = inst.render([N(60, 0.1, 0.2, 96, art), N(60, 0.6, 0.2, 96, art)], seed=2)
        rho = corr(a[int(0.098 * SR): int(0.3 * SR)].mean(axis=1), a[int(0.598 * SR): int(0.8 * SR)].mean(axis=1))
        rep.check(f"two {art}s in a row are not the same samples (correlation)", round(rho, 3), rho < 0.98, "< 0.98")
    four = plain.render([N(p, 0.1, 0.2, 96, "chuck") for p in (60, 64, 67, 72)])
    one = plain.render([N(60, 0.1, 0.2, 96, "chuck")])
    rep.check("a chuck written as a four-note chord is one stroke", bool(np.array_equal(four, one)), bool(np.array_equal(four, one)))
    # the chuck stops every ringing string, the tap does not
    chord = [N(p, 0.0, 2.0, 96, "sustain", params={"strum": "down"}) for p in (67, 60, 64, 72)]
    ring = plain.render(chord + [N(86, 2.4, 0.1, 20, "staccato")])
    chk = plain.render(chord + [N(60, 0.5, 0.2, 96, "chuck"), N(86, 2.4, 0.1, 20, "staccato")])
    tap = plain.render(chord + [N(60, 0.5, 0.2, 96, "tap"), N(86, 2.4, 0.1, 20, "staccato")])
    d_chk = max(tone_db(chk, midi_to_hz(p), 0.75, 0.95) - tone_db(ring, midi_to_hz(p), 0.75, 0.95) for p in (60, 64))
    d_tap = max(abs(tone_db(tap, midi_to_hz(p), 0.75, 0.95) - tone_db(ring, midi_to_hz(p), 0.75, 0.95)) for p in (60, 64))
    rep.check("chuck: the ringing C4 and E4 0.25-0.45 s after it (re no chuck)", round(d_chk, 1), d_chk <= -25.0, "<= -25 dB")
    rep.check("tap: the ringing C4 and E4 ring on (re no tap)", round(d_tap, 1), d_tap <= 2.0, "+-2 dB")
    # a strummed minute: down-up eighths at 120, a chuck on 2 and 4
    prog = [[67, 60, 64, 72], [67, 60, 65, 69], [67, 62, 65, 71], [67, 60, 64, 72]]
    ev, t, k = [], 0.0, 0
    while t < 60.0:
        ch = prog[int(t // 2.0) % 4]
        if k % 4 == 2:
            ev.append(N(60, t, 0.2, 96, "chuck"))
        else:
            ev += [N(p, t, 0.25, 80 + 12 * ((k % 4) == 0), "sustain", params={"strum": "down" if k % 2 == 0 else "up"}) for p in ch]
        t += 0.25
        k += 1
    check_limiters_and_speed(rep, inst, ev)


def test_banjo(rep):
    inst = ub.INSTRUMENTS["banjo"]()
    standard_battery(rep, inst, pitched=["sustain", "staccato"], sustained=["sustain"], reference_art="sustain")
    check_pitch_everywhere(rep, inst)
    check_levels(rep, inst, -21.5)
    check_velocity(rep, inst)
    check_clicks(rep, inst)
    check_decay_and_stops(rep, inst)
    check_strums(rep, inst)
    check_repeats(rep, inst)
    check_refused(rep, inst)
    # the five-string's open G tuning: its drone, its bottom
    og = {"tuning": "open_g"}
    fg = inst.fingering([N(p, 0.2 * k, 0.2, params=og) for k, p in enumerate([55, 59, 67, 62, 50])])
    got = [(d["string"], int(d["fret"])) for d in fg]
    rep.check("open G tuning: G3 B3 G4 D4 D3 are the open strings 3 2 5 1 4", str(got), got == [(3, 0), (2, 0), (5, 0), (1, 0), (4, 0)], "all open")
    rep.check("open G tuning: C3 (under the 4th string) refused", True, rejected(inst, [N(48, 0, 1.0, 80, params=og)]), "PlayabilityError")
    rep.check("guitar tuning (default): E2 is played", True, not rejected(inst, [N(40, 0, 1.0, 80)]), "no error")
    # every take starts on time: each one played alone at 0.2 s, its onset read by the roll's detector
    lead = []
    for z in inst.zones:
        p = int(np.clip(round(z.root), 40, 74))
        y = inst.render([N(p, 0.2, 0.5, 96, "sustain", params={"_take": z.key})], seed=1)
        on = flux_onsets(y, 0.1, 0.3, 0.05)
        lead.append(1000.0 * (float(on[0]) - 0.2) if len(on) else 99.0)
    rep.check(f"all {len(lead)} takes: onset read by the detector against the written time (spread, ms)", round(max(lead) - min(lead), 2),
              max(lead) - min(lead) <= 3.0, "<= 3 ms (1 ms reading)", f"{min(lead):+.2f} .. {max(lead):+.2f} ms, std {np.std(lead):.2f}")
    # rolls: sixteenths at 132 (0.1136 s), forward roll 3-2-5 over G, then with the first string, let ring
    step = 60.0 / 132 / 4
    pat = [55, 59, 67, 55, 59, 62, 67, 59]
    for label, vel in (("vel 90", lambda k: 90), ("vel 40", lambda k: 40)):
        ev = [N(pat[k % 8], 0.3 + k * step, step, vel(k), "sustain", params={"tuning": "open_g", "let_ring": True}) for k in range(48)]
        y = inst.render(ev, seed=3)
        on = flux_onsets(y, 0.2, 0.3 + 47.5 * step, 0.6 * step)
        want = 0.3 + np.arange(48) * step
        if len(on) == 48:
            dev = (on - want) - np.median(on - want)
            p95 = float(np.percentile(np.abs(dev), 95))
            rep.check(f"roll, sixteenths at 132, {label}: onsets against the grid, 95 % within (ms)", round(1000 * p95, 2),
                      p95 <= 0.003 and np.std(dev) <= 0.0015, "<= 3 ms, std <= 1.5 ms (a 1 ms reading)",
                      f"std {1000 * np.std(dev):.2f} ms, worst single reading {1000 * np.max(np.abs(dev)):.1f} ms")
        else:
            rep.check(f"roll, sixteenths at 132, {label}: onsets found", len(on), False, "48")
        la = np.array([attack_lufs(y, t - 0.002) for t in want])
        rep.check(f"roll, {label}: loudness of each note's first 60 ms (std over 48 notes)", round(float(np.std(la)), 2), np.std(la) <= 1.5, "<= 1.5 dB",
                  f"range {la.max() - la.min():.1f} dB; takes used {len({pl['take'] for pl in inst.last_plan})}")
        by = {p: np.std(la[[k for k in range(48) if pat[k % 8] == p]]) for p in set(pat)}
        rep.check(f"roll, {label}: the same note from stroke to stroke (largest std of one pitch)", round(float(max(by.values())), 2),
                  max(by.values()) <= 1.5, "<= 1.5 dB")
    # the same roll at 208 (0.072 s per note): still every onset there
    step = 60.0 / 208 / 4
    ev = [N(pat[k % 8], 0.3 + k * step, step, 96, "sustain", params={"tuning": "open_g", "let_ring": True}) for k in range(48)]
    y = inst.render(ev, seed=5)
    on = flux_onsets(y, 0.2, 0.3 + 47.5 * step, 0.6 * step)
    rep.check("roll, sixteenths at 208: onsets found", len(on), len(on) == 48, "48")
    rep.check("roll at 208: output limiter", round(inst.last_gr_db, 2), inst.last_gr_db <= 1.0, "<= 1 dB")
    # a minute of rolls with a strum every bar
    prog = [[55, 59, 67, 62], [55, 60, 67, 64], [54, 57, 67, 62], [55, 59, 67, 62]]
    ev, t, k = [], 0.0, 0
    step = 0.125
    while t < 60.0:
        ch = prog[int(t // 2.0) % 4]
        if k % 16 == 0:
            ev += [N(p, t, 0.5, 96, "sustain", params={"tuning": "open_g", "strum": "down"}) for p in ch]
        else:
            ev.append(N(ch[(k * 3) % 4], t, step, 84, "sustain", params={"tuning": "open_g", "let_ring": True}))
        t += step
        k += 1
    check_limiters_and_speed(rep, inst, ev)


def main(ids):
    t0 = time.time()
    reports = []
    ok = True
    for i in ids:
        rep = Report(i)
        globals()["test_" + i](rep)
        ok &= rep.finish(None, exit=False)
        reports.append({"name": i, "failures": len(rep.failures), "rows": rep.rows})
    total = sum(len(r["rows"]) for r in reports)
    fails = sum(r["failures"] for r in reports)
    print(f"\n== ukulele_banjo: {total} rows, {fails} failures, {time.time() - t0:.1f}s")
    if set(ids) == set(IDS):
        (HERE / "test_results.json").write_text(json.dumps({"name": "ukulele_banjo", "failures": fails, "seconds": round(time.time() - t0, 1),
                                                           "reports": reports}, indent=1, default=str), encoding="utf-8", newline="\n")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main(sys.argv[1:] or IDS)
