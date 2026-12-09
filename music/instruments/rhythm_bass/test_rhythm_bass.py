"""Tests for the rhythm_bass folder: core.testkit.standard_battery on every id + instrument-specific checks.

    python music/instruments/rhythm_bass/test_rhythm_bass.py                  # all three ids
    python music/instruments/rhythm_bass/test_rhythm_bass.py bass_upright     # one

Battery: everything except its pitch probes (every 5th semitone, fundamental only). Pitch is checked here at
EVERY semitone of every pitched articulation with rhythm_bass_takes.tuning_cents (the rule is in its docstring:
fundamental and partials 2-4 for the electric basses, partials below D3 / fundamental from D3 for the plucked
upright, partials for staccato), over the alternate takes and three dynamics.
Own checks: reference level and peaks at every semitone; velocity steps (loudness never down, brightness and
attack rising, no jump at a layer); the line (a note rings, is cut by the next one, is stopped into a rest; the
release sample and its switch; short gaps; staccato and ghost notes; hammered-on legato; double stops);
repeated notes (alternate takes, no take twice within three notes); the low end (fundamental, DC, subsonics);
long notes past the end of the recording; runs of short notes at p, f, ff; clicks in phrases; determinism;
speed; and for the upright the bowed notes (steadiness, loop seams, swell, bow changes, slurs).
Writes test_results.json (all reports, when all three ran) and exits 1 on any failure.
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
from core.analysis import (dc_offset, find_clicks, loudness_curve, lufs_integrated, lufs_momentary_max, peak_db, release_report,
                           true_peak_db)
from core.events import NoteEvent
from core.instrument import PlayabilityError
from core.testkit import Report, standard_battery
from core.theory import midi_to_hz, midi_to_name

import instrument as rhythm_bass
from rhythm_bass_common import load_calibration
from rhythm_bass_takes import SHORT_WINDOW, by_key, pitch_estimates, short_estimate, tuning_cents

N = NoteEvent
IDS = ["bass_electric", "bass_electric_pick", "bass_upright"]


# ------------------------------------------------------------------------------------------ measures
def env_db(y, t0, t1):
    m = np.asarray(y[int(t0 * SR):int(t1 * SR)], dtype=np.float64)
    m = m.mean(axis=1) if m.ndim == 2 else m
    return float(10 * np.log10(np.mean(m ** 2) + 1e-30))


def upper_share_db(y, f0, t1=0.3, ratio=6.0):
    """Energy above ratio x f0 (the upper partials and the attack) re the whole, first t1 seconds, dB."""
    m = np.asarray(y[: int(t1 * SR)], dtype=np.float64).mean(axis=1)
    f, P = signal.welch(m, SR, nperseg=4096)
    return float(10 * np.log10(P[f >= ratio * f0].sum() / (P.sum() + 1e-30) + 1e-30))


def hf_db(y, t0, t1, hz=1500.0):
    m = np.asarray(y, dtype=np.float64).mean(axis=1)
    h = signal.sosfilt(signal.butter(4, hz, "high", fs=SR, output="sos"), m)
    return float(10 * np.log10(np.mean(h[int(t0 * SR):int(t1 * SR)] ** 2) + 1e-30))


def clicks_away(y, onsets, offs=(), guard=0.016):
    """Clicks that are not a note onset (the pluck) and not a recorded stop (25 ms after a note-off into a rest)."""
    out = []
    for (t, ex) in find_clicks(y):
        if any(-guard - 0.012 <= t - o <= guard for o in onsets):
            continue
        if any(-0.005 <= t - o <= 0.045 for o in offs):
            continue
        out.append((round(t, 3), round(ex, 1)))
    return out


def judge(y, inst_name, group, pitch, t0, t1):
    est = pitch_estimates(y, midi_to_hz(pitch), t0, t1)
    return tuning_cents(est, inst_name, group, pitch), est


def expect_error(rep, name, fn):
    try:
        fn()
        rep.check(name, False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check(name, True, True, "PlayabilityError")


# ------------------------------------------------------------------------------------------ shared checks
def check_pitch(rep, inst, art, group, window, top_takes=1, vels=(40, 96, 124), label=None, tol=5.0):
    """Every semitone at three dynamics (so every recorded layer), the alternates in rotation: two of them at
    velocity 96, one at the soft and the loud dynamic (all eight of the pick's ff takes); bowed notes with both
    bows. Every take's own tuning is in calibration.json; this checks what the instrument renders."""
    lo, hi = (int(v) for v in inst.ranges[art])
    worst, where, other = 0.0, "", 0.0
    early = 0.0
    n = 0
    for p in range(lo, hi + 1):
        for v in vels:
            if group == "arco":
                prms = [{"bow": "down"}, {"bow": "up"}] if v == 96 else [{"bow": ("down", "up")[p % 2]}]
            elif v == 96:
                prms = [{"take": p % 4}, {"take": (p + 2) % 4}]
            elif v == vels[-1] and top_takes > 1:
                prms = [{"take": k} for k in range(top_takes)] if p % 2 == 0 else [{"take": p % top_takes}]
            else:
                prms = [{"take": (p + (1 if v == vels[0] else 3)) % 4}]
            for prm in prms:
                y = inst.render([N(p, 0.0, window[1] + 0.05, v, art, params=prm)], seed=1)
                c, est = judge(y, inst.INST, group, p, *window)
                n += 1
                if not np.isfinite(c):
                    c = 99.0
                if abs(c) > abs(worst):
                    worst, where = c, f"{midi_to_name(p)} vel {v} {prm}"
                # the estimator the rule did not use, where it means something (strong fundamental, both finite)
                if np.isfinite(est["cf"]) and np.isfinite(est["ch"]) and est["f1"] >= -12 and group in ("reg", "arco"):
                    other = max(other, abs(est["cf"]), abs(est["ch"]))
                if group == "reg" and v == vels[-1] and prm is prms[0]:
                    c2, _ = judge(y, inst.INST, group, p, 0.03, 0.6)
                    early = max(early, abs(c2)) if np.isfinite(c2) else early
    name = label or art
    rep.check(f"pitch {name}: every semitone {midi_to_name(lo)}-{midi_to_name(hi)}, {n} notes (worst)", round(worst, 2),
              abs(worst) <= tol, f"|c|<={tol}", where)
    if group in ("reg", "arco"):
        rep.check(f"pitch {name}: fundamental AND partials 2-4, each alone (worst)", round(other, 2), other <= 5.0, "|c|<=5",
                  "where the fundamental is within 12 dB of the strongest low partial")
    if group == "reg":
        rep.check(f"pitch {name}: first 0.6 s of a hard pluck (worst)", round(early, 2), early <= 6.0, "|c|<=6",
                  "a hard pluck starts sharp; the take is tuned 30 % of the way to its early pitch")


def check_pitch_short(rep, inst, recorded: bool):
    """Staccato, every semitone, every take: too short for the partials 2-4 estimate (see short_estimate).
    Recorded staccato takes: the short-note estimate must read what an in-tune RINGING note of that fret reads
    with it (calibration "stac_offset": +0.7..+8 cents, the stiffness of the string). Staccato made from the
    ringing takes: it must read what the same take reads when it rings."""
    lo, hi = (int(v) for v in inst.ranges["staccato"])
    off = load_calibration().get("stac_offset", {})
    worst, where, n = 0.0, "", 0
    for p in range(lo, hi + 1):
        for tk in range(4):
            y = inst.render([N(p, 0.0, 0.3, 96, "staccato", params={"take": tk})], seed=1)
            c = short_estimate(y, midi_to_hz(p), *SHORT_WINDOW)
            if recorded:
                c -= float(off[str(p)])
            else:
                c -= short_estimate(inst.render([N(p, 0.0, 0.5, 96, "sustain", params={"take": tk})], seed=1), midi_to_hz(p), *SHORT_WINDOW)
            n += 1
            if abs(c) > abs(worst):
                worst, where = c, f"{midi_to_name(p)} take {tk}"
    what = "re an in-tune ringing note of the fret" if recorded else "re the same take ringing"
    rep.check(f"pitch staccato: every semitone, every take, short-note estimate {what}, {n} notes (worst)", round(worst, 2),
              abs(worst) <= 5.0, "|c|<=5", where)


def check_levels(rep, inst, art, spread_limit, label=None):
    lo, hi = (int(v) for v in inst.ranges[art])
    lv, pk = {}, {}
    for p in range(lo, hi + 1):
        lv[p] = lufs_momentary_max(inst.render([N(p, 0.0, 1.0, 96, art)], seed=2))
        pk[p] = peak_db(inst.render([N(p, 0.0, 0.6, 127, art, params={"take": p % 4})], seed=4))
    v = np.array(list(lv.values()))
    name = label or art
    rep.check(f"reference level {name} vel96, every semitone (median)", round(float(np.median(v)), 2), abs(np.median(v) + 20.0) <= 1.0,
              "-20+-1 LUFS")
    rep.check(f"loudness spread {name} vel96, every semitone", round(float(v.max() - v.min()), 2), v.max() - v.min() <= spread_limit,
              f"<= {spread_limit} dB", f"min {midi_to_name(min(lv, key=lv.get))} {v.min():.1f} / max {midi_to_name(max(lv, key=lv.get))} {v.max():.1f}")
    w = max(pk, key=pk.get)
    rep.check(f"peak {name} vel127, every semitone (worst)", round(pk[w], 2), pk[w] <= -3.0, "<= -3 dBFS", midi_to_name(w))


VEL_STEPS = (8, 16, 24, 32, 40, 48, 56, 64, 72, 80, 88, 96, 104, 112, 120, 127)


def check_velocity_steps(rep, make, art, pitches, bright_ratio=6.0, min_bright=6.0, min_crest=0.5):
    """Loudness never steps down with velocity; the attack gets brighter and harder; no jump where the take
    changes layer. Measured without the per-note random variation (humanize off: the law itself), then the same
    with it over six seeds."""
    plain = make(humanize=False)
    table = {}
    for p in pitches:
        L, B, C = [], [], []
        for v in VEL_STEPS:
            y = plain.render([N(p, 0.0, 1.0, v, art)], seed=1)
            L.append(lufs_momentary_max(y))
            B.append(upper_share_db(y, midi_to_hz(p), ratio=bright_ratio))
            C.append(peak_db(y) - L[-1])
        L, B, C = np.array(L), np.array(B), np.array(C)
        table[midi_to_name(p)] = [round(float(x), 1) for x in L]
        steps = np.diff(L)
        nm = midi_to_name(p)
        rep.check(f"velocity steps {art} {nm}: smallest loudness step (16 velocities)", round(float(steps.min()), 2), steps.min() > 0.0,
                  "> 0 dB (never down)", f"largest {steps.max():.2f} dB; vel 8 {L[0]:.1f} .. vel 127 {L[-1]:.1f} LUFS")
        rise_b = float(B[-3:].mean() - B[:3].mean())
        rep.check(f"velocity steps {art} {nm}: upper partials, loud vs soft", round(rise_b, 1), rise_b >= min_bright, f">= +{min_bright} dB",
                  f"share above {bright_ratio:g} x f0: {B[0]:.1f} -> {B[-1]:.1f} dB")
        db = np.diff(B)
        rep.check(f"velocity steps {art} {nm}: largest brightness jump / fall between steps", f"{db.max():.1f}/{db.min():.1f}",
                  db.max() <= 8.0 and db.min() >= -4.0, "<= +8 / >= -4 dB", "without the morph: one jump of 10-17 dB, 12-14 flat steps")
        if min_crest is None:
            rep.info(f"velocity steps {art} {nm}: attack hardness (peak over loudness) vel 40 -> 120 (dB)", round(float(C[14] - C[4]), 2),
                     f"{C[4]:.1f} -> {C[14]:.1f} dB; as recorded (a pick, and a plucked low string, are as hard soft as loud)")
        else:
            rep.check(f"velocity steps {art} {nm}: attack hardness (peak over loudness) vel 40 -> 120", round(float(C[14] - C[4]), 2),
                      C[14] - C[4] >= min_crest, f">= +{min_crest:g} dB", f"{C[4]:.1f} -> {C[14]:.1f} dB")
    rep.info(f"velocity -> loudness table {art} (LUFS M-max at vel {VEL_STEPS})", json.dumps(table))
    human = make()
    p = pitches[len(pitches) // 2]
    M = np.array([[lufs_momentary_max(human.render([N(p, 0.0, 1.0, v, art)], seed=s)) for v in VEL_STEPS] for s in range(4)])
    mean = M.mean(axis=0)
    rep.check(f"velocity steps {art} {midi_to_name(p)} with the per-note variation (mean of 4 seeds): smallest step",
              round(float(np.diff(mean).min()), 2), np.diff(mean).min() > 0.0, "> 0 dB", f"note-to-note spread (std) {M.std(axis=0).mean():.2f} dB")


def check_line(rep, make, art, p, has_release, stop_drop=30.0):
    """The line: a note rings, the next note cuts it, a rest stops it."""
    inst = make(humanize=False)
    prm = {"take": 0}
    # rings while held
    y = inst.render([N(p, 0.0, 2.0, 96, art, params=prm)], seed=1)
    ring = env_db(y, 0.1, 0.2) - env_db(y, 0.9, 1.0)
    rep.check(f"line {art}: held note still rings after 1 s (level fall 0.15 s -> 0.95 s)", round(ring, 1), ring <= 14.0, "<= 14 dB")
    # stopped into a rest
    y = inst.render([N(p, 0.0, 0.5, 96, art, params=prm)], seed=1)
    drop = env_db(y, 0.44, 0.5) - env_db(y, 0.75, 0.81)
    rep.check(f"line {art}: stopped at the note-off (level 0.25 s later)", round(drop, 1), drop >= stop_drop, f">= {stop_drop} dB down")
    # cut by the next note: what is left of the first note once the second has begun
    a, b = N(p, 0.0, 0.5, 96, art, params=prm), N(p + 5, 0.5, 0.5, 96, art, params=prm)
    both = inst.render([a, b], seed=1)
    alone = inst.render([b], seed=1)
    n = min(len(both), len(alone))
    rest = both[:n] - alone[:n]
    left = env_db(rest, 0.53, 0.7) - env_db(rest, 0.40, 0.48)
    rep.check(f"line {art}: the next note takes the string over (first note 30 ms after it)", round(left, 1), left <= -50.0, "<= -50 dB")
    gap = env_db(both, 0.47, 0.49) - env_db(inst.render([N(p, 0.0, 2.0, 96, art, params=prm)], seed=1), 0.47, 0.49)
    rep.check(f"line {art}: no gap before the next note (level 20 ms before it re the held note)", round(gap, 2), gap >= -1.0, ">= -1 dB")
    # a rest shorter than 45 ms is no rest: the note rings into the next one
    c = N(p, 0.0, 0.47, 96, art, params=prm)
    short = inst.render([c, b], seed=1)
    d = env_db(short, 0.475, 0.49) - env_db(both, 0.475, 0.49)
    rep.check(f"line {art}: a 30 ms rest is played through (level in the rest re legato)", round(d, 2), abs(d) <= 0.5, "|d| <= 0.5 dB")
    # a real rest (150 ms) is a stop
    e = N(p, 0.0, 0.35, 96, art, params=prm)
    rested = inst.render([e, b], seed=1)
    d = env_db(rested, 0.46, 0.49) - env_db(both, 0.46, 0.49)
    rep.check(f"line {art}: a 150 ms rest is silent (level at its end re legato)", round(d, 1), d <= -15.0, "<= -15 dB")
    # double stops, and no more than two
    # (the pitch of two notes at once cannot be read off their sum: partials of one fall into the search window
    # of the other; each note alone is checked at every semitone above)
    n1, n2 = N(p, 0.0, 1.5, 96, art, params=prm), N(p + 7, 0.0, 1.5, 96, art, params=prm)
    y = inst.render([n1, n2], seed=1)
    dif = float(np.max(np.abs(y.astype(np.float64) - inst.render([n1], seed=1) - inst.render([n2], seed=1))))
    rep.check(f"line {art}: double stop (a fifth) = the two notes as they sound alone (largest sample difference)", dif, dif < 1e-5, "< 1e-5",
              f"limiter gain reduction {inst.last_gr_db:.2f} dB")
    y2 = inst.render([N(p, 0.0, 2.0, 96, art, params=prm), N(p + 7, 0.5, 0.5, 96, art, params=prm), N(p + 9, 1.0, 0.5, 96, art, params=prm)], seed=1)
    held = env_db(y2[:, 0] - 0, 1.3, 1.5)
    rep.check(f"line {art}: a held note is not cut by notes played over it (level at 1.4 s)", round(held - env_db(y2, 0.1, 0.2), 1),
              held - env_db(y2, 0.1, 0.2) >= -16.0, ">= -16 dB re its start")
    expect_error(rep, "three notes at once rejected", lambda: inst.render([N(p + 4 * k, 0, 1.0, 80, art) for k in range(3)]))
    if has_release:
        # the recorded stop: on by default, scaled by params.release, 0 = a plain damping
        on = inst.render([N(p, 0.0, 0.5, 96, art, params=prm)], seed=1)
        off = inst.render([N(p, 0.0, 0.5, 96, art, params={"take": 0, "release": 0})], seed=1)
        half = inst.render([N(p, 0.0, 0.5, 96, art, params={"take": 0, "release": 0.5})], seed=1)
        opt = make(humanize=False, release=0.0).render([N(p, 0.0, 0.5, 96, art, params=prm)], seed=1)
        same_before = bool(np.array_equal(on[: int(0.49 * SR)], off[: int(0.49 * SR)]))
        rep.check("release: identical up to the note-off with and without it", same_before, same_before)
        d = env_db(on - off, 0.5, 0.75) - env_db(on, 0.44, 0.5)
        rep.check("release: the recorded stop is there (difference to a plain damping, 0.25 s after the note-off)", round(d, 1), d >= -35.0,
                  ">= -35 dB re the note")
        rep.check("release: instrument option release=0 equals params.release=0", bool(np.array_equal(opt, off)), bool(np.array_equal(opt, off)))
        dh = env_db(half - off, 0.52, 0.7) - env_db(on - off, 0.52, 0.7)
        rep.check("release: params.release = 0.5 halves it (level of the release part)", round(dh, 2), -8.0 <= dh <= -4.0, "-6+-2 dB")
        # level-matched: the stop of a note that has almost died is quiet, of a fresh note loud
        fresh = inst.render([N(p, 0.0, 0.3, 96, art, params=prm)], seed=1)
        late = inst.render([N(p, 0.0, 3.5, 96, art, params=prm)], seed=1)
        a1 = env_db(fresh, 0.30, 0.36) - env_db(fresh, 0.22, 0.30)
        a2 = env_db(late, 3.50, 3.56) - env_db(late, 3.42, 3.50)
        rep.check("release: follows the level the string still has (stop re the note just before it, after 0.3 s / 3.5 s)",
                  f"{a1:+.1f}/{a2:+.1f}", abs(a1) <= 6.0 and abs(a2) <= 6.0, "|d| <= 6 dB each",
                  f"absolute: {env_db(fresh, 0.30, 0.36):.1f} / {env_db(late, 3.50, 3.56):.1f} dBFS")
        r = release_report(on, 0.5)
        rep.check("release: time to fall 60 dB after the note-off (s)", r["t60_s"], r["t60_s"] is not None and r["t60_s"] <= 1.2, "<= 1.2 s")
        expect_error(rep, "params.release = 5 rejected", lambda: inst.render([N(p, 0, 1.0, 80, art, params={"release": 5})]))


def check_shots(rep, make, p, sus_art, has_ghost_layers):
    """Staccato and ghost notes: short, quieter than a ringing note in the right proportion, cut by the next note."""
    inst = make(humanize=False)
    ref = inst.render([N(p, 0.0, 1.0, 96, sus_art, params={"take": 0})], seed=1)
    for art in ("staccato", "ghost"):
        if art not in inst.ranges:
            continue
        y = inst.render([N(p, 0.0, 0.25, 96, art, params={"take": 0})], seed=1)
        e = [env_db(y, t, t + 0.03) for t in np.arange(0.0, 1.0, 0.01)]
        pk = int(np.argmax(e))
        gone = next((i for i in range(pk, len(e)) if e[i] < e[pk] - 30.0), len(e))
        rep.check(f"{art}: 30 dB down after (s)", round(gone * 0.01, 2), gone * 0.01 <= (0.45 if art == "staccato" else 0.35),
                  "<= 0.45 s" if art == "staccato" else "<= 0.35 s")
        dl = lufs_momentary_max(y) - lufs_momentary_max(ref)
        lim = (-9.0, 0.0) if art == "staccato" else (-24.0, -6.0)
        rep.check(f"{art}: loudness re a ringing note at the same velocity", round(dl, 1), lim[0] <= dl <= lim[1], f"{lim[0]:g}..{lim[1]:g} dB",
                  f"peak {peak_db(y) - peak_db(ref):+.1f} dB")
        soft = inst.render([N(p, 0.0, 0.25, 30, art, params={"take": 0})], seed=1)
        loud = inst.render([N(p, 0.0, 0.25, 120, art, params={"take": 0})], seed=1)
        dr = lufs_momentary_max(loud) - lufs_momentary_max(soft)
        rep.check(f"{art}: dynamics vel 30 -> 120", round(dr, 1), dr >= 10.0, ">= 10 dB")
        # written long, sounds short; the next note damps what is left
        a, b = N(p, 0.0, 0.12, 110, art, params={"take": 0}), N(p + 3, 0.12, 0.5, 96, sus_art, params={"take": 0})
        both, alone = inst.render([a, b], seed=1), inst.render([b], seed=1)
        n = min(len(both), len(alone))
        rest = both[:n] - alone[:n]
        left = env_db(rest, 0.15, 0.4) - env_db(rest, 0.02, 0.10)
        rep.check(f"{art}: the next note damps what is left of it", round(left, 1), left <= -45.0, "<= -45 dB")
    if has_ghost_layers:
        g1 = inst.render([N(p, 0.0, 0.25, 96, "ghost", params={"take": 0})], seed=1)
        g2 = inst.render([N(p, 0.0, 0.25, 96, "ghost", params={"take": 1})], seed=1)
        k = int(0.2 * SR)
        a, b = g1[:k].mean(axis=1), g2[:k].mean(axis=1)
        rho = float(np.dot(a, b) / np.sqrt(np.dot(a, a) * np.dot(b, b)))
        rep.check("ghost: alternates are different recordings (waveform corr)", round(rho, 3), rho < 0.97, "< 0.97")


def check_legato(rep, make, art, p, sus_art):
    """A plucked note marked legato that takes over from the previous one is hammered on: no pluck."""
    inst = make(humanize=False)
    prm = {"take": 0}
    first = N(p, 0.0, 0.5, 100, sus_art, params=prm)
    plucked = inst.render([first, N(p + 2, 0.5, 0.8, 100, sus_art, params=prm)], seed=1)
    slurred = inst.render([first, N(p + 2, 0.5, 0.8, 100, sus_art, params={"take": 0, "legato": True})], seed=1)
    att_p = hf_db(plucked, 0.5, 0.53) - hf_db(plucked, 0.6, 0.7)
    att_s = hf_db(slurred, 0.5, 0.53) - hf_db(slurred, 0.6, 0.7)
    rep.check(f"legato ({art}): the hammered-on note has no pluck (attack HF re its own ring, plucked vs slurred)", f"{att_p:.1f}/{att_s:.1f}",
              att_s <= att_p - 4.0, "slurred >= 4 dB less")
    dl = env_db(slurred, 0.6, 0.9) - env_db(plucked, 0.6, 0.9)
    rep.check(f"legato ({art}): level of the hammered-on note re a plucked one", round(dl, 1), -8.0 <= dl <= 0.0, "-8..0 dB")
    c, _ = judge(slurred[int(0.5 * SR):], inst.INST, inst.RING_GROUP, p + 2, 0.08, 0.75)
    rep.check(f"legato ({art}): the hammered-on note is in tune", round(c, 2), abs(c) <= 5.0, "|c|<=5")
    bad = clicks_away(slurred, [0.0], guard=0.02)
    rep.check(f"legato ({art}): no click at the junction", len(bad), len(bad) == 0, "0", str(bad[:3]))
    lone = inst.render([N(p, 0.0, 0.8, 100, sus_art, params={"take": 0, "legato": True})], seed=1)
    same = inst.render([N(p, 0.0, 0.8, 100, sus_art, params=prm)], seed=1)
    rep.check(f"legato ({art}): a legato note with nothing before it is plucked", bool(np.array_equal(lone, same)), bool(np.array_equal(lone, same)))


def check_repeats(rep, make, art, p, min_distinct):
    """A line of repeated eighth notes: alternate takes, never one take twice within three notes."""
    inst = make()
    ev = [N(p, 0.25 * k, 0.25, 100, art) for k in range(32)]
    y = inst.render(ev, seed=3)
    takes = list(inst.last_takes)
    near = sum(1 for i in range(1, len(takes)) if takes[i] in takes[max(0, i - 2): i])
    rep.check(f"repeats {art}: a take used again within three notes (32 eighths)", near, near == 0, "0")
    rep.check(f"repeats {art}: different takes used", len(set(takes)), len(set(takes)) >= min_distinct, f">= {min_distinct}",
              f"layers {sorted({by_key()[k].layer for k in takes})}")
    cyc = max((sum(1 for i in range(n, len(takes)) if takes[i] == takes[i - n]) / (len(takes) - n) for n in (3, 4, 5, 6, 8)), default=0.0)
    rep.check(f"repeats {art}: share of notes that repeat the take 3..8 notes earlier (a loop would be 1.0)", round(cyc, 2), cyc <= 0.6, "<= 0.6")
    pk = np.array([20 * np.log10(np.abs(y[int((0.25 * k) * SR): int((0.25 * k + 0.2) * SR)]).max() + 1e-12) for k in range(32)])
    lv = np.array([env_db(y, 0.25 * k, 0.25 * k + 0.15) for k in range(32)])
    rep.check(f"repeats {art}: level of the 32 notes, first 150 ms each (std / range)", f"{lv.std():.2f}/{np.ptp(lv):.2f}",
              0.05 <= lv.std() <= 1.2 and np.ptp(lv) <= 4.0, "0.05..1.2 / <= 4 dB", f"they differ, within a player's evenness; peaks std {pk.std():.2f}, range {np.ptp(pk):.2f} dB")
    inst.render(ev, seed=3)
    rep.check(f"repeats {art}: same seed, same takes", takes == list(inst.last_takes), takes == list(inst.last_takes))
    inst.render(ev, seed=4)
    rep.check(f"repeats {art}: another seed, other takes", takes != list(inst.last_takes), takes != list(inst.last_takes))
    # in the line itself: the first 120 ms of each note against the note before it (the earlier note is cut 12 ms
    # before each onset, so the window holds the new note alone)
    k = int(0.12 * SR)
    m = y.mean(axis=1)
    ws = [m[int(0.25 * i * SR): int(0.25 * i * SR) + k] for i in range(1, 32)]
    pair = [abs(float(np.dot(a, b) / np.sqrt(np.dot(a, a) * np.dot(b, b)))) for a, b in zip(ws[:-1], ws[1:])]
    rep.check(f"repeats {art}: consecutive notes of the line, waveform corr of their first 120 ms (median / largest)",
              f"{np.median(pair):.3f}/{max(pair):.3f}", max(pair) < 0.999, "largest < 0.999 (never the same sample twice)")
    plain = make(humanize=False)
    xs = [plain.render([N(p, 0.0, 0.5, 100, art, params={"take": t})], seed=1)[:k].mean(axis=1) for t in range(4)]
    rhos = [abs(float(np.dot(a, b) / np.sqrt(np.dot(a, a) * np.dot(b, b)))) for i, a in enumerate(xs) for b in xs[i + 1:]]
    rep.check(f"repeats {art}: the four takes of the fret are different recordings (waveform corr, median / largest)",
              f"{np.median(rhos):.3f}/{max(rhos):.3f}", max(rhos) < 0.9995, "< 0.9995 (never the same file)")


def check_low_end(rep, inst, art, group, fund_limit):
    lo = int(inst.ranges[art][0])
    for p in (lo, lo + 1, lo + 3, lo + 5):
        f0 = midi_to_hz(p)
        y = inst.render([N(p, 0.0, 3.0, 100, art, params={"take": 0} if group != "arco" else {})], seed=1)
        est = pitch_estimates(y, f0, 0.12, 2.0)
        m = np.asarray(y, dtype=np.float64).mean(axis=1)
        f, P = signal.welch(m, SR, nperseg=1 << 16)
        tot = P.sum() + 1e-30
        sub = 10 * np.log10(P[f < 0.6 * f0].sum() / tot + 1e-30)
        s20 = 10 * np.log10(P[f < 20.0].sum() / tot + 1e-30)
        nm = midi_to_name(p)
        if fund_limit is None or p == lo + 5:
            rep.info(f"low end {art} {nm}: fundamental ({f0:.1f} Hz) re the strongest of partials 1-4 (dB)", round(est["f1"], 1),
                     "a double bass radiates little of the fundamental of its lowest notes" if fund_limit is None else
                     "E1 on the B string: this bass has a weak fundamental there (recorded: -16..-20 dB)")
        else:
            rep.check(f"low end {art} {nm}: fundamental ({f0:.1f} Hz) re the strongest of partials 1-4", round(est["f1"], 1),
                      est["f1"] >= fund_limit, f">= {fund_limit} dB")
        rep.check(f"low end {art} {nm}: energy below 0.6 x f0 / below 20 Hz re the note", f"{sub:.1f}/{s20:.1f}", sub <= -40.0 and s20 <= -40.0,
                  "<= -40 dB each")
        dc = float(np.max(np.abs(dc_offset(y))))
        rep.check(f"low end {art} {nm}: DC offset", dc, dc < 1e-4, "< 1e-4")


def check_long(rep, inst, art, pitches, seconds=10.0, decays=True, max_rise=1.5):
    """Notes longer than their recording keep decaying: no click, no bump where the recording ends."""
    for p in pitches:
        y = inst.render([N(p, 0.0, seconds, 100, art, params={"take": 0})], seed=1)
        cl = [c for c in find_clicks(y) if 0.3 < c[0] < seconds - 0.05]
        t, lk = loudness_curve(y, 0.4, 0.1)
        sel = (t > 1.0) & (t < seconds - 0.3)
        k = lk[sel]
        rise = float(np.max(k - np.minimum.accumulate(k)))
        fall = float(k[np.searchsorted(t[sel], 4.0)] - k[-1])
        nm = midi_to_name(p)
        rep.check(f"long note {art} {nm} {seconds:g} s: clicks", len(cl), len(cl) == 0, "0", str(cl[:3]))
        rep.check(f"long note {art} {nm}: largest level rise after 1 s", round(rise, 2), rise <= max_rise, f"<= {max_rise:g} dB")
        if decays:
            rep.check(f"long note {art} {nm}: keeps decaying past the recording (4 s -> end)", round(fall, 1), fall >= 3.0, ">= 3 dB",
                      f"level at the note-off {k[-1]:.1f} LUFS")
        else:
            rep.info(f"long note {art} {nm}: level at 4 s / at the note-off (LUFS)", f"{k[np.searchsorted(t[sel], 4.0)]:.1f}/{k[-1]:.1f}",
                     "the recording has rung out; nothing is added")


def check_short_runs(rep, make, arts, base):
    """How a run of short notes lands at p, f and ff (16 notes, eighths at 120 bpm, 0.2 s each)."""
    inst = make()
    line = [0, 0, 7, 0, 5, 5, 3, 0, 0, 0, 7, 10, 12, 10, 7, 5]
    out = {}
    for art in arts:
        row = {}
        for name, v in (("p", 40), ("f", 100), ("ff", 124)):
            ev = [N(base + s, 0.25 * k, 0.2, v, art) for k, s in enumerate(line)]
            y = inst.render(ev, seed=5)
            row[name] = (lufs_integrated(y[: int(4.2 * SR)]), lufs_momentary_max(y), peak_db(y), upper_share_db(y[int(1.0 * SR):], midi_to_hz(base), t1=2.0))
        out[art] = {k: [round(float(x), 1) for x in v] for k, v in row.items()}
        df, dff = row["f"][0] - row["p"][0], row["ff"][0] - row["f"][0]
        rep.check(f"run of 16 short notes {art}: integrated loudness p / f / ff", " / ".join(f"{row[k][0]:.1f}" for k in ("p", "f", "ff")),
                  df >= 8.0 and dff >= 1.0, "f >= p + 8, ff >= f + 1 dB",
                  "M-max " + " / ".join(f"{row[k][1]:.1f}" for k in ("p", "f", "ff")) + "; peak " + " / ".join(f"{row[k][2]:.1f}" for k in ("p", "f", "ff")))
        rep.check(f"run of 16 short notes {art}: brighter with the dynamic (upper-partial share p -> ff)", round(row["ff"][3] - row["p"][3], 1),
                  row["ff"][3] - row["p"][3] >= 3.0, ">= +3 dB")
        rep.check(f"run of 16 short notes {art}: ff peak", round(row["ff"][2], 2), row["ff"][2] <= -3.0, "<= -3 dBFS")
    rep.info("short runs: [LUFS-I, LUFS M-max, peak dBFS, upper share dB] at p / f / ff", json.dumps(out))


def check_phrase(rep, make, sus_art, base, extra_arts):
    """A syncopated line with ghost notes, staccato, rests and a hammer-on: no clicks away from plucks and stops."""
    inst = make()
    step = 0.15
    pat = [(0, 0, 2, sus_art), (3, 0, 1, "ghost"), (4, 7, 1, sus_art), (6, 0, 1, "ghost"), (7, 5, 2, sus_art), (10, 3, 1, "staccato"),
           (11, 0, 1, "ghost"), (12, 0, 3, sus_art), (15, -2, 1, sus_art), (16, 0, 2, sus_art), (18, 7, 1, "staccato"), (20, 12, 2, sus_art),
           (22, 10, 1, sus_art), (23, 7, 1, sus_art), (24, 5, 4, sus_art), (30, 0, 1, "ghost"), (31, 0, 1, "ghost")]
    ev, offs = [], []
    for (k, s, ln, art) in pat:
        if art not in inst.ranges:
            art = sus_art
        ev.append(N(base + s, 0.2 + k * step, ln * step, 84 + 6 * ((k * 7) % 5), art))
    ev[13].params = {"legato": True}
    ev.sort(key=lambda e: e.start)
    for i, e in enumerate(ev):
        nxt = ev[i + 1].start if i + 1 < len(ev) else 1e9
        if nxt - e.end > 0.045:
            offs.append(e.end)
    y = inst.render(ev, seed=8)
    bad = clicks_away(y, [e.start for e in ev], offs)
    rep.check("phrase (syncopated, ghost notes, rests, a hammer-on): clicks away from plucks and stops", len(bad), len(bad) == 0, "0", str(bad[:4]))
    rep.check("phrase: peak / true peak", f"{peak_db(y):.2f}/{true_peak_db(y):.2f}", peak_db(y) < -1.0 and true_peak_db(y) < -0.5, "< -1 dBFS / -0.5 dBTP")
    rep.check("phrase: limiter idle", round(inst.last_gr_db, 2), inst.last_gr_db == 0.0, "0 dB")
    a, b = inst.render(ev, seed=8), inst.render(ev, seed=8)
    rep.check("phrase: deterministic (same seed)", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))
    c = inst.render(ev, seed=9)
    rep.check("phrase: another seed differs", not np.array_equal(a, c), not np.array_equal(a, c))


def check_speed_and_headroom(rep, make, art, lo, hi):
    inst = make()
    rng = np.random.default_rng(0)
    ev, t = [], 0.0
    p = (lo + hi) // 2
    while t < 60.0:
        p = int(np.clip(p + rng.integers(-4, 5), lo, hi))
        ev.append(N(p, t, 0.25, 70 + 30 * rng.random(), art))
        t += 0.25
    t0 = time.time()
    y = inst.render(ev, seed=1)
    dt = time.time() - t0
    rep.check(f"render speed: 60 s of eighths at 120 bpm ({len(ev)} notes)", round(dt, 2), dt < 25.0, "< 25 s")
    rep.check("60 s passage: peak / true peak", f"{peak_db(y):.2f}/{true_peak_db(y):.2f}", peak_db(y) < -1.0 and true_peak_db(y) < -0.5,
              "< -1 dBFS / -0.5 dBTP")
    rep.check("60 s passage: limiter idle", round(inst.last_gr_db, 2), inst.last_gr_db == 0.0, "0 dB")
    m = (lo + hi) // 2
    y = inst.render([N(m, 0.0, 1.5, 127, art), N(m + 7, 0.0, 1.5, 127, art)], seed=4)
    rep.check("fff double stop: peak / true peak", f"{peak_db(y):.2f}/{true_peak_db(y):.2f}", peak_db(y) < -1.0 and true_peak_db(y) < -0.5,
              "< -1 dBFS / -0.5 dBTP", f"limiter gain reduction {inst.last_gr_db:.2f} dB")


# ------------------------------------------------------------------------------------------ the three ids
def _electric(rep, iid, group_inst, top_takes, has_release, recorded_shots, min_distinct, steps=None):
    make = rhythm_bass.INSTRUMENTS[iid]
    inst = make()
    plain = make(humanize=False)
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    standard_battery(rep, inst, pitched=[], sustained=["sustain"], reference_art="sustain", skip=("pitch",))
    check_pitch(rep, plain, "sustain", "reg", (0.12, 1.25), top_takes=top_takes or 1)
    check_pitch_short(rep, plain, recorded_shots)
    check_levels(rep, plain, "sustain", 1.0)
    check_velocity_steps(rep, make, "sustain", (lo, 33, 45, 57), **(steps or {}))
    check_line(rep, make, "sustain", 33, has_release)
    check_shots(rep, make, 40, "sustain", recorded_shots)
    check_legato(rep, make, "legato", 40, "sustain")
    check_repeats(rep, make, "sustain", 40, min_distinct)
    check_repeats(rep, make, "staccato", 40, 4)
    check_low_end(rep, plain, "sustain", "reg", -14.0)
    check_long(rep, plain, "sustain", (lo, 28, 45, hi))
    check_short_runs(rep, make, ("sustain", "staccato"), 33)
    check_phrase(rep, make, "sustain", 33, ())
    check_speed_and_headroom(rep, make, "sustain", lo, hi)


def test_bass_electric(rep):
    _electric(rep, "bass_electric", "black", None, True, True, 6)


def test_bass_electric_pick(rep):
    # the pick's brightness sits higher up (above 12 x f0) and only f and ff were recorded: 4 dB is asked for
    _electric(rep, "bass_electric_pick", "blue", 8, False, False, 6, steps={"bright_ratio": 12.0, "min_bright": 4.0, "min_crest": None})


def test_bass_upright(rep):
    make = rhythm_bass.INSTRUMENTS["bass_upright"]
    inst = make()
    plain = make(humanize=False)
    lo, hi = (int(v) for v in inst.ranges["pizzicato"])
    standard_battery(rep, inst, pitched=[], sustained=["pizzicato", "sustain"], reference_art="pizzicato", skip=("pitch",))
    check_pitch(rep, plain, "pizzicato", "pizz", (0.03, 0.6))
    check_pitch(rep, plain, "sustain", "arco", (0.3, 1.5), label="sustain (bowed)")
    check_levels(rep, plain, "pizzicato", 6.0)
    check_levels(rep, plain, "sustain", 1.5, label="sustain (bowed)")
    # the lowest string's soft and loud plucks differ little in spectrum and not in crest (as recorded): 1.5 dB is asked for
    check_velocity_steps(rep, make, "pizzicato", (24, 33, 45, 57), bright_ratio=4.0, min_bright=1.5, min_crest=None)
    check_line(rep, make, "pizzicato", 33, False, stop_drop=25.0)
    check_shots(rep, make, 40, "pizzicato", False)
    inst2 = make(humanize=False)
    # pizzicato hammer-on via params.legato
    a = inst2.render([N(40, 0.0, 0.5, 100, "pizzicato", params={"take": 0}), N(42, 0.5, 0.8, 100, "pizzicato", params={"take": 0, "legato": True})], seed=1)
    b = inst2.render([N(40, 0.0, 0.5, 100, "pizzicato", params={"take": 0}), N(42, 0.5, 0.8, 100, "pizzicato", params={"take": 0})], seed=1)
    d = (hf_db(b, 0.5, 0.53, 800.0) - hf_db(b, 0.6, 0.7, 800.0)) - (hf_db(a, 0.5, 0.53, 800.0) - hf_db(a, 0.6, 0.7, 800.0))
    rep.check("pizzicato with params.legato: hammered on, no pluck (attack HF re a plucked note)", round(-d, 1), d >= 4.0, "<= -4 dB")
    check_repeats(rep, make, "pizzicato", 40, 6)
    check_low_end(rep, plain, "pizzicato", "pizz", None)
    check_low_end(rep, plain, "sustain", "arco", None)
    # the A0 take (a string tuned down from C) beats against the open strings as it dies: 3.2 dB up at -45 dB re the pluck
    check_long(rep, plain, "pizzicato", (21, 24, 33), seconds=8.0, decays=False, max_rise=4.0)
    check_short_runs(rep, make, ("pizzicato",), 33)
    check_phrase(rep, make, "pizzicato", 33, ())
    check_speed_and_headroom(rep, make, "pizzicato", lo, hi)

    # ---- bowed notes
    blo, bhi = (int(v) for v in inst.ranges["sustain"])
    for p in (blo, 33, 45, 57, bhi):
        nm = midi_to_name(p)
        y = plain.render([N(p, 0.0, 12.0, 90, "sustain")], seed=3)
        _, st = loudness_curve(y[int(1.0 * SR):int(11.8 * SR)], 1.0, 0.25)
        rep.check(f"bowed {nm} 12 s: steady (1 s loudness std)", round(float(np.std(st)), 2), np.std(st) <= 1.0, "<= 1 dB")
        cl = [c for c in find_clicks(y) if 0.4 < c[0] < 11.95]
        rep.check(f"bowed {nm} 12 s: no clicks (loop seams)", len(cl), len(cl) == 0, "0", str(cl[:3]))
        c, _ = judge(y[int(7.0 * SR):], "meat", "arco", p, 0.0, 3.0)
        rep.check(f"bowed {nm} 12 s: pitch in the looped part (7-10 s)", round(c, 2), abs(c) <= 5.0, "|c|<=5")
    y = plain.render([N(45, 0.0, 6.0, 120, "sustain", expr=[[0.0, 0.15], [5.0, 1.0], [6.0, 1.0]])], seed=3)
    t, lk = loudness_curve(y, 0.4, 0.1)
    rise_db = float(lk[(t > 5.1) & (t < 5.8)].mean() - lk[(t > 0.5) & (t < 1.0)].mean())
    rep.check("bowed swell A2 (expr 0.15 -> 1 over 5 s): rise", round(rise_db, 1), rise_db >= 15.0, ">= 15 dB")
    k = lk[(t > 0.5) & (t < 5.8)]
    dip = float(np.max(np.maximum.accumulate(k) - k))
    rep.check("bowed swell: largest dip below the running max", round(dip, 2), dip <= 1.5, "<= 1.5 dB")
    # timbre follows the dynamic: one stroke as a crescendo and as its mirror, a diminuendo (same take, same bow),
    # compared at the same moments (a bow stroke changes colour along its length by itself, so a swell is not
    # compared with its own start)
    up = plain.render([N(45, 0.0, 6.0, 120, "sustain", expr=[[0.0, 0.15], [6.0, 1.0]])], seed=3)
    k_up = list(plain.last_takes)
    dn = plain.render([N(45, 0.0, 6.0, 120, "sustain", expr=[[0.0, 1.0], [6.0, 0.15]])], seed=3)
    same = k_up == list(plain.last_takes)
    f45 = midi_to_hz(45)
    early = upper_share_db(dn[int(0.6 * SR):], f45, t1=0.8, ratio=6.0) - upper_share_db(up[int(0.6 * SR):], f45, t1=0.8, ratio=6.0)
    late = upper_share_db(up[int(4.8 * SR):], f45, t1=0.8, ratio=6.0) - upper_share_db(dn[int(4.8 * SR):], f45, t1=0.8, ratio=6.0)
    rep.check("bowed swell: brighter where it is louder (upper-partial share, loud moment re soft moment of the same stroke)",
              f"{early:+.1f}/{late:+.1f}", same and early >= 1.5 and late >= 1.5, ">= +1.5 dB each",
              "at 0.6-1.4 s and at 4.8-5.6 s, crescendo vs its mirror" + ("" if same else " (NOT the same take)"))
    cl = [c for c in find_clicks(y) if 0.4 < c[0] < 5.95]
    rep.check("bowed swell: no clicks", len(cl), len(cl) == 0, "0", str(cl[:3]))
    soft = plain.render([N(45, 0.0, 3.0, 30, "sustain")], seed=1)
    loud = plain.render([N(45, 0.0, 3.0, 120, "sustain")], seed=1)
    dr = lufs_momentary_max(loud) - lufs_momentary_max(soft)
    rep.check("bowed dynamics vel 30 -> 120", round(dr, 1), dr >= 15.0, ">= 15 dB",
              f"upper-partial share {upper_share_db(soft[int(0.6 * SR):], midi_to_hz(45), 1.5):.1f} -> {upper_share_db(loud[int(0.6 * SR):], midi_to_hz(45), 1.5):.1f} dB")
    L = [lufs_momentary_max(plain.render([N(45, 0.0, 2.5, v, "sustain")], seed=1)) for v in VEL_STEPS]
    rep.check("bowed velocity steps A2: smallest loudness step", round(float(np.diff(L).min()), 2), np.diff(L).min() > 0.0, "> 0 dB",
              "LUFS " + " ".join(f"{x:.1f}" for x in L))
    rep.info("velocity -> loudness table sustain (bowed) A2", json.dumps([round(float(x), 1) for x in L]))
    # bow changes and slurs
    det = [N(45 + s, 0.8 * k, 0.8, 90, "sustain") for k, s in enumerate((0, 2, 3, 5))]
    inst.render(det, seed=2)
    bows = [by_key()[k].rr for k in inst.last_takes]
    rep.check("bowed: detached notes change the bow (1 = down, 2 = up)", str(bows), bows == [1, 2, 1, 2], "[1, 2, 1, 2]")
    slur = [N(45, 0.0, 0.8, 90, "sustain")] + [N(45 + s, 0.8 * (k + 1), 0.8, 90, "legato") for k, s in enumerate((2, 3, 5))]
    y = inst.render(slur, seed=2)
    bows = [by_key()[k].rr for k in inst.last_takes]
    rep.check("bowed: slurred notes keep the bow", str(bows), len(set(bows)) == 1, "one direction")
    bad = [c for c in find_clicks(y) if 0.3 < c[0] < 3.2]
    rep.check("bowed slur: no clicks at the junctions", len(bad), len(bad) == 0, "0", str(bad[:3]))
    lv = [env_db(y, t0 - 0.03, t0 + 0.05) - env_db(y, t0 - 0.3, t0 - 0.1) for t0 in (0.8, 1.6, 2.4)]
    rep.check("bowed slur: level at the junctions re the note before (worst)", round(float(min(lv)), 1), min(lv) >= -6.0, ">= -6 dB")
    yd = inst.render(det, seed=2)
    lvd = [env_db(yd, t0 - 0.02, t0 + 0.02) - env_db(yd, t0 - 0.3, t0 - 0.1) for t0 in (0.8, 1.6, 2.4)]
    rep.info("bowed bow change: level at the junctions re the note before (dB)", [round(float(v), 1) for v in lvd], "a bow change dips")
    inst.render([N(45, 0.0, 1.0, 90, "sustain", params={"bow": "up"}), N(47, 1.0, 1.0, 90, "sustain", params={"bow": "up"})], seed=2)
    bows = [by_key()[k].rr for k in inst.last_takes]
    rep.check("bowed: params.bow forces the direction", str(bows), bows == [2, 2], "[2, 2]")
    expect_error(rep, "params.bow = 'sideways' rejected", lambda: inst.render([N(45, 0, 1.0, 80, "sustain", params={"bow": "sideways"})]))
    # one line that changes from the bow to the fingers and back
    mix = [N(33, 0.0, 1.0, 90, "sustain"), N(33, 1.0, 0.5, 96, "pizzicato"), N(40, 1.5, 0.5, 96, "pizzicato"), N(45, 2.0, 1.5, 90, "sustain")]
    y = inst.render(mix, seed=2)
    bad = clicks_away(y, [1.0, 1.5], guard=0.02)
    bad = [c for c in bad if 0.3 < c[0] < 3.4]
    rep.check("bowed and plucked notes in one line: no clicks away from the plucks", len(bad), len(bad) == 0, "0", str(bad[:3]))
    r = release_report(plain.render([N(45, 0.0, 1.5, 100, "sustain")], seed=1), 1.5)
    rep.check("bowed release: 0.5 s after the bow stops", round(r["drop_0_5s_db"], 1), r["drop_0_5s_db"] >= 40.0, ">= 40 dB down")
    expect_error(rep, "bowed A0 rejected (below the bowed range)", lambda: inst.render([N(21, 0, 1.0, 80, "sustain")]))


def _run_one(i: str) -> dict:
    rep = Report(i)
    t0 = time.time()
    globals()["test_" + i](rep)
    return {"name": i, "failures": len(rep.failures), "seconds": round(time.time() - t0, 1), "rows": rep.rows}


def main(ids):
    t0 = time.time()
    if len(ids) > 1:                 # two processes (CONTRACT section 7 allows two)
        from multiprocessing import Pool
        with Pool(2) as pool:
            reports = pool.map(_run_one, sorted(ids, key=IDS.index), chunksize=1)
    else:
        reports = [_run_one(ids[0])]
    ok = True
    for r in reports:
        rep = Report(r["name"])
        rep.rows = r["rows"]
        rep.t0 = time.time() - r["seconds"]
        ok &= rep.finish(None, exit=False)
    total = sum(len(r["rows"]) for r in reports)
    fails = sum(r["failures"] for r in reports)
    print(f"\n== rhythm_bass: {total} rows, {fails} failures, {time.time() - t0:.1f}s")
    if set(ids) == set(IDS):
        (HERE / "test_results.json").write_text(json.dumps({"name": "rhythm_bass", "failures": fails, "seconds": round(time.time() - t0, 1),
                                                           "reports": reports}, indent=1, default=str), encoding="utf-8", newline="\n")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main(sys.argv[1:] or IDS)
