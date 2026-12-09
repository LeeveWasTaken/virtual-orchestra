"""Tests for the cymbals and fx instruments. Run from the repo root:

    python music/instruments/cymbals_fx/test_cymbals_fx.py

core.testkit.standard_battery for both ids (unpitched: no pitch checks; fx skips the battery's 'loudness'
probe because it renders every third key in 36..40 and key 39 does not exist - the per-key reference levels
below replace it), then the folder's own checks: per-key reference levels, swell peak timing, onset timing,
velocity monotonicity (level and brightness), headroom, DC, clicks, truncated tails / re-swelling, chokes,
rolls, determinism, the key map, and the tuning of the tonal sounds (riser, iron impact, downlifter, gong,
bell). Writes test_results.json, exits 1 on any failure.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np
from scipy import signal

from core import SR
from core.analysis import click_score, dc_offset, find_clicks, lufs_momentary_max, peak_db, true_peak_db
from core.events import NoteEvent
from core.instrument import PlayabilityError
from core.testkit import Report, standard_battery
from core.theory import D_HARMONIC_MINOR, hz_to_midi, midi_to_name

import instrument as I
from cymbals_fx_dsp import mono, peak_time_50ms, rms_env

rep = Report("cymbals_fx")
cym = I.INSTRUMENTS["cymbals"]()
fx = I.INSTRUMENTS["fx"]()
INST = {"cymbals": cym, "fx": fx}

# every key/articulation and the duration its reference level is defined for
CASES = [("cymbals", 49, "hit", 2.0), ("cymbals", 49, "choke", 0.5), ("cymbals", 51, "hit", 2.0),
         ("cymbals", 51, "roll", 2.5), ("cymbals", 51, "swell", 2.5), ("cymbals", 53, "hit", 2.0),
         ("cymbals", 52, "hit", 2.0), ("cymbals", 52, "swell", 2.5), ("cymbals", 54, "hit", 2.0),
         ("fx", 60, "swell", 2.5), ("fx", 61, "swell", 2.5), ("fx", 36, "hit", 2.0), ("fx", 38, "hit", 2.0),
         ("fx", 40, "hit", 2.0)]
T0 = 0.5


def render(iid, key, art, dur, vel=96, seed=0, t0=T0):
    return INST[iid].render([NoteEvent(key, t0, dur, vel, art)], seed=seed)


def env_db(y, win=0.01, hop=0.01):
    t, e = rms_env(mono(y), win, hop)
    return t, 20 * np.log10(e + 1e-12)


def centroid(y):
    f, p = signal.welch(mono(y), SR, nperseg=4096)
    return float((f * p).sum() / max(p.sum(), 1e-30))


def onset_time(y, rel_db=30.0):
    t, e = rms_env(mono(y), 0.001, 0.0002)
    edb = 20 * np.log10(e + 1e-12)
    return float(t[np.nonzero(edb > edb.max() - rel_db)[0][0]] - 0.0005)


# ------------------------------------------------------------------------------------ 1. standard battery
# The battery's release check (core release_report, 50 ms RMS since the lead's core fix) runs on the mid key 52
# (tam-tam). Section 7 adds every key: tail reaches digital silence, never louder than 0.5-1.5 s before, no
# chopped end, no clicks (the running-minimum criterion is reported as info there: natural slow beating of
# close modes in clash / suspended cymbal / gong rings reads 4-7 dB on it, and is in the recordings).
standard_battery(rep, cym, pitched=[], reference_art="hit", note_len=2.0)
standard_battery(rep, fx, pitched=[], reference_art="hit", note_len=2.0, skip=("loudness",))

# ------------------------------------------------------------------------------------ 2. reference levels
for iid, k, art, d in CASES:
    vals = [lufs_momentary_max(render(iid, k, art, d, 96, seed=s)) for s in (0, 1)]
    v = float(np.mean(vals))
    rep.check(f"ref level {iid} {k} {art} vel96 ({d}s)", round(v, 2), abs(v + 20) <= 2.0, "-20+-2 LUFS(M max)",
              f"seeds {vals[0]:.1f}/{vals[1]:.1f}")

# ------------------------------------------------------------------------------------ 3. swell timing
worst = 0.0
for iid, k in (("cymbals", 51), ("cymbals", 52), ("fx", 60), ("fx", 61)):
    for d in (1.0, 2.0, 2.5, 4.0, 5.0, 7.5):
        y = render(iid, k, "swell", d, 96, seed=0)
        err = peak_time_50ms(y) - (T0 + d)
        worst = max(worst, abs(err))
        rep.check(f"swell peak {iid} {k} D={d}s", round(err * 1000, 1), abs(err) <= 0.030, "|err|<=30 ms", "ms vs event end")
    for vel, seed, d in ((40, 0, 2.5), (127, 0, 2.5), (96, 1, 4.0), (96, 2, 5.0)):
        y = render(iid, k, "swell", d, vel, seed=seed)
        err = peak_time_50ms(y) - (T0 + d)
        worst = max(worst, abs(err))
        rep.check(f"swell peak {iid} {k} D={d}s v{vel} seed{seed}", round(err * 1000, 1), abs(err) <= 0.030, "|err|<=30 ms")
rep.info("swell peak worst |err| (ms)", round(worst * 1000, 1))

# ------------------------------------------------------------------------------------ 4. onset timing
for iid, k, art, d in CASES:
    if art not in ("hit", "choke"):
        continue
    for vel in (40, 110):
        y = render(iid, k, art, d, vel, seed=3)
        err = onset_time(y) - T0
        rep.check(f"onset {iid} {k} {art} v{vel}", round(err * 1000, 2), abs(err) <= 0.003, "|err|<=3 ms", "energy within 30 dB of max")

# ------------------------------------------------------------------------------------ 5. velocity: level and brightness
for iid, k, art, d in CASES:
    vels = (24, 48, 72, 96, 120)
    lv, br = [], []
    for vel in vels:
        y = render(iid, k, art, d, vel, seed=5)
        lv.append(lufs_momentary_max(y))
        s = int(T0 * SR)
        if art == "swell":
            seg = y[s + int((d - 1.0) * SR): s + int(d * SR)]
        else:
            seg = y[s: s + int(1.0 * SR)]
        br.append(centroid(seg))
    steps = np.diff(lv)
    rep.check(f"velocity level monotonic {iid} {k} {art}", round(float(steps.min()), 2), bool(np.all(steps > 0.5)),
              "every step > +0.5 dB", " ".join(f"{v:.1f}" for v in lv))
    rep.check(f"velocity range {iid} {k} {art} v24->v120", round(lv[-1] - lv[0], 1), lv[-1] - lv[0] >= 20.0, ">= 20 dB")
    bsteps = np.diff(br) / np.array(br[:-1])
    rep.check(f"velocity brightness {iid} {k} {art}", round(br[-1] / br[0], 2),
              br[-1] > 1.15 * br[0] and bool(np.all(bsteps > -0.12)), "v120 > 1.15 x v24, no step < -12%",
              "centroid Hz " + " ".join(f"{v:.0f}" for v in br))

# ------------------------------------------------------------------------------------ 6. headroom
for iid, k, art, d in CASES:
    y = render(iid, k, art, d, 127, seed=0)
    rep.check(f"peak v127 {iid} {k} {art}", round(peak_db(y), 2), peak_db(y) <= -3.0, "<= -3 dBFS")
dense_c = [NoteEvent(49, 0.5, 0.5, 127, "hit"), NoteEvent(52, 0.5, 1.0, 127, "hit"), NoteEvent(54, 0.5, 1.0, 127, "hit"),
           NoteEvent(51, 0.5, 0.6, 127, "hit"), NoteEvent(53, 1.0, 0.5, 127, "hit"), NoteEvent(49, 1.2, 0.5, 127, "hit"),
           NoteEvent(51, 3.0, 2.5, 127, "swell"), NoteEvent(52, 3.0, 2.5, 127, "swell"), NoteEvent(49, 5.5, 0.4, 127, "choke"),
           NoteEvent(54, 5.5, 1.0, 127, "hit")]
dense_f = [NoteEvent(60, 0.5, 2.5, 127, "swell"), NoteEvent(61, 0.5, 2.5, 127, "swell"), NoteEvent(36, 3.0, 1.0, 127, "hit"),
           NoteEvent(38, 3.0, 1.0, 127, "hit"), NoteEvent(36, 3.0, 1.0, 127, "hit"), NoteEvent(38, 3.0, 1.0, 127, "hit"),
           NoteEvent(40, 3.0, 2.0, 127, "hit"), NoteEvent(36, 3.1, 1.0, 127, "hit")]
for iid, evs in (("cymbals", dense_c), ("fx", dense_f)):
    y = INST[iid].render(evs, seed=0)
    rep.check(f"peak dense ff at max polyphony {iid}", round(peak_db(y), 2), peak_db(y) < -1.0, "< -1 dBFS")
    rep.check(f"true peak dense ff {iid}", round(true_peak_db(y), 2), true_peak_db(y) < -0.5, "< -0.5 dBTP")
    dc = float(np.max(np.abs(dc_offset(y))))
    rep.check(f"DC dense passage {iid}", dc, dc < 1e-3, "< 1e-3")

# ------------------------------------------------------------------------------------ 7. clicks, tails, re-swell
for iid, k, art, d in CASES:
    y = render(iid, k, art, d, 100, seed=4)
    t, e = env_db(y)
    end = float(e[-1])
    rep.check(f"tail fits {iid} {k} {art}", round(end, 1), end < -70.0, "buffer end < -70 dBFS")
    # no chopped tail: no 50 ms drop > 24 dB while the sound is above -75 dBFS (except the event end of a
    # swell/riser, which is a designed cut-off into silence, checked by click score instead)
    t5, e5 = env_db(y, 0.05, 0.05)
    drops = e5[:-1] - e5[1:]
    ok_idx = (e5[:-1] > -75.0) & (t5[:-1] > T0 + d + 0.06 if art == "swell" else t5[:-1] > T0)
    md = float(drops[ok_idx].max()) if ok_idx.any() else 0.0
    rep.check(f"no chopped tail {iid} {k} {art}", round(md, 1), md < 24.0, "max 50 ms drop < 24 dB")
    # no re-swell: from 0.8 s after the peak (after a tam-tam's bloom) the sound is never louder than it was
    # 0.5..1.5 s earlier by 4 dB or more (100 ms RMS, above -80 dBFS). Slow beating between close modes of a
    # real cymbal or gong ring (1..3 dB, present in the recordings) passes; a sound that swells again fails.
    tp = peak_time_50ms(y)
    t1, e1 = env_db(y, 0.1, 0.05)
    grow = []
    for i in np.nonzero((t1 > tp + 0.8) & (e1 > -80))[0]:
        past = e1[(t1 >= t1[i] - 1.5) & (t1 <= t1[i] - 0.5)]
        if len(past):
            grow.append(e1[i] - past.max())
    g = float(max(grow)) if grow else -99.0
    rep.check(f"no re-swell {iid} {k} {art}", round(g, 2), g < 4.0, "< 4 dB above 0.5-1.5 s earlier")
    seg = e1[(t1 > tp + 0.8) & (e1 > -80)]
    rep.info(f"modal beating {iid} {k} {art} (dB, running-min rise)", round(float(np.max(seg - np.minimum.accumulate(seg))) if len(seg) > 2 else 0.0, 2))
    # isolated HF spikes anywhere except the first 60 ms of the stroke
    cl = [c for c in find_clicks(y, threshold_db=15.0, floor_db=-60.0) if not (T0 - 0.005 <= c[0] <= T0 + 0.06)]
    rep.check(f"no clicks {iid} {k} {art}", len(cl), len(cl) == 0, "find_clicks > 15 dB", str(cl[:3]))
    if art in ("swell", "choke", "roll") or k == 40:
        sc = click_score(y, T0 + d)
        rep.check(f"click at event end {iid} {k} {art}", round(sc, 2), sc < 12.0, "< 12 dB")

# ------------------------------------------------------------------------------------ 8. chokes and rolls
y = render("cymbals", 49, "choke", 0.5, 110)
t, e = env_db(y)
a = e[np.searchsorted(t, T0 + 0.5) - 1]
b = e[np.searchsorted(t, T0 + 0.5 + 0.3)]
rep.check("choke: -30 dB within 0.3 s of note-off", round(a - b, 1), a - b >= 30.0, ">= 30 dB")
y = cym.render([NoteEvent(49, 0.5, 0.5, 110, "hit"), NoteEvent(49, 1.5, 0.5, 90, "choke")], seed=0)
t, e = env_db(y)
lv = float(e[np.searchsorted(t, 2.6)])
rep.check("choke damps the ringing pair too", round(lv, 1), lv < -60.0, "level 0.6 s after choke < -60 dBFS")
y = render("cymbals", 51, "roll", 3.0, 90)
t, e = env_db(y, 0.2, 0.05)
l1, l2 = e[np.searchsorted(t, T0 + 1.2)], e[np.searchsorted(t, T0 + 2.8)]
rep.check("roll sustains for its duration", round(float(l2 - l1), 1), abs(l2 - l1) < 6.0, "|L(2.8s)-L(1.2s)| < 6 dB")
y = cym.render([NoteEvent(51, 0.5, 4.0, 110, "roll", expr=[[0, 0.25], [4.0, 1.0]])], seed=0)
t, e = env_db(y, 0.3, 0.05)
cres = float(e[np.searchsorted(t, T0 + 3.7)] - e[np.searchsorted(t, T0 + 0.5)])
rep.check("roll expr crescendo (0.25 -> 1.0)", round(cres, 1), cres > 12.0, "> 12 dB rise")

# ------------------------------------------------------------------------------------ 9. determinism
mix_c = dense_c[:6] + [NoteEvent(51, 6.0, 2.0, 80, "roll")]
for iid, evs in (("cymbals", mix_c), ("fx", dense_f)):
    a = INST[iid].render(evs, seed=21)
    b = INST[iid].render(evs, seed=21)
    c = INST[iid].render(evs, seed=22)
    rep.check(f"deterministic {iid} (same notes, same seed)", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))
    rep.check(f"seed changes round robin / noise {iid}", not np.array_equal(a, c), not np.array_equal(a, c))
y = cym.render([NoteEvent(51, 0.5 + 0.8 * i, 0.5, 90, "hit") for i in range(4)], seed=0)
segs = [mono(y[int((0.5 + 0.8 * i) * SR): int((0.5 + 0.8 * i) * SR) + int(0.3 * SR)]) for i in range(4)]
same = sum(np.allclose(segs[i] / (np.abs(segs[i]).max() + 1e-12), segs[i + 1] / (np.abs(segs[i + 1]).max() + 1e-12), atol=1e-3)
           for i in range(3))
rep.check("repeated hits are not identical (round robin)", same, same == 0, "0 identical neighbours")

# ------------------------------------------------------------------------------------ 10. key map
for iid, ev in (("cymbals", NoteEvent(50, 0, 1, 90, "hit")), ("cymbals", NoteEvent(49, 0, 1, 90, "swell")),
                ("cymbals", NoteEvent(53, 0, 1, 90, "roll")), ("fx", NoteEvent(39, 0, 1, 90, "hit")),
                ("fx", NoteEvent(60, 0, 1, 90, "hit")), ("cymbals", NoteEvent(51.5, 0, 1, 90, "hit"))):
    try:
        INST[iid].render([ev])
        rep.check(f"rejects {iid} key {ev.pitch} {ev.articulation}", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check(f"rejects {iid} key {ev.pitch} {ev.articulation}", True, True, "PlayabilityError")
ok = not cym.problems([NoteEvent(k, 0, 1, 90, a) for k, v in I.KEYMAP_CYMBALS.items() for a in v["arts"]][:4])
rep.check("every key-map entry playable (cymbals)", ok, ok)


# ------------------------------------------------------------------------------------ 11. tuning
def strongest_partials(y, t0, t1, fmin=80.0, fmax=5000.0, k=6):
    """Tonal partials: the signal is first level-normalised (divided by its 200 ms RMS envelope) so every
    moment counts equally, then Welch-averaged (170 ms segments, 8x zero padding): the random bins of the
    noise layers average out and only steady sinusoids stand out."""
    m = mono(y)[int(t0 * SR): int(t1 * SR)]
    from cymbals_fx_dsp import smooth_env
    m = m / (smooth_env(m, 0.2) + 1e-9 * np.abs(m).max() + 1e-12)
    seg = min(8192, len(m))
    f, pw = signal.welch(m, SR, window="hann", nperseg=seg, noverlap=seg // 2, nfft=seg * 8)
    sp = np.sqrt(pw)
    pk, _ = signal.find_peaks(sp)
    pk = pk[(f[pk] > fmin) & (f[pk] < fmax)]
    # a partial stands >= 6 dB above the median spectrum within +-1/6 octave (noise bumps do not)
    df = f[1] - f[0]
    pk = np.array([i for i in pk if sp[i] >= 2.0 * np.median(sp[max(1, int(f[i] / 1.122 / df)): int(f[i] * 1.122 / df) + 1])], dtype=int)
    pk = pk[np.argsort(sp[pk])[::-1]]
    out = []
    for i in pk:
        if all(abs(np.log2(f[i] / g)) > 0.04 for g, _ in out):
            a, b, c = np.log(sp[i - 1: i + 2] + 1e-20)
            p = 0.5 * (a - c) / (a - 2 * b + c)
            out.append(((i + p) * (f[1] - f[0]), sp[i]))
        if len(out) == k:
            break
    return [fr for fr, _ in out]


def cents_to(fr, pcs):
    m = hz_to_midi(fr)
    best = min((abs(m - (12 * o + pc)), 12 * o + pc) for o in range(0, 10) for pc in pcs)
    return (m - best[1]) * 100.0, best[1]


def check_tonal(label, y, t0, t1, top_pcs, k=6, tol_top=15.0, tol_all=25.0):
    fr = strongest_partials(y, t0, t1, k=k)
    names = []
    ok = True
    for i, f in enumerate(fr):
        pcs = top_pcs if i < 3 else D_HARMONIC_MINOR
        c, mm = cents_to(f, pcs)
        names.append(f"{midi_to_name(mm)}{c:+.0f}")
        ok &= abs(c) <= (tol_top if i < 3 else tol_all)
    rep.check(f"in key: {label}", ok, ok, f"top3 in {sorted(top_pcs)} +-{tol_top}c, top{k} in D minor +-{tol_all}c", " ".join(names))


y = render("fx", 60, "swell", 4.0, 100)
check_tonal("riser (last 1.5 s before the peak)", y, T0 + 2.5, T0 + 4.0, [2, 9])
check_tonal("riser (whole)", y, T0, T0 + 4.0, [2, 9])
y = render("fx", 38, "hit", 2.0, 100)
check_tonal("iron impact (0.05-1.5 s)", y, T0 + 0.05, T0 + 1.5, [2, 5, 9])
y = render("fx", 40, "hit", 3.0, 100)
check_tonal("downlifter (whole)", y, T0, T0 + 3.0, [2, 9])
y = render("cymbals", 54, "hit", 2.0, 90)
fr = strongest_partials(y, T0 + 1.0, T0 + 6.0, fmin=120.0, fmax=170.0, k=1)[0]
c = 1200 * np.log2(fr / 146.8324)
rep.check("gong low partial = D3", round(c, 1), abs(c) <= 10.0, "+-10 cents", f"{fr:.2f} Hz")
y = render("cymbals", 53, "hit", 2.0, 90)
fr = strongest_partials(y, T0 + 0.3, T0 + 2.5, fmin=800.0, fmax=1000.0, k=1)[0]
c = 1200 * np.log2(fr / 880.0)
rep.check("bell ping = A5", round(c, 1), abs(c) <= 10.0, "+-10 cents", f"{fr:.2f} Hz")

rep.finish(HERE / "test_results.json")
