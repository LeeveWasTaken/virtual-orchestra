"""Timpani tests: python music/instruments/timpani/test_timpani.py   (exit 1 on any failure)

Standard battery (CONTRACT 5) with these explicit choices (argued in README.md):
  * reference articulation = 'hit' (momentary max of a velocity-96 hit); its target is -21 LUFS, inside the
    contract's -20 +-2 window, to leave peak headroom for a percussive attack (crest ~15 dB).
  * pitched (battery) = ['hit'] in the battery's 0.03-0.6 s window. Roll pitch is tested below on the drum's
    ring-out after the roll: inside a roll the strokes comb the spectrum (teeth every ~17 Hz), so a single
    FFT peak in a long window is not a pitch (the strokes themselves are the calibrated hit samples).
  * sustained = ['hit', 'roll']: both get the loudness-spread and release-tail checks (hit duration = time
    until damping, so a hit has a note-off like a sustained note).
Instrument checks: every semitone x 3 layers in tune, layer timbre ordering, round robin (no machine gun),
roll texture vs the real VCSL roll recordings, no pulsing in a 20 s roll, crescendo roll, roll into a hit,
swell, choke, damping semantics, the 'both mallets busy' rule, headroom of a fff roll, speed.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import soundfile as sf  # noqa: E402

from core import SR  # noqa: E402
from core.analysis import (band_balance, click_score, loudness_curve, lufs_momentary_max, measure_f0,  # noqa: E402
                           peak_db, spectral_centroid, true_peak_db)
from core.events import NoteEvent as N  # noqa: E402
from core.instrument import PlayabilityError  # noqa: E402
from core.paths import library  # noqa: E402
from core.testkit import Report, standard_battery  # noqa: E402
from core.theory import midi_to_hz, midi_to_name  # noqa: E402

import instrument as ti  # noqa: E402
from timpani_measure import ringout_pitch, roll_texture  # noqa: E402


def real_roll_reference() -> dict:
    """Texture statistics of the real VCSL 'Timpani 1' roll recordings (steady part 1..8 s)."""
    folder = library("vcsl") / "Membranophones" / "Struck Membranophones" / "Timpani 1" / "Roll"
    stats = []
    for f in sorted(folder.glob("*.wav")):
        x, sr = sf.read(str(f), dtype="float64", always_2d=True)
        stats.append(roll_texture(x, 1.0, 8.0, sr))
    return {k: (min(s[k] for s in stats), max(s[k] for s in stats)) for k in stats[0]}


def main():
    rep = Report("timpani")
    inst = ti.Timpani()

    # ---------------------------------------------------------------- standard battery
    standard_battery(rep, inst, pitched=["hit"], sustained=["hit", "roll"], reference_art="hit")

    # ---------------------------------------------------------------- pitch: every semitone, every layer
    worst = 0.0
    bad = []
    for p in range(ti.LO, ti.HI + 1):
        for v in (40, 72, 112):
            y = inst.render([N(p, 0.0, 1.0, v, "hit")], seed=p * 7 + v)
            c = measure_f0(y, midi_to_hz(p), t0=0.03, t1=0.6)["cents"]
            worst = max(worst, abs(c))
            if abs(c) > 5.0:
                bad.append(f"{midi_to_name(p)} v{v}: {c:+.1f}")
    rep.check("pitch hit every semitone x 3 layers: worst |cents|", round(worst, 2), worst <= 5.0, "<= 5", "; ".join(bad))

    # roll pitch on the ring-out (roll stops, the drum rings on: damp 2.0 s). The last strokes are random, so a
    # single ring-out scatters (up to +-13 c on G#3/A3, as a real drum's would); the tuning is the median of 5.
    worst = 0.0
    worst_single = 0.0
    bad = []
    comb = []
    for p in range(ti.LO, ti.HI + 1, 2):
        cs = []
        for sd in (p, p + 100, p + 200, p + 300, p + 400):
            y = inst.render([N(p, 0.0, 3.0, 80, "roll", params={"damp": 2.0})], seed=sd)
            cs.append(ringout_pitch(y, 3.0, midi_to_hz(p))["cents"])
        comb.append(abs(measure_f0(y, midi_to_hz(p), t0=0.12, t1=2.0)["cents"]))
        c = float(np.median(cs))
        worst = max(worst, abs(c))
        worst_single = max(worst_single, max(abs(v) for v in cs))
        if abs(c) > 5.0:
            bad.append(f"{midi_to_name(p)}: {c:+.1f}")
    rep.check("pitch roll ring-out, median of 5 (every 2nd semitone): worst |cents|", round(worst, 2), worst <= 5.0, "<= 5",
              "; ".join(bad))
    rep.info("pitch roll ring-out, worst single render |cents|", round(worst_single, 2), "scatter of one ring-out")
    rep.info("roll in-roll FFT peak (comb tooth, not a pitch): worst |cents|", round(max(comb), 1),
             "for information: strokes every ~60 ms comb the (1,1) line")

    # choke: same samples, short window
    y = inst.render([N(50, 0.0, 1.0, 96, "choke")], seed=3)
    rep.info("pitch choke D3 (0.03-0.3 s)", round(measure_f0(y, midi_to_hz(50), t0=0.03, t1=0.3)["cents"], 2))

    # ---------------------------------------------------------------- loudness, all pitches
    vals = [lufs_momentary_max(inst.render([N(p, 0.0, 2.0, 96, "hit")], seed=5)) for p in range(ti.LO, ti.HI + 1)]
    sp = max(vals) - min(vals)
    rep.check("hit loudness spread, all 20 pitches vel 96", round(sp, 2), sp <= 3.0, "<= 3 dB (contract 6)",
              f"{min(vals):.1f}..{max(vals):.1f} LUFS")
    vals = [lufs_momentary_max(inst.render([N(p, 0.0, 4.0, 96, "roll")], seed=6)) for p in range(ti.LO, ti.HI + 1, 2)]
    sp = max(vals) - min(vals)
    rep.check("roll loudness spread (4 s, every 2nd semitone)", round(sp, 2), sp <= 4.0, "<= 4 dB (contract 6)",
              f"{min(vals):.1f}..{max(vals):.1f} LUFS, median {np.median(vals):.1f}")

    # ---------------------------------------------------------------- dynamics change timbre, smoothly
    vel_grid = list(range(20, 128, 6)) + [127]
    rows = []
    ok_all = True
    worst_step = 1.0
    for p in (38, 45, 50, 57):
        cs = []
        for v in vel_grid:
            cs.append(np.mean([spectral_centroid(inst.render([N(p, 0.0, 1.0, v, "hit")], seed=s)[: int(1.0 * SR)])
                               for s in (1, 2, 3, 4)]))
        steps = [b / a for a, b in zip(cs, cs[1:])]
        worst_step = max(worst_step, max(steps))
        ok = min(steps) > 0.9 and max(steps) < 1.3 and cs[-1] > 1.25 * cs[0]
        ok_all &= ok
        rows.append(f"{midi_to_name(p)}: {cs[0]:.0f}->{cs[-1]:.0f} Hz (max step x{max(steps):.2f}, min x{min(steps):.2f})")
    rep.check("timbre brightens with velocity, smoothly (centroid, vel 20..127 step 6)", round(worst_step, 3), ok_all,
              "steps x0.9..x1.3, total >= x1.25", "; ".join(rows))
    ys = inst.render([N(45, 0.0, 2.0, 20, "hit")], seed=3)
    yl = inst.render([N(45, 0.0, 2.0, 127, "hit")], seed=3)
    rep.info("dynamic range vel 20 -> 127 (A2)", round(lufs_momentary_max(yl) - lufs_momentary_max(ys), 1), "dB")

    # ---------------------------------------------------------------- round robin: no machine gun
    for p in (38, 45, 50):
        evs = [N(p, k * 0.3125, 0.3, 96, "hit") for k in range(8)]
        y = inst.render(evs, seed=12)
        tr = [t for t in inst.trace]
        zs = [t[2] for t in tr]
        repeats = sum(1 for a, b in zip(zs, zs[1:]) if a == b)
        distinct = len(set(zs))
        segs = [y[int(k * 0.3125 * SR):int(k * 0.3125 * SR) + int(0.12 * SR)].mean(1) for k in range(8)]
        cors = [float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-20)) for a, b in zip(segs, segs[1:])]
        ok = repeats == 0 and distinct >= 2 and max(cors) < 0.98
        rep.check(f"round robin {midi_to_name(p)} 8 eighths: repeats/distinct/max corr", f"{repeats}/{distinct}/{max(cors):.3f}",
                  ok, "0 / >=2 / <0.98")

    # ---------------------------------------------------------------- rolls
    ref = real_roll_reference()
    y = inst.render([N(45, 0.0, 20.0, 80, "roll")], seed=21)
    tex = roll_texture(y, 1.0, 19.0)
    for k, (lo, hi) in ref.items():
        rep.info(f"roll texture {k}: ours (real {lo:.2f}..{hi:.2f})", round(tex[k], 2))
    ok = ref["hf_env_std_db"][0] - 1.0 <= tex["hf_env_std_db"] <= ref["hf_env_std_db"][1] + 1.0
    rep.check("roll grain (HF envelope std) within real rolls +-1 dB", round(tex["hf_env_std_db"], 2), ok,
              f"{ref['hf_env_std_db'][0] - 1:.1f}..{ref['hf_env_std_db'][1] + 1:.1f} dB")
    ok = ref["onsets_per_s"][0] - 3 <= tex["onsets_per_s"] <= ref["onsets_per_s"][1] + 3
    rep.check("roll stroke rate within real rolls +-3/s", round(tex["onsets_per_s"], 1), ok,
              f"{ref['onsets_per_s'][0] - 3:.0f}..{ref['onsets_per_s'][1] + 3:.0f} /s")
    rep.check("20 s roll: no level drift/pulse (1 s loudness std)", round(tex["slow_std_db"], 2), tex["slow_std_db"] <= 1.0, "<= 1 dB")
    rep.check("20 s roll: no periodic pulsing (0.2-6 Hz modulation peak)", round(tex["mod_peak_db"], 1), tex["mod_peak_db"] <= 22.0,
              "<= 22 dB over median", f"real rolls {ref['mod_peak_db'][0]:.1f}..{ref['mod_peak_db'][1]:.1f}")

    # crescendo roll pp -> ff (expr), then into a hit on the same drum
    cres = N(38, 0.0, 6.0, 120, "roll", expr=[[0.0, 0.12], [6.0, 1.0]])
    hit = N(38, 6.0, 2.0, 124, "hit")
    y = inst.render([cres, hit], seed=31)
    tt, lk = loudness_curve(y, 0.4, 0.1)
    sel = (tt > 0.5) & (tt < 5.8)
    rise = float(lk[sel][-1] - lk[sel][0])
    drops = np.maximum.accumulate(lk[sel]) - lk[sel]
    corr = float(np.corrcoef(tt[sel], lk[sel])[0, 1])
    rep.check("crescendo roll: rise / max drop / corr(t)", f"{rise:.1f}/{drops.max():.1f}/{corr:.3f}",
              rise >= 15 and drops.max() <= 3.0 and corr >= 0.95, ">=15 dB / <=3 dB / >=0.95")
    pre = peak_db(y[int(5.5 * SR):int(5.98 * SR)])
    gap = lufs_momentary_max(y[int(5.6 * SR):int(6.0 * SR)])
    post = peak_db(y[int(6.0 * SR):int(6.3 * SR)])
    cen_roll = spectral_centroid(y[int(0.3 * SR):int(1.3 * SR)])
    cen_top = spectral_centroid(y[int(4.8 * SR):int(5.8 * SR)])
    rep.check("roll into hit: hit peak above roll end", round(post - pre, 2), post - pre >= 1.5, ">= 1.5 dB")
    rep.check("roll into hit: no gap before the hit (last 0.4 s loudness)", round(gap, 1), gap >= lk[sel].max() - 4.0,
              "within 4 dB of the roll's top")
    rep.check("crescendo roll brightens (centroid start -> top)", f"{cen_roll:.0f}->{cen_top:.0f}", cen_top > 1.3 * cen_roll, "x1.3")

    # swell: built-in crescendo peaking at the event end
    y = inst.render([N(45, 0.0, 5.0, 110, "swell")], seed=33)
    tt, lk = loudness_curve(y, 0.4, 0.1)
    a, b = float(lk[(tt > 0.3) & (tt < 1.0)].mean()), float(lk[(tt > 4.3) & (tt < 5.0)].mean())
    rep.check("swell: end louder than start", round(b - a, 1), b - a >= 12.0, ">= 12 dB")

    # fff roll headroom
    y = inst.render([N(40, 0.0, 4.0, 127, "roll")], seed=34)
    rep.check("fff roll peak / true peak", f"{peak_db(y):.2f}/{true_peak_db(y):.2f}", peak_db(y) < -1.0 and true_peak_db(y) < -0.5,
              "< -1 dBFS / < -0.5 dBTP", f"M-max {lufs_momentary_max(y):.1f} LUFS")

    # ---------------------------------------------------------------- damping semantics, choke
    y = inst.render([N(43, 0.0, 0.5, 100, "hit")], seed=41)
    pk = peak_db(y)
    after = peak_db(y[int((0.5 + 0.32) * SR):])
    rep.check("hit duration 0.5 s: damped 0.32 s after note-off", round(after - pk, 1), after - pk < -60, "< -60 dB re peak")
    y2 = inst.render([N(43, 0.0, 0.5, 100, "hit", params={"damp": 2.0})], seed=41)
    rl = peak_db(y2[int(1.0 * SR):int(1.2 * SR)]) - peak_db(y2)
    rep.check("hit damp=2.0 still rings 0.5 s after note-off", round(rl, 1), rl > -40, "> -40 dB re peak (default damp: silent)")
    rep.check("long damp fits the tail (buffer end)", round(peak_db(y2[-int(0.01 * SR):]), 1), peak_db(y2[-int(0.01 * SR):]) < -70, "< -70 dBFS")
    y = inst.render([N(43, 0.0, 2.0, 100, "choke")], seed=42)
    after = peak_db(y[int(0.4 * SR):])
    rep.check("choke: silent 0.4 s after the stroke", round(after - peak_db(y), 1), after - peak_db(y) < -60, "< -60 dB re peak")
    rep.check("choke: click at damping (t=0.3 s)", round(click_score(y, 0.3), 2), click_score(y, 0.3) < 12, "< 12 dB")

    # ---------------------------------------------------------------- playability rule: both mallets busy
    try:
        inst.render([N(45, 0.0, 3.0, 80, "roll"), N(38, 1.0, 0.5, 90, "hit")])
        rep.check("hit during a roll rejected", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check("hit during a roll rejected", True, True, "PlayabilityError")
    try:
        inst.render([N(45, 0.0, 3.0, 80, "roll"), N(38, 3.0, 0.5, 120, "hit"), N(45, 3.0, 0.5, 120, "hit")])
        rep.check("roll ending into a two-drum hit accepted", True, True)
    except PlayabilityError as ex:
        rep.check("roll ending into a two-drum hit accepted", False, False, str(ex)[:80])

    # ---------------------------------------------------------------- low end: power without mud
    y = inst.render([N(38, 0.0, 2.0, 110, "hit")], seed=51)
    bb = band_balance(y)
    rep.check("D2 ff hit: low (60-250 Hz) above low-mid (250-800 Hz)", round(bb["low"] - bb["low_mid"], 1), bb["low"] > bb["low_mid"] + 2,
              "> 2 dB", f"sub {bb['sub']:.1f} low {bb['low']:.1f} lowmid {bb['low_mid']:.1f} mid {bb['mid']:.1f}")
    from scipy import signal as _sig

    def _band(y, a, b):
        f, P = _sig.welch(y.mean(1), SR, nperseg=8192)
        return 10 * np.log10(P[(f >= a) & (f < b)].sum() + 1e-30)
    lm = []
    for p in range(38, 49, 2):
        y = inst.render([N(p, 0.0, 2.0, 110, "hit")], seed=52)[: int(1.5 * SR)]
        lm.append(_band(y, 50, 120) - _band(y, 200, 500))
    rep.check("body vs box: E(50-120 Hz) - E(200-500 Hz), ff hits D2..C3 (mean)", round(float(np.mean(lm)), 1), np.mean(lm) >= -2.0,
              ">= -2 dB", " ".join(f"{v:+.1f}" for v in lm))

    # ---------------------------------------------------------------- loud strokes settle in tune (de-glide)
    worst = 0.0
    rows = []
    for p in range(38, 51, 2):
        y = inst.render([N(p, 0.0, 2.0, 120, "hit")], seed=53)
        c = measure_f0(y, midi_to_hz(p), t0=0.6, t1=1.6, search_cents=60)["cents"]
        worst = max(worst, abs(c))
        rows.append(f"{midi_to_name(p)} {c:+.1f}")
    rep.check("ff hit ring after the glide (0.6-1.6 s), D2..D3: worst |cents|", round(worst, 1), worst <= 12.0, "<= 12",
              " ".join(rows))

    # ---------------------------------------------------------------- speed: 2 minutes of dense writing
    evs = []
    t = 0.0
    pitches = [38, 45, 38, 45, 41, 45, 38, 43]
    while t < 60.0:                     # eighth-note ostinato on two drums for 60 s
        evs.append(N(pitches[int(t / 0.3125) % 8], t, 0.3, 70 + 30 * ((int(t / 0.3125)) % 4 == 0), "hit"))
        t += 0.3125
    for k in range(10):                 # then 10 rolls of 4 s (crescendo) each into a hit, 60 s
        s0 = 60.0 + 6.0 * k
        evs.append(N(38 + (k % 3) * 7 % 12, s0, 4.0, 110, "roll", expr=[[0, 0.3], [4.0, 1.0]]))
        evs.append(N(38 + (k % 3) * 7 % 12, s0 + 4.0, 1.9, 120, "hit"))
    t0 = time.time()
    y = ti.Timpani().render(evs, seed=0)
    dt = time.time() - t0
    rep.check("render 120 s dense part (fresh instance)", round(dt, 1), dt < 40.0, "< 40 s", f"{len(evs)} events, {len(y) / SR:.0f} s")

    rep.finish(HERE / "test_results.json")


if __name__ == "__main__":
    main()
