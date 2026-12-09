"""Tests for the folk folder: core.testkit.standard_battery on every id + the folder's own checks.

    python music/instruments/folk/test_folk.py                 # all seven ids
    python music/instruments/folk/test_folk.py kalimba balafon # some

Battery: kalimba, mbira and balafon are judged like struck instruments (reference `hit`); dan tranh, folk harp,
strumstick and the bowed psaltery on `sustain`.
Own checks, per id: pitch at EVERY semitone of every model / mallet, for every pitched articulation and both
round-robin sources, the
-20 LUFS reference and the spread across the range at every semitone, pitch at soft and loud velocities (other
recorded layers), the velocity ladder (loudness never steps down; measured without the per-stroke variation, which
is +-0.25 dB by design), timbre, repeated notes (another source, and the seeded variation on one source), ring /
damp / stop decays, clicks in phrases, limiter idle, peaks, rejections, speed, own tuning, the stereo image.
Plus: dan tranh vibrato, bends, twang and tremolo; psaltery bowing; balafon mallets and rolls.
Writes test_results.json (all reports, when all ids ran) and exits 1 on any failure.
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
from scipy import ndimage, signal

from core import SR
from core.analysis import (find_clicks, loudness_curve, lufs_momentary_max, measure_f0, peak_db, pitch_track_yin,
                           release_report, spectral_centroid, true_peak_db)
from core.events import NoteEvent
from core.instrument import PlayabilityError
from core.testkit import Report, standard_battery
from core.theory import midi_to_hz, midi_to_name

import instrument as folk
from folk_calibrate import stroke_cents
from folk_takes import pitch_cents

N = NoteEvent
IDS = ["kalimba", "mbira", "dan_tranh", "folk_harp", "psaltery", "strumstick", "balafon"]
CFG = {
    "kalimba": dict(ref="hit", pitched=["hit", "sustain", "staccato"], sustained=["hit", "sustain"]),
    "mbira": dict(ref="hit", pitched=["hit", "sustain", "staccato"], sustained=["hit", "sustain"]),
    "dan_tranh": dict(ref="sustain", pitched=["sustain", "staccato"], sustained=["sustain"]),
    "folk_harp": dict(ref="sustain", pitched=["sustain", "staccato"], sustained=["sustain"]),
    "psaltery": dict(ref="sustain", pitched=["sustain", "staccato", "pizzicato"], sustained=["sustain"]),
    "strumstick": dict(ref="sustain", pitched=["sustain", "staccato"], sustained=["sustain"]),
    "balafon": dict(ref="hit", pitched=["hit"], sustained=["hit"]),
}
LADDER = (8, 16, 24, 32, 40, 52, 64, 76, 88, 96, 104, 112, 120, 127)


# ------------------------------------------------------------------------------------------ measures
def window(art: str) -> tuple[float, float]:
    """The window core.testkit measures pitch in (struck / plucked-and-left: early; held: the body)."""
    return (0.03, 0.6) if art in ("hit", "staccato", "pizzicato") else (0.12, 2.0)


def cents_of(y, p, art) -> float:
    t0, t1 = window(art)
    return measure_f0(y, midi_to_hz(p), t0=t0, t1=min(t1, len(y) / SR))["cents"]


def upper_share_db(y, f0, t1=0.25):
    """Energy above 2.5 x f0 re the whole, first 0.25 s, dB (the shelf's band: brightness of the stroke)."""
    m = np.asarray(y[: int(t1 * SR)], dtype=np.float64).mean(axis=1)
    f, P = signal.welch(m, SR, nperseg=4096)
    return float(10 * np.log10(P[f >= 2.5 * f0].sum() / (P.sum() + 1e-30) + 1e-30))


def stroke_rate(y, t0, t1) -> float:
    """Strokes per second between t0 and t1: the strongest modulation of the envelope between 4 and 28 Hz.
    (The spectral-flux onset counter of mallets/test_mallets missed every other stroke on the dan tranh's low
    strings, 12 periods per stroke; the envelope's modulation spectrum reads 9.6-10.6 Hz there.)"""
    m = np.abs(signal.hilbert(np.asarray(y, dtype=np.float64).mean(axis=1)[int(t0 * SR):int(t1 * SR)]))
    env = signal.resample_poly(m, 1, 96)
    env = env - env.mean()
    F = np.abs(np.fft.rfft(env * np.hanning(len(env)), 1 << 14))
    fr = np.fft.rfftfreq(1 << 14, 96 / SR)
    ok = (fr > 4.0) & (fr < 28.0)
    return float(fr[ok][np.argmax(F[ok])])


def clicks_away_from_onsets(y, onsets, guard=0.014):
    return [(round(t, 3), round(ex, 1)) for (t, ex) in find_clicks(y) if min(abs(t - o) for o in onsets) > guard]


def rejected(inst, events) -> bool:
    try:
        inst.render(events)
        return False
    except PlayabilityError:
        return True


def variants(inst):
    """[(label, params, model)] for every model / mallet of the id; the default first."""
    if inst.VARIANTS:
        return [(v, {"mallet": v}, inst.DEFAULT_MODEL) for v in inst.VARIANTS]
    ms = [inst.DEFAULT_MODEL] + [m for m in inst.MODELS if m != inst.DEFAULT_MODEL]
    return [(m, ({"model": m} if len(ms) > 1 else {}), m) for m in ms]


# ------------------------------------------------------------------------------------------ shared checks
def check_pitch_and_level(rep, inst, cfg):
    ref = cfg["ref"]
    for vi, (label, prm, model) in enumerate(variants(inst)):
        rng = inst.model_ranges(model)
        for art in cfg["pitched"]:
            lo, hi = (int(v) for v in rng[art])
            ranks = (0, 1)
            worst, where, lv = 0.0, "", {}
            for p in range(lo, hi + 1):
                for rank in ranks:
                    y = inst.render([N(p, 0.0, 2.0, 96, art, params=dict(prm, rank=rank))], seed=9)
                    c = cents_of(y, p, art)
                    if abs(c) > abs(worst):
                        worst, where = c, f"{midi_to_name(p)} source {rank}"
                    if art == ref and rank == 0:
                        lv[p] = lufs_momentary_max(y)
            rep.check(f"pitch {label} {art}: every semitone {midi_to_name(lo)}-{midi_to_name(hi)}, {len(ranks)} source(s) (worst)",
                      round(worst, 2), abs(worst) <= 5.0, "|c|<=5", where)
            if lv:
                v = np.array(list(lv.values()))
                rep.check(f"loudness {label} {art} vel96 every semitone: spread", round(float(v.max() - v.min()), 2),
                          v.max() - v.min() <= 6.0, "<= 6 dB",
                          f"min {midi_to_name(min(lv, key=lv.get))} {v.min():.1f} / max {midi_to_name(max(lv, key=lv.get))} {v.max():.1f}")
                med = float(np.median(v))
                rep.check(f"reference level {label} {art} vel96 (median of all semitones)", round(med, 2), abs(med + 20.0) <= 1.5, "-20+-1.5 LUFS")
    # the other recorded layers: soft and loud strokes are in tune too
    lo, hi = (int(v) for v in inst.ranges[ref])
    for vel in (40, 122):
        cs = [(cents_of(inst.render([N(p, 0.0, 2.0, vel, ref)], seed=2), p, ref), p) for p in range(lo, hi + 1, 3)]
        c, p = max(cs, key=lambda cp: abs(cp[0]))
        rep.check(f"pitch {ref} vel{vel} every 3rd semitone (worst)", round(c, 2), abs(c) <= 5.0, "|c|<=5", midi_to_name(p))


def check_velocity(rep, inst_id, cfg, arts=None):
    """Loudness against velocity, measured without the per-stroke variation (humanize=False)."""
    flat = folk.INSTRUMENTS[inst_id](humanize=False)
    for art in (arts or [cfg["ref"]]):
        lo, hi = (int(v) for v in flat.ranges[art])
        mid = (lo + hi) // 2
        smallest, at = 99.0, ""
        for p in (lo + 2, mid, hi - 2):
            lv = [lufs_momentary_max(flat.render([N(p, 0.0, 2.0, v, art)], seed=3)) for v in LADDER]
            steps = np.diff(lv)
            if steps.min() < smallest:
                smallest, at = float(steps.min()), f"{midi_to_name(p)} vel {LADDER[int(np.argmin(steps))]}->{LADDER[int(np.argmin(steps)) + 1]}"
            if p == mid:
                rep.info(f"velocity ladder {art} {midi_to_name(p)} (LUFS M-max)", " | ".join(f"{v}: {x:.1f}" for v, x in zip(LADDER, lv)))
                pk = peak_db(flat.render([N(p, 0.0, 2.0, 127, art)], seed=3))
                rep.info(f"velocity 127 {art} {midi_to_name(p)}: peak dBFS", round(pk, 2))
        rep.check(f"velocity ladder {art}: loudness never steps down (smallest step, 3 pitches x {len(LADDER)} velocities)",
                  round(smallest, 2), smallest > 0.0, "> 0 dB", at)
        ys, yl = (flat.render([N(mid, 0.0, 2.0, v, art)], seed=3) for v in (30, 120))
        us, ul = upper_share_db(ys, midi_to_hz(mid)), upper_share_db(yl, midi_to_hz(mid))
        if flat.ARTS[art][1] != "bow":     # (where nearly all the energy is above 2.5 f0 already, the centroid shows it)
            cs, cl = spectral_centroid(ys[:12000]), spectral_centroid(yl[:12000])
            rep.check(f"timbre {art}: a harder stroke is brighter, vel30 -> vel120 ({midi_to_name(mid)}): upper-partial share", round(ul - us, 2),
                      ul - us >= 3.0 or cl >= 1.1 * cs, ">= +3 dB, or centroid x1.1", f"{us:.1f} -> {ul:.1f} dB; centroid {cs:.0f} -> {cl:.0f} Hz")


def check_repeats(rep, inst, cfg):
    art = cfg["ref"]
    if inst.ARTS[art][1] == "bow":
        art = "pizzicato"
    lo, hi = (int(v) for v in inst.ranges[art])
    p = (lo + hi) // 2

    def pair(params):
        y = inst.render([N(p, 0.0, 0.5, 96, art, params=dict(params)), N(p, 0.5, 0.5, 96, art, params=dict(params))], seed=1)
        a, b = y[: int(0.4 * SR)], y[int(0.5 * SR): int(0.9 * SR)]
        am, bm = a.mean(axis=1).astype(np.float64), b.mean(axis=1).astype(np.float64)
        rho = float(np.dot(am, bm) / np.sqrt(np.dot(am, am) * np.dot(bm, bm)))
        return rho, abs(lufs_momentary_max(a) - lufs_momentary_max(b))

    rho, dl = pair({})
    rep.check(f"repeated note {midi_to_name(p)}: the second stroke is another source (waveform corr)", round(rho, 3), rho < 0.98, "< 0.98")
    rep.check("repeated note: level of the two strokes", round(dl, 2), dl <= 1.5, "|dL| <= 1.5 dB")
    rho, dl = pair({"rank": 0})
    rep.check("repeated note on ONE source: the seeded variation (waveform corr)", round(rho, 4), rho < 0.999, "< 0.999",
              f"level difference {dl:.2f} dB")


def drop_after(y, t_off: float, dt: float = 0.3) -> float:
    """dB the level falls from the 50 ms before t_off to the 50 ms around t_off + dt (floor -120 dBFS)."""
    m = np.asarray(y, dtype=np.float64).mean(axis=1)

    def lvl(t):
        seg = m[max(0, int((t - 0.05) * SR)):int(t * SR)]
        return 10 * np.log10(np.mean(seg ** 2) + 1e-12) if len(seg) else -120.0

    return float(lvl(t_off) - lvl(t_off + dt + 0.025))


def check_decays(rep, inst, cfg):
    """Held 0.15 s, then: stopped (damp) against left to ring, 0.3 s after the note-off; and the stopped stroke.
    (0.15 s because the top tines of a kalimba ring for 0.2-0.3 s by themselves.)"""
    modes = {a: inst.ARTS[a][1] for a in inst.ranges}
    ring = next((a for a, m in modes.items() if m == "ring" and inst.ARTS[a][0] != "spic"), None)
    damp = next((a for a, m in modes.items() if m == "damp"), None)
    stop = next((a for a, m in modes.items() if m == "stop"), None)
    lo = max(int(inst.ranges[a][0]) for a in inst.ranges)
    hi = min(int(inst.ranges[a][1]) for a in inst.ranges)
    for p in (lo + 3, (lo + hi) // 2, hi - 3):
        nm = midi_to_name(p)
        if damp:
            yd = inst.render([N(p, 0.0, 0.15, 100, damp)], seed=7)
            dd = drop_after(yd, 0.15)
            rep.check(f"{damp} {nm}: stopped at note-off (drop 0.3 s after it)", round(dd, 1), dd >= 25, ">= 25 dB")
            let = ring or damp
            yr = inst.render([N(p, 0.0, 0.15, 100, let, params=({} if ring else {"ring": True}))], seed=7)
            # 0.1 s after the note-off as well: a top tine is gone by itself 0.3 s after it
            gain = max(drop_after(yd, 0.15, dt) - drop_after(yr, 0.15, dt) for dt in (0.1, 0.3))
            rep.check(f"{let}{'' if ring else ' params.ring'} {nm}: rings on (level over the damped note, 0.1 or 0.3 s after the same note-off)",
                      round(gain, 1), gain >= 10, ">= 10 dB", f"left to ring it has fallen {drop_after(yr, 0.15):.1f} dB after 0.3 s")
        if stop:
            y = inst.render([N(p, 0.0, 0.5, 100, stop)], seed=7)
            e = 20 * np.log10(np.abs(y).max(axis=1) + 1e-12)
            late = float(e[int(0.4 * SR):].max() - e.max())
            rep.check(f"{stop} {nm}: stopped right after the stroke (level after 0.4 s re peak)", round(late, 1), late <= -40, "<= -40 dB")


def check_common(rep, inst, cfg):
    ref = cfg["ref"]
    art = "pizzicato" if inst.ARTS[ref][1] == "bow" else ref
    lo, hi = (int(v) for v in inst.ranges[art])
    mid = (lo + hi) // 2
    poly = min(4, inst.max_polyphony)
    chord = [p for p in (mid - 5, mid, mid + 4, mid + 7) if lo <= p <= hi][:poly]
    # a phrase with repeated notes (re-plucks), a run and a chord: no clicks away from the onsets
    seq = [N(mid + 2, 0.2 + 0.125 * k, 0.12, 90, art) for k in range(6)]
    seq += [N(p, 1.2 + 0.3125 * k, 0.3, 80, art) for k, p in enumerate([mid, mid + 7, mid + 8, mid + 7, mid + 5, mid + 3, mid + 2, mid - 1, mid])
            if lo <= p <= hi]
    seq += [N(p, 4.5, 1.0, 95, art) for p in chord]
    y = inst.render(seq, seed=8)
    bad = clicks_away_from_onsets(y, [e.start for e in seq])
    rep.check("clicks away from onsets (repeats, run, chord)", len(bad), len(bad) == 0, "0", str(bad[:3]))
    inst.render([N(mid, 0, 1.5, 127, art)], seed=4)
    rep.check("limiter idle: single note vel127", round(inst.last_gr_db, 2), inst.last_gr_db == 0.0, "0 dB")
    inst.render([N(p, 0, 2.0, 96, art) for p in chord], seed=4)
    rep.info(f"limiter gain reduction: {len(chord)}-note chord vel96 (dB)", round(inst.last_gr_db, 2))
    worst = max(peak_db(inst.render([N(p, 0, 1.0, 127, art, params={"rank": r})], seed=s)) for p in (lo, mid, hi) for r in (0, 1) for s in (1, 2))
    rep.check("single note vel127, 3 pitches x 2 sources x 2 seeds: highest peak", round(worst, 2), worst <= -3.0, "<= -3 dBFS")
    rep.check(f"{inst.max_polyphony + 1} simultaneous notes rejected", rejected(inst, [N(lo + 2 * k, 0, 1.0, 80, art) for k in range(inst.max_polyphony + 1)]), True, "PlayabilityError")
    rep.check("unknown params.model rejected", rejected(inst, [N(mid, 0, 1.0, 80, art, params={"model": "nope"})]), True, "PlayabilityError")
    if not inst.VARIANTS:
        rep.check("params.mallet rejected (no mallets here)", rejected(inst, [N(mid, 0, 1.0, 80, art, params={"mallet": "hard"})]), True, "PlayabilityError")
    if not getattr(inst, "BEND", False):
        rep.check("params.bend rejected (the dan tranh's)", rejected(inst, [N(mid, 0, 1.0, 80, art, params={"bend": [[0, 0], [0.5, 1.0]]})]), True, "PlayabilityError")
    if not inst.OWN_TUNING:
        rep.check("params.tuning = own rejected (chromatic by construction)", rejected(inst, [N(mid, 0, 1.0, 80, art, params={"tuning": "own"})]), True, "PlayabilityError")
    # speed: 30 s of four-voice eighths at 96 bpm
    rng = np.random.default_rng(0)
    ev, t = [], 0.0
    while t < 30.0:
        for v in range(poly):
            ev.append(N(int(rng.integers(lo, hi + 1)), t + 0.001 * v, 0.28, 70 + 20 * rng.random(), art))
        t += 0.3125
    t0 = time.time()
    y = inst.render(ev, seed=1, strict=False)
    dt = time.time() - t0
    rep.check(f"render speed: 30 s of {poly}-voice eighths ({len(ev)} notes)", round(dt, 2), dt < 20.0, "< 20 s")
    rep.check("dense 30 s passage: peak / true peak", f"{peak_db(y):.2f}/{true_peak_db(y):.2f}", peak_db(y) < -1.0 and true_peak_db(y) < -0.5, "< -1 dBFS / -0.5 dBTP")
    # the image: centred and mono-safe
    y = inst.render([N(mid, 0.0, 1.0, 96, art)], seed=5)
    seg = y[: int(0.6 * SR)].astype(np.float64)
    rho = float(np.corrcoef(seg[:, 0], seg[:, 1])[0, 1])
    bal = float(10 * np.log10(np.mean(seg[:, 0] ** 2) / np.mean(seg[:, 1] ** 2)))
    rep.check(f"stereo image {midi_to_name(mid)}: L/R correlation", round(rho, 3), rho >= -0.05, ">= 0 (mono-safe)", f"L-R balance {bal:+.1f} dB")
    d = inst.describe()
    rep.check("describe(): ranges and polyphony", f"{len(d['ranges'])} articulations, polyphony {d['max_polyphony']}", bool(d["ranges"]) and d["max_polyphony"] >= 1, "")


def check_own_tuning(rep, inst):
    art = "hit"
    for model in inst.MODELS:
        tab = inst.own_tuning(model)
        worst, n = 0.0, 0
        for note, cents in tab.items():
            y = inst.render([N(note, 0.0, 1.0, 96, art, params={"model": model, "tuning": "own", "rank": 0})], seed=1)
            c = measure_f0(y, midi_to_hz(note), t0=0.03, t1=0.6, search_cents=120)["cents"]
            worst, n = max(worst, abs(c - cents)), n + 1
        vals = np.array(list(tab.values()))
        rep.check(f"own tuning {model}: {n} notes sound at the tine's measured pitch (worst error)", round(worst, 2), worst <= 5.0, "<= 5 cents",
                  f"tines {vals.min():+.0f}..{vals.max():+.0f} cents off equal temperament, mean {vals.mean():+.0f}")


def check_rolls(rep, inst, art, ends_ring: bool, hit: str, steady_db: float = 1.5):
    lo, hi = (int(v) for v in inst.ranges[art])
    for p in (lo + 2, (lo + hi) // 2, hi - 2):
        nm = midi_to_name(p)
        y = inst.render([N(p, 0.0, 6.0, 80, art)], seed=21)
        _, st = loudness_curve(y[int(1.0 * SR):int(5.5 * SR)], 1.0, 0.25)
        rep.check(f"{art} {nm} 6 s: steady (1 s loudness std)", round(float(np.std(st)), 2), np.std(st) <= steady_db, f"<= {steady_db} dB")
        nom = inst.roll_rate(p)
        rate = stroke_rate(y, 1.0, 5.0)
        rep.check(f"{art} {nm}: stroke rate (envelope modulation, Hz)", round(rate, 1), abs(rate / nom - 1) <= 0.15, f"{nom:.1f} +-15 %")
        if ends_ring:
            y = inst.render([N(p, 0.0, 2.0, 80, art)], seed=5)
            c = measure_f0(y, midi_to_hz(p), 2.02, 2.25)["cents"]
            rep.check(f"{art} {nm}: ring-out pitch", round(c, 2), abs(c) <= 5.0, "|c|<=5")
    if not ends_ring:      # strings: every stroke on its own, 12 ms after it lands to 4 ms before the next
        flat = folk.INSTRUMENTS[inst.id](humanize=False)
        for vel in (60, 96, 120):
            cs = [(stroke_cents(flat, p, art, {}, vel=vel), p) for p in range(lo, hi + 1, 3)]
            c, p = max(cs, key=lambda cp: abs(cp[0]))
            rep.check(f"{art} vel{vel}: pitch of the strokes, every 3rd semitone (worst)", round(c, 2), abs(c) <= 5.0, "|c|<=5", midi_to_name(p))
    worst = 0.0
    for p in range(lo, hi + 1, 4):
        lr = lufs_momentary_max(inst.render([N(p, 0.0, 2.0, 96, art)], seed=2))
        lh = lufs_momentary_max(inst.render([N(p, 0.0, 2.0, 96, hit)], seed=2))
        worst = max(worst, abs(lr - lh))
    rep.check(f"{art} vs {hit} loudness at vel96, every 4th semitone (worst |dL|)", round(worst, 2), worst <= 2.5, "<= 2.5 dB")
    p = (lo + hi) // 2
    y = inst.render([N(p, 0.0, 6.0, 120, art, expr=[[0.0, 0.15], [6.0, 1.0]])], seed=3)
    t, lk = loudness_curve(y, 0.5, 0.25)
    k = lk[(t > 0.4) & (t < 5.8)]
    rep.check(f"crescendo {art} (expr 0.15 -> 1): rise", round(float(k[-3:].mean() - k[:3].mean()), 1), k[-3:].mean() - k[:3].mean() >= 12.0, ">= 12 dB")
    drops = float(np.max(np.maximum.accumulate(k) - k))
    rep.check(f"crescendo {art}: largest dip below the running max", round(drops, 2), drops <= 2.0, "<= 2 dB")
    r = stroke_rate(inst.render([N(p, 0.0, 4.0, 80, art, params={"rate": 16.0})], seed=4), 0.5, 3.5)
    rep.check(f"{art} params.rate = 16: stroke rate (Hz)", round(r, 1), abs(r / 16.0 - 1) <= 0.15, "16 +-15 %")
    e = [N(p, 0.0, 3.0, 100, art, expr=[[0, 0.5], [3, 1.0]])]
    rep.check(f"{art} deterministic (same seed)", bool(np.array_equal(inst.render(e, seed=7), inst.render(e, seed=7))), True)


# ------------------------------------------------------------------------------------------ instruments
def generic(rep, inst_id, skip=()):
    cfg = CFG[inst_id]
    inst = folk.INSTRUMENTS[inst_id]()
    standard_battery(rep, inst, pitched=cfg["pitched"], sustained=cfg["sustained"], reference_art=cfg["ref"], skip=skip)
    check_pitch_and_level(rep, inst, cfg)
    check_velocity(rep, inst_id, cfg)
    check_repeats(rep, inst, cfg)
    check_decays(rep, inst, cfg)
    check_common(rep, inst, cfg)
    return inst, cfg


def test_kalimba(rep):
    inst, _ = generic(rep, "kalimba")
    check_own_tuning(rep, inst)
    rep.check("a note outside the Tanzanian model's range rejected", rejected(inst, [N(95, 0, 1.0, 80, "hit", params={"model": "tanzania"})]), True, "PlayabilityError")
    y = inst.render([N(45, 0, 1.0, 80, "hit", params={"model": "tanzania"})], seed=1)
    rep.check("a bass note of the Tanzanian model (A2, under the default model's range) plays", round(lufs_momentary_max(y), 1), lufs_momentary_max(y) > -40, "> -40 LUFS")


def test_mbira(rep):
    inst, _ = generic(rep, "mbira")
    check_own_tuning(rep, inst)


def test_dan_tranh(rep):
    inst, cfg = generic(rep, "dan_tranh")
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    # vibrato: rate, depth and the mean pitch (YIN track)
    for p in (52, 64, 76):
        for depth in (None, 120.0):
            ev = [N(p, 0.0, 2.5, 90, "vibrato", params=({} if depth is None else {"vibrato": depth}))]
            y = inst.render(ev, seed=2)
            fs, _ = pitch_track_yin(y, midi_to_hz(p), 0.4, 2.2, search_cents=200, hop=0.005)
            c = 1200 * np.log2(fs / midi_to_hz(p))
            pp = float(np.percentile(c, 97) - np.percentile(c, 3))
            F = np.abs(np.fft.rfft((c - c.mean()) * np.hanning(len(c)), 8192))
            fr = np.fft.rfftfreq(8192, 0.005)
            rate = float(fr[(fr > 2) & (fr < 14)][np.argmax(F[(fr > 2) & (fr < 14)])])
            want = 60.0 if depth is None else depth
            tag = f"vibrato {midi_to_name(p)}" + ("" if depth is None else " params.vibrato=120")
            rep.check(f"{tag}: depth peak to peak", round(pp, 1), abs(pp / want - 1) <= 0.25, f"{want:.0f} cents +-25 %")
            rep.check(f"{tag}: rate", round(rate, 2), abs(rate - 6.8) <= 0.5, "6.8 +-0.5 Hz")
            rep.check(f"{tag}: mean pitch", round(float(c.mean()), 2), abs(c.mean()) <= 5.0, "|c|<=5")
    # bend: the string is pressed up a whole tone, then released
    for p in (50, 66, 80):
        y = inst.render([N(p, 0.0, 2.6, 90, "sustain", params={"bend": [[0.0, 0.0], [0.25, 0.0], [0.6, 2.0], [1.4, 2.0], [1.8, 0.0]]})], seed=2)
        m = y.mean(axis=1).astype(np.float64)
        up = pitch_cents(m, 0.75, 1.35, midi_to_hz(p + 2), 4, 60.0)
        back = pitch_cents(m, 1.95, 2.5, midi_to_hz(p), 4, 60.0)
        rep.check(f"bend {midi_to_name(p)} +2 semitones: pitch while pressed", round(up, 2), abs(up) <= 6.0, "|c|<=6 at +200")
        rep.check(f"bend {midi_to_name(p)}: pitch after the release", round(back, 2), abs(back) <= 6.0, "|c|<=6")
    rep.check("bend of +5 semitones rejected", rejected(inst, [N(60, 0, 1.0, 80, "sustain", params={"bend": [[0, 0], [0.5, 5.0]]})]), True, "PlayabilityError")
    # twang: the pluck's own glide, bounded by default, whole with params.twang = 1
    p, t0, t1 = 59, 0.02, 0.09
    f = midi_to_hz(p)
    tw = {w: pitch_cents(inst.render([N(p, 0.0, 1.5, 124, "sustain", params=({} if w is None else {"twang": w}))], seed=3).mean(axis=1).astype(np.float64), t0, t1, f, 4, 250.0)
          for w in (0.0, None, 1.0)}
    rep.check("twang B3 vel124, first 20-90 ms: off / default / whole (cents)", " / ".join(f"{tw[w]:+.1f}" for w in (0.0, None, 1.0)),
              abs(tw[0.0]) <= 6.0 and tw[0.0] - 1.0 <= tw[None] <= tw[0.0] + 11.0 and tw[1.0] >= tw[None] + 15.0,
              "|off|<=6, default <= off + 11 (bounded at 10), whole >= default + 15")
    check_rolls(rep, inst, "tremolo", ends_ring=False, hit="sustain")


def test_folk_harp(rep):
    inst, _ = generic(rep, "folk_harp")
    t60 = {}
    for p in (38, 62, 90):
        r = release_report(inst.render([N(p, 0.0, 0.2, 96, "sustain", params={"ring": True})], seed=5), 0.2)
        t60[p] = r["t60_s"] or 99.0
    rep.check("let ring: the bass rings longer than the top (T60 D2 > D4 > F#6)", " / ".join(f"{t60[p]:.2f}" for p in t60),
              t60[38] > t60[62] > t60[90], "decreasing")


def test_psaltery(rep):
    # the battery's DC check plays three bowed notes at once (two bows at most): done here with two
    inst, cfg = generic(rep, "psaltery", skip=("dc",))
    y = inst.render([N(74, 0.0, 0.8, 100, "sustain"), N(81, 0.3, 0.8, 100, "sustain")], seed=5)
    dc = float(np.max(np.abs(y.astype(np.float64).mean(axis=0))))
    rep.check("DC offset (two bowed notes)", dc, dc < 1e-3, "< 1e-3 (-60 dBFS)")
    y = inst.render([N(p, 0.0, 2.0, 127, "sustain") for p in (74, 81)] + [N(p, 0.0, 2.0, 127, "pizzicato") for p in (69, 77)]
                    + [N(p, 2.5 + 0.2 * k, 0.15, 127, "pizzicato") for k, p in enumerate((69, 74, 77, 81, 86, 90))], seed=4)
    rep.check("peak ff: two bows + two plucked + stabs (peak / true peak)", f"{peak_db(y):.2f}/{true_peak_db(y):.2f}",
              peak_db(y) < -1.0 and true_peak_db(y) < -0.5, "< -1 dBFS / -0.5 dBTP")
    check_velocity(rep, "psaltery", cfg, arts=["pizzicato", "staccato"])
    for p in (70, 80, 90):
        nm = midi_to_name(p)
        y = inst.render([N(p, 0.0, 8.0, 90, "sustain")], seed=3)
        _, st = loudness_curve(y[int(1.5 * SR):int(7.5 * SR)], 1.0, 0.25)
        rep.check(f"bowed {nm} 8 s: steady (1 s loudness std)", round(float(np.std(st)), 2), np.std(st) <= 1.5, "<= 1.5 dB")
        cl = [c for c in find_clicks(y) if 0.4 < c[0] < 8.0]
        rep.check(f"bowed {nm} 8 s: no clicks (loop seams)", len(cl), len(cl) == 0, "0", str(cl[:3]))
        r = release_report(inst.render([N(p, 0.0, 2.0, 96, "sustain")], seed=3), 2.0)
        rep.check(f"bowed {nm}: the string rings on when the bow leaves (drop after 0.5 s)", round(r["drop_0_5s_db"], 1),
                  4.0 <= r["drop_0_5s_db"] <= 25.0, "4..25 dB")
    y = inst.render([N(80, 0.0, 6.0, 120, "sustain", expr=[[0, 0.1], [5.0, 1.0], [6.0, 1.0]])], seed=3)
    t, lk = loudness_curve(y, 0.5, 0.25)
    rise_db = float(lk[(t > 4.6) & (t < 5.6)].mean() - lk[(t > 1.0) & (t < 1.6)].mean())
    rep.check("bowed swell (expr 0.1 -> 1): rise between 1.3 s and 5.1 s", round(rise_db, 1), rise_db >= 10.0, ">= 10 dB")
    rep.check("3 bowed notes at once rejected (two bows)", rejected(inst, [N(72 + 4 * k, 0, 2.0, 80, "sustain") for k in range(3)]), True, "PlayabilityError")


def test_strumstick(rep):
    generic(rep, "strumstick")


def test_balafon(rep):
    inst, cfg = generic(rep, "balafon")
    p = 75
    cs = {m: spectral_centroid(inst.render([N(p, 0.0, 1.0, 96, "hit", params={"mallet": m, "rank": 0})], seed=3)[:12000]) for m in ("hard", "trad", "soft")}
    rep.check(f"mallet hardness = brightness (hard > trad > soft) at {midi_to_name(p)}: centroid Hz", " / ".join(f"{cs[m]:.0f}" for m in cs),
              cs["hard"] > cs["trad"] > cs["soft"], "decreasing")
    rep.check("unknown params.mallet rejected", rejected(inst, [N(p, 0, 1.0, 80, "hit", params={"mallet": "brushes"})]), True, "PlayabilityError")
    r = release_report(inst.render([N(p, 0.0, 0.1, 96, "hit")], seed=5), 0.05)
    rep.check("hit D#5: a short wooden note (T60)", r["t60_s"], (r["t60_s"] or 99) <= 1.2, "<= 1.2 s")
    check_rolls(rep, inst, "roll", ends_ring=True, hit="hit", steady_db=1.0)


def run_one(inst_id: str) -> dict:
    rep = Report(inst_id)
    globals()["test_" + inst_id](rep)
    return {"name": inst_id, "failures": len(rep.failures), "seconds": round(time.time() - rep.t0, 1), "rows": rep.rows}


def main(ids):
    """Two worker processes (CONTRACT 7: at most 2), the longest ids first."""
    from concurrent.futures import ProcessPoolExecutor
    t0 = time.time()
    order = sorted(ids, key=lambda i: ["mbira", "kalimba", "folk_harp", "dan_tranh", "psaltery", "strumstick", "balafon"].index(i))
    if len(order) > 1:
        with ProcessPoolExecutor(max_workers=2) as ex:
            done = dict(zip(order, ex.map(run_one, order)))
    else:
        done = {order[0]: run_one(order[0])}
    reports = [done[i] for i in ids]
    for r in reports:
        rep = Report(r["name"])
        rep.rows, rep.t0 = r["rows"], time.time() - r["seconds"]
        rep.finish(None, exit=False)
    total = sum(len(r["rows"]) for r in reports)
    fails = sum(r["failures"] for r in reports)
    print(f"\n== folk: {total} rows, {fails} failures, {time.time() - t0:.1f}s")
    if set(ids) == set(IDS):
        (HERE / "test_results.json").write_text(json.dumps({"name": "folk", "failures": fails, "seconds": round(time.time() - t0, 1),
                                                           "reports": reports}, indent=1, default=str), encoding="utf-8", newline="\n")
    sys.exit(0 if fails == 0 else 1)


if __name__ == "__main__":
    main(sys.argv[1:] or IDS)
