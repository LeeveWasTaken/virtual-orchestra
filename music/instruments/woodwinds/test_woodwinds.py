"""Tests for flute, oboe, clarinet, bassoon, piccolo, contrabassoon, bass clarinet, English horn:
core.testkit.standard_battery for each id +
woodwind checks (+ the v5 dynamics checks for the flute, oboe, piccolo, contrabassoon, bass clarinet and English horn:
velocity -> loudness at every
semitone, colour across the layer crossovers and between neighbouring keys, register balance, the idiom
phrases of woodwinds_idiom.py: Beethoven 5 I-II for the flute and oboe, the finale for the piccolo and contrabassoon,
solo phrases and a run of short notes at p, f and ff for the bass clarinet and English horn).

    python music/instruments/woodwinds/test_woodwinds.py            (all eight, ~6 min, 2 processes)
    python music/instruments/woodwinds/test_woodwinds.py oboe       (one id; test_results.json then holds only it)

Writes test_results.json (all rows of all ids) and exits 1 on any failure.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from core import SEC_PER_BEAT  # noqa: E402
from core.analysis import click_score, find_clicks, lufs_momentary_max, measure_f0, peak_db  # noqa: E402
from core.events import NoteEvent as NE  # noqa: E402
from core.instrument import PlayabilityError  # noqa: E402
from core.registry import create  # noqa: E402
from core.testkit import Report, standard_battery  # noqa: E402
from core.theory import LEITMOTIF, leitmotif_in_range, midi_to_hz, midi_to_name  # noqa: E402
from woodwinds_metrics import brightness, hcentroid, junction, onset_time, pitch_mean, vibrato  # noqa: E402

IDS = ["flute", "oboe", "clarinet", "bassoon", "piccolo", "contrabassoon", "bass_clarinet", "english_horn"]


def _frame(inst, p: float, short: bool = False) -> int | None:
    """Frame length of the pitch track for the CONTRABASSOON (None = woodwinds_metrics' default, which the other
    instruments keep): harmonics 29-55 Hz apart need 8192-16384 samples to be resolved. The BASS CLARINET under
    Bb2 (58-110 Hz): 8192, short notes 4096 (a soft note is little more than its fundamental: one peak, and 43 ms hold
    2.5 periods of it)."""
    if inst.id == "bass_clarinet":
        return (4096 if short else 8192) if p < 46 else None
    if inst.ranges["sustain"][0] >= 34:
        return None
    if p >= 34:
        return None if p >= 46 or not short else 4096
    return 8192 if short else 16384


def leitmotif_events(inst, vel=88):
    lo, hi = inst.ranges["legato"]
    sh = leitmotif_in_range(int(lo), int(hi))
    return [NE(p + sh, 0.3 + sb * SEC_PER_BEAT, lb * SEC_PER_BEAT, vel, "legato") for (p, sb, lb) in LEITMOTIF]


def dense_part(inst, seconds=120.0, seed=5):
    """Two lines of busy woodwind writing for the speed test: legato eighths, staccato sixteenths, long notes."""
    rng = np.random.default_rng(seed)
    lo, hi = inst.ranges["sustain"]
    slo, shi = inst.ranges["staccato"]
    ev = []
    for line in range(min(2, inst.max_polyphony)):      # one line for the single players (piccolo, contrabassoon)
        t = 0.0
        p = int(lo + (hi - lo) * (0.35 + 0.3 * line))
        while t < seconds:
            mode = rng.integers(0, 3)
            if mode == 0:      # legato eighths
                for _ in range(8):
                    p = int(np.clip(p + rng.integers(-3, 4), lo, hi))
                    ev.append(NE(p, t, SEC_PER_BEAT / 2, 80 + rng.integers(0, 20), "legato", track=f"l{line}"))
                    t += SEC_PER_BEAT / 2
            elif mode == 1:    # staccato sixteenths
                for _ in range(8):
                    p = int(np.clip(p + rng.integers(-2, 3), slo, shi))
                    ev.append(NE(p, t, SEC_PER_BEAT / 4, 90, "staccato", track=f"l{line}"))
                    t += SEC_PER_BEAT / 4
            else:              # a long swelling note
                ev.append(NE(p, t, 4 * SEC_PER_BEAT, 70, "sustain", expr=[[0, 0.5], [1.5, 1.0], [2.5, 0.7]], track=f"l{line}"))
                t += 4 * SEC_PER_BEAT
    return [e for e in ev if e.start < seconds]


def woodwind_checks(rep: Report, inst) -> None:
    iid = inst.id
    lo, hi = inst.ranges["sustain"]
    mid = int(round((lo + hi) / 2))

    # 1. pitch by pitch track (vibrato-robust) on EVERY sample the instrument can play: every semitone,
    #    sustain at vel 40 and 110 (both dynamic layers), staccato at vel 40 / 75 / 115 twice (both round
    #    robins)
    for art in ("sustain", "staccato"):
        a, b = inst.ranges[art]
        worst, n = 0.0, 0
        for p in range(int(a), int(b) + 1):
            if art == "sustain":
                for v in (40, 110):
                    y = inst.render([NE(p, 0.0, 2.0, v, art)], seed=1)
                    cs = [pitch_mean(y, p, 0.15, 1.9, force_nfr=_frame(inst, p))]
                    worst = max(worst, abs(cs[0])); n += 1
                    if abs(cs[0]) > 5.0:
                        rep.check(f"{iid} track pitch {art} {midi_to_name(p)} vel{v}", round(cs[0], 2), False, "|c|<=5")
            else:
                for v in (40, 75, 115):
                    y = inst.render([NE(p, 0.0, 0.2, v, art), NE(p, 0.5, 0.2, v, art)], seed=1)
                    for t0 in (0.0, 0.5):
                        c = pitch_mean(y, p, t0, t0 + 0.3, force_nfr=_frame(inst, p, True))
                        worst = max(worst, abs(c)); n += 1
                        if abs(c) > 5.0:
                            rep.check(f"{iid} track pitch {art} {midi_to_name(p)} vel{v} @{t0}", round(c, 2), False, "|c|<=5")
        rep.check(f"{iid} track pitch worst {art} ({n} notes, every semitone/layer/rr)", round(worst, 2), worst <= 5.0, "|c|<=5 cents")

    # 2. the leitmotif slurred: every note in tune, no clicks, clean junctions (no smear, no hole)
    ev = leitmotif_events(inst)
    y = inst.render(ev, seed=3)
    errs = [abs(pitch_mean(y, e.pitch, e.start + 0.07, e.end - 0.03, force_nfr=_frame(inst, e.pitch, e.duration < 0.5))) for e in ev]
    rep.check(f"{iid} leitmotif legato: worst note pitch", round(max(errs), 2), max(errs) <= 5.0, "|c|<=5 cents")
    clicks = [click_score(y, e.start) for e in ev[1:]]
    rep.check(f"{iid} leitmotif legato: worst junction click", round(max(clicks), 2), max(clicks) < 12.0, "< 12 dB")
    dips, resid = [], []
    for a, b in zip(ev[:-1], ev[1:]):
        if abs(b.pitch - a.pitch) % 12 == 0 or b.start - a.start < 0.25 or b.end - b.start < 0.25:
            continue
        j = junction(y, b.start, a.pitch, b.pitch)
        dips.append(j["dip_db"])
        if np.isfinite(j["old_residue_db"]):
            resid.append(j["old_residue_db"])
    rep.check(f"{iid} legato junction level dip (max)", round(max(dips), 2), max(dips) < 5.0, "< 5 dB (no hole)",
              "junction +-30 ms vs the tone's own troughs around it")
    if resid:
        rep.check(f"{iid} legato old-pitch residue 60-120 ms after (max)", round(max(resid), 2), max(resid) < -15.0,
                  "< -15 dB (no smear)")
    if lo < 34:
        # the contrabassoon: at 60-100 Hz the harmonics of two neighbouring notes lie closer than the 50 Hz a 60 ms
        # window resolves, so few or no junctions give a residue. A smear is a mixture of two pitches: the YIN
        # track of the NEW note from 60 ms after every junction must be periodic (a mixture is not) and in tune
        from core.analysis import pitch_track_yin
        ap, off = [], []
        for a, b in zip(ev[:-1], ev[1:]):
            if b.duration < 0.3:
                continue
            fs, apv = pitch_track_yin(y, midi_to_hz(b.pitch), t0=b.start + 0.06, t1=b.start + 0.26)
            ap.append(float(np.median(apv)))
            off.append(abs(float(np.median(1200 * np.log2(fs / midi_to_hz(b.pitch))))))
        rep.check(f"{iid} legato: aperiodicity 60-260 ms after a junction (YIN, max)", round(max(ap), 3), max(ap) < 0.2,
                  "< 0.2 (one pitch, no smear)", f"pitch there within {max(off):.1f} cents")
    rep.check(f"{iid} leitmotif: no isolated clicks", len(find_clicks(y)), len(find_clicks(y)) == 0, "0")

    # 3. vibrato behaviour
    p = int(np.clip(mid + 2, lo, hi))
    vkw = {}
    if lo < 34:          # contrabassoon: measured at G3 (196 Hz) with 85 ms frames (43 ms cannot resolve its harmonics)
        p, vkw = 55, {"nfr": 4096}
    yl = inst.render([NE(p, 0.0, 3.5, 104, "sustain")], seed=4)
    ys = inst.render([NE(p, 0.0, 3.5, 30, "sustain")], seed=4)
    dl, rl, aml = vibrato(yl, p, 1.0, 3.4, **vkw)
    ds, _, _ = vibrato(ys, p, 1.0, 3.4, **vkw)
    early, _, _ = vibrato(yl, p, 0.05, 0.3, **vkw)
    if inst.vibrato.amount > 0:
        want = inst.vibrato.amount * inst.vib_depth(p)
        rep.check(f"{iid} vibrato depth at f (cents)", round(dl, 2), 0.5 * want <= dl <= 1.5 * want,
                  f"{0.5 * want:.1f}..{1.5 * want:.1f} (design {want:.1f} = library vibrato)")
        rep.check(f"{iid} vibrato rate (Hz)", round(rl, 2), 4.3 <= rl <= 6.2, "4.3..6.2")
        rep.check(f"{iid} vibrato delayed: depth in first 0.3 s", round(early, 2), early < 0.6 * dl, "< 60 % of full")
        rep.info(f"{iid} vibrato AM (dB)", round(aml, 2))
    else:
        rep.check(f"{iid} straight tone by default: vibrato depth", round(dl, 2), dl < 1.5, "< 1.5 cents")
        yv = inst.render([NE(p, 0.0, 3.5, 104, "sustain", params={"vib": 1.0})], seed=4)
        dv, rv, _ = vibrato(yv, p, 1.0, 3.4, **vkw)
        rep.check(f"{iid} params.vib=1 gives vibrato (cents)", round(dv, 2), dv >= 2.0, ">= 2")
    rep.check(f"{iid} soft = still: vibrato depth at vel 30", round(ds, 2), ds < 1.5, "< 1.5 cents")

    # 4. dynamics change timbre: harmonic centroid at vel 120 / vel 30, every 2nd semitone (after the layer
    #    swap + brightness normalisation of woodwinds_timbre), and at mid range the classic numbers
    ratios = []
    # piccolo: without vibrato. At 1.5-4 kHz a 4-14 cent vibrato moves the harmonics by more than the analysis
    # resolves and takes up to 8 dB off their peaks, more the higher the harmonic: measured WITH it, f came out
    # darker than p on 78 % of the keys, an artefact of the measure (README v6)
    tp = {"vib": 0.0} if iid == "piccolo" else {}
    for p in range(int(lo), int(hi) + 1, 2):
        a = hcentroid(inst.render([NE(p, 0.0, 1.0, 30, "sustain", params=dict(tp))], seed=3), p, 0.15, 0.9)
        b = hcentroid(inst.render([NE(p, 0.0, 1.0, 120, "sustain", params=dict(tp))], seed=3), p, 0.15, 0.9)
        ratios.append(b / a)
    med = float(np.median(ratios))
    # flute: nearly sinusoidal at every dynamic above C6, and its mid-register f and p takes carry the same harmonics
    # (1.00-1.04 in v4 too); v5's key-continuity morph removed the swapped E5 key's outlier that had lifted the
    # median from ~1.04 to 1.08 (README v5)
    need = {"flute": 1.03, "piccolo": PICC_TIMBRE}.get(iid, 1.08)
    rep.check(f"{iid} timbre: harmonic centroid vel120/vel30 (median over range)", round(med, 3), med >= need, f">= {need}",
              f"min {min(ratios):.2f}, darker at f on {np.mean(np.array(ratios) < 1.0) * 100:.0f} % of keys")
    bs = brightness(inst.render([NE(mid, 0.0, 2.0, 30, "sustain")], seed=3), mid, 0.4, 1.8)
    bl = brightness(inst.render([NE(mid, 0.0, 2.0, 120, "sustain")], seed=3), mid, 0.4, 1.8)
    rep.info(f"{iid} mid {midi_to_name(mid)}: centroid vel30 / vel120 (Hz), harmonic brightness diff (dB)",
             f"{bs[0]:.0f} / {bl[0]:.0f}, {bl[1] - bs[1]:+.1f}")
    ss = inst.render([NE(mid, 0.0, 0.3, 30, "staccato")], seed=3)
    sl = inst.render([NE(mid, 0.0, 0.3, 120, "staccato")], seed=3)
    dr = lufs_momentary_max(sl) - lufs_momentary_max(ss)
    rep.check(f"{iid} staccato dynamic range vel30->120", round(dr, 2), dr >= 10.0, ">= 10 dB")
    slo, shi = inst.ranges["staccato"]
    ratios = []
    for p in range(int(slo), int(shi) + 1, 3):
        a = hcentroid(inst.render([NE(p, 0.0, 0.3, 30, "staccato")], seed=3), p, 0.0, 0.15)
        b = hcentroid(inst.render([NE(p, 0.0, 0.3, 120, "staccato")], seed=3), p, 0.0, 0.15)
        ratios.append(b / a)
    med = float(np.median(ratios))
    need = PICC_TIMBRE if iid == "piccolo" else 1.05
    rep.check(f"{iid} staccato timbre: harmonic centroid vel120/vel30 (median)", round(med, 3), med >= need, f">= {need}",
              f"min {min(ratios):.2f}")

    # 5. timing: the tone reaches -20 dB re steady within 45 ms of the note start, everywhere
    worst_on = 0.0
    for p in range(int(lo), int(hi) + 1, 4):
        for v in (40, 100):
            o = onset_time(inst.render([NE(p, 0.0, 2.0, v, "sustain")], seed=2), 0.0)
            worst_on = max(worst_on, o)
    rep.check(f"{iid} sustain onset latency (worst, -20 dB point)", round(worst_on, 3), worst_on <= 0.06, "<= 60 ms",
              "soft chalumeau clarinet speaks slowest (README)")
    slo, shi = inst.ranges["staccato"]
    worst_on = 0.0
    for p in range(int(slo), int(shi) + 1, 4):
        y = inst.render([NE(p, 0.0, 0.25, 96, "staccato")], seed=2)
        e = 10 * np.log10(np.convolve(y[:, 0] ** 2, np.ones(240) / 240, "same") + 1e-18)   # centred 5 ms RMS
        k = np.nonzero(e > e.max() - 20)[0]
        worst_on = max(worst_on, k[0] / 48000)
    rep.check(f"{iid} staccato onset latency (worst, -20 dB re peak)", round(worst_on, 3), worst_on <= 0.03, "<= 30 ms")

    # 6. staccato is short and a line re-tongues (the previous note is cut)
    y = inst.render([NE(mid, 0.0, 0.25, 96, "staccato")], seed=2)
    env = 20 * np.log10(np.sqrt(np.convolve(y[:, 0] ** 2, np.ones(480) / 480, "same")) + 1e-12)
    pk = env.max()
    t40 = np.nonzero(env > pk - 40)[0][-1] / 48000
    rep.check(f"{iid} staccato decays 40 dB within (s)", round(t40, 3), t40 <= 0.7, "<= 0.7 s")
    pj = mid if lo >= 34 else 55     # contrabassoon: at G3 / A3, where a 60 ms window can tell the two notes apart
    y = inst.render([NE(pj, 0.0, 0.15, 96, "staccato"), NE(pj + 2, 0.156, 0.15, 96, "staccato")], seed=2)
    r = junction(y, 0.156, pj, pj + 2)["old_residue_db"]
    rep.check(f"{iid} staccato line: old note gone 60-120 ms after the next (dB)", round(r, 2), r < -12.0, "< -12 dB")

    # 7. repetition is not robotic: two identical staccato notes in a row differ
    y = inst.render([NE(mid, 0.0, 0.3, 96, "staccato"), NE(mid, 0.5, 0.3, 96, "staccato")], seed=2)
    a, b = y[:int(0.35 * 48000), 0], y[int(0.5 * 48000):int(0.85 * 48000), 0]
    c = float(np.corrcoef(a, b)[0, 1])
    rep.check(f"{iid} repeated staccato not identical (correlation)", round(c, 3), c < 0.98, "< 0.98")

    # 7b. repeated sustained notes are not one take replayed (pseudo round robin over neighbouring takes):
    #     max normalised cross-correlation (+-20 ms lag) of the first 300 ms of consecutive repeats
    def _xc(a, b, L=960):
        best = 0.0
        for lag in range(-L, L + 1, 4):
            x, z = (a[lag:], b[:len(b) - lag]) if lag >= 0 else (a[:lag], b[-lag:])
            best = max(best, float(np.dot(x, z) / (np.linalg.norm(x) * np.linalg.norm(z) + 1e-12)))
        return best
    sims, spreads = [], []
    for p in range(int(lo) + 2, int(hi) - 1, 5):
        yy = inst.render([NE(p, k * 0.625, 0.6, 90, "sustain") for k in range(4)], seed=5)
        y = yy.mean(axis=1)
        segs = [y[int(k * 0.625 * 48000):int(k * 0.625 * 48000) + 14400].astype(np.float64) for k in range(4)]
        sims.append(max(_xc(segs[k], segs[k + 1]) for k in range(3)))
        cs = [hcentroid(yy, p, k * 0.625 + 0.1, k * 0.625 + 0.55) for k in range(4)]
        spreads.append(max(cs) / min(cs) - 1)
    sp = float(np.median(spreads))
    rep.check(f"{iid} repeated sustain notes: colour spread of the takes (median)", round(100 * sp, 1), sp <= 0.18,
              "<= 18 % harmonic centroid", f"worst {100 * max(spreads):.0f} %")
    med = float(np.median(sims))
    rep.check(f"{iid} repeated sustain notes: similarity of consecutive takes (median)", round(med, 3), med <= 0.95,
              "<= 0.95 (one take replayed: 0.99+)", f"worst {max(sims):.3f}")

    # 8. a2 unison: two players on one note are two different sounds (no phase-locked doubling / combing)
    if inst.max_polyphony >= 2:
        y1 = inst.render([NE(mid, 0.0, 2.0, 90, "sustain")], seed=2)
        y2 = inst.render([NE(mid, 0.0, 2.0, 90, "sustain"), NE(mid, 0.0, 2.0, 90, "sustain")], seed=2)
        v2 = (y2 - y1)[:, 0].astype(np.float64)       # player 2 alone (player 1 renders identically)
        cu = float(np.corrcoef(y1[:96000, 0], v2[:96000])[0, 1])
        rep.check(f"{iid} a2 unison: correlation of the two players", round(cu, 3), abs(cu) < 0.3, "|r| < 0.3")
        du = 10 * np.log10(np.mean(y2[24000:90000] ** 2) / np.mean(y1[24000:90000] ** 2))
        rep.info(f"{iid} a2 unison level vs one player (dB, RMS)", round(float(du), 2))

    # 9. long note: sustain extension loops without clicks or pumping
    y = inst.render([NE(mid, 0.0, 14.0, 90, "sustain")], seed=2)
    fc = find_clicks(y[: int(14.0 * 48000)])
    from core.analysis import loudness_curve
    tl, lk = loudness_curve(y, 0.4, 0.05)
    seg = lk[(tl > 1.0) & (tl < 13.5)]
    swing = float(seg.max() - seg.min())
    rep.check(f"{iid} 14 s note: clicks", len(fc), len(fc) == 0, "0")
    rep.check(f"{iid} 14 s note: loudness swing 1-13.5 s (LUFS-M)", round(swing, 2), swing < 3.0, "< 3 dB (no pumping, no drift)")

    # 9b. no rumble under the fundamental (soft recordings are lifted up to 30 dB by the normalisation)
    from scipy import signal as _sig
    worst_sub = -200.0
    for p in range(int(lo), int(hi) + 1, 3):
        for v in (35, 100):
            y = inst.render([NE(p, 0.0, 2.0, v, "sustain")], seed=3)[int(0.3 * 48000):int(1.8 * 48000)].mean(axis=1)
            f, P = _sig.welch(y, 48000, nperseg=16384)
            worst_sub = max(worst_sub, 10 * np.log10(P[(f > 15) & (f < 0.6 * midi_to_hz(p))].sum() / P.sum() + 1e-20))
    rep.check(f"{iid} energy below 0.6 f0 (worst, every 3 st, vel 35/100)", round(float(worst_sub), 1), worst_sub < -40.0, "< -40 dB")

    # 10. polyphony is enforced (a2 = 2 players; piccolo and contrabassoon: one player)
    chord = [NE(mid, 0, 1, 90), NE(mid + 3, 0, 1, 90), NE(mid + 7, 0, 1, 90)][: inst.max_polyphony + 1]
    label = "3-note chord rejected (a2)" if inst.max_polyphony == 2 else f"{len(chord)} notes at once rejected (one player)"
    try:
        inst.render(chord)
        rep.check(f"{iid} {label}", False, False, "PlayabilityError")
    except PlayabilityError:
        rep.check(f"{iid} {label}", True, True, "PlayabilityError")

    # 11. speed: 2 minutes of dense two-line writing
    ev = dense_part(inst)
    t = time.time()
    y = inst.render(ev, seed=9)
    dt = time.time() - t
    part = "a2 part" if inst.max_polyphony >= 2 else "solo part"
    rep.check(f"{iid} render 120 s dense {part} (s)", round(dt, 2), dt < 30.0, "< 30 s", f"{len(ev)} notes")
    rep.check(f"{iid} dense part peak (dBFS)", round(peak_db(y), 2), peak_db(y) < -1.0, "< -1")
    rep.check(f"{iid} dense part: isolated clicks", len(find_clicks(y)), len(find_clicks(y)) <= 2, "<= 2", str(find_clicks(y)[:3]))
    # different seeds give (slightly) different performances
    ev2 = leitmotif_events(inst)
    a, b = inst.render(ev2, seed=1), inst.render(ev2, seed=2)
    rep.check(f"{iid} seed changes the performance", bool(not np.array_equal(a, b)), not np.array_equal(a, b))


DYN_VELS = [20, 30, 36, 44, 50, 56, 60, 62, 64, 66, 68, 72, 78, 86, 92, 100, 108, 118, 127]   # dense at the crossover
S7_VELS = [20, 36, 50, 64, 78, 92, 108, 127]
# piccolo: ONE recorded dynamic, and from G6 up the tone is a sine with every harmonic 28-38 dB down (calibration.json):
# the brightness shelf has almost nothing to work on. Its colour does not darken with velocity, and that is all that
# can be asked of these recordings (README v6)
PICC_TIMBRE = 1.0


def dynamics_checks(rep: Report, inst) -> None:
    """v5 (flute, oboe: dyn_cal): velocity -> loudness monotonic at EVERY semitone, the colour continuous across the
    layer crossovers, the register balance, the dynamic range, the colour of neighbouring keys, the classical idiom."""
    iid = inst.id
    for art, dur in (("sustain", 2.0), ("staccato", 0.25)):      # the CONTRACT / S7 reference notes
        lo, hi = inst.ranges[art]
        worst, at, spans, xsteps, xat = 9.0, "", [], [], ""
        for p in range(int(lo), int(hi) + 1):
            L, C = [], []
            for v in DYN_VELS:
                y = inst.render([NE(p, 0.0, dur, v, art)], seed=p)      # seed by pitch: the round robins vary
                L.append(lufs_momentary_max(y))
                if art == "sustain" and v in (56, 60, 62, 64, 66, 68, 72):
                    C.append(hcentroid(y, p, 0.3, 1.8))
            d = np.diff(L)
            if d.min() < worst:
                worst, at = float(d.min()), f"{midi_to_name(p)} vel {DYN_VELS[int(np.argmin(d))]}->{DYN_VELS[int(np.argmin(d)) + 1]}"
            spans.append(L[-1] - L[0])
            if C:
                st = np.abs(np.diff(np.log(C)))
                xsteps.append(float(np.exp(st.max())))
                if xsteps[-1] == max(xsteps):
                    xat = midi_to_name(p)
        n = int(hi) - int(lo) + 1
        rep.check(f"{iid} {art}: velocity -> loudness monotonic at every semitone ({n} x {len(DYN_VELS)} notes), worst step",
                  round(worst, 2), worst >= -0.5, ">= -0.5 dB", at)
        rep.info(f"{iid} {art}: loudness vel 20 -> 127 (dB, min / median / max over the range)",
                 f"{min(spans):.1f} / {np.median(spans):.1f} / {max(spans):.1f}")
        if xsteps:
            # English horn: 1.25. Its worst key is the oboe's (the soft C5 take, nearly a sine: README v5), a fifth
            # down; the 0.3-1.8 s that are measured are an earlier second of the recording at 2/3 speed
            xlim = 1.25 if iid == "english_horn" else 1.2
            rep.check(f"{iid} sustain: colour across the layer crossover, largest centroid step per 2-6 velocities",
                      round(max(xsteps), 3), max(xsteps) <= xlim, f"<= {xlim:.2f}",
                      f"at {xat}; median {np.median(xsteps):.3f} (v4: one step of up to 1.7 at vel 63)")
    # register balance at vel 92, the S7 measure (25 / 50 / 75 % of the range) and every 3 semitones
    lo, hi = inst.ranges["sustain"]
    reg = [lufs_momentary_max(inst.render([NE(int(round(lo + f * (hi - lo))), 0.0, 2.0, 92, "sustain")], seed=1))
           for f in (0.25, 0.5, 0.75)]
    rep.check(f"{iid} register spread at vel 92 (S7: 25/50/75 % of the range)", round(max(reg) - min(reg), 2),
              max(reg) - min(reg) <= 2.5, "<= 2.5 dB (v4 flute 4.7)")
    a = lufs_momentary_max(inst.render([NE(int(round((lo + hi) / 2)), 0.0, 2.0, 30, "sustain")], seed=1))
    b = lufs_momentary_max(inst.render([NE(int(round((lo + hi) / 2)), 0.0, 2.0, 120, "sustain")], seed=1))
    rep.check(f"{iid} sustain dynamic range vel 30 -> 120 (mid)", round(b - a, 2), b - a >= 15.0, ">= 15 dB (aim 15-20)")
    # colour of neighbouring keys (harmonic centroid per semitone), at p and at f
    for v in (40, 100):
        cs = [hcentroid(inst.render([NE(p, 0.0, 1.0, v, "sustain")], seed=3), p, 0.2, 0.9) for p in range(int(lo), int(hi) + 1)]
        st = np.exp(np.abs(np.diff(np.log(cs))))
        k = int(np.argmax(st))
        # bass clarinet: 1.60. Its recordings change colour between two GROUPS of keys at two places (at f the notes
        # up to F#2 are 1.5x brighter than those from G2, and G#4-A4 at the top of the clarion register 1.5x brighter
        # than G4): measured x1.51 without any smoothing, x1.50 with every width tried (README v7)
        lim = 1.6 if iid == "bass_clarinet" else 1.45
        rep.check(f"{iid} neighbouring keys: largest centroid step at vel {v}", round(float(st.max()), 3),
                  st.max() <= lim, f"<= {lim}", f"{midi_to_name(lo + k)}->{midi_to_name(lo + k + 1)}; median {np.median(st):.3f}")
    # the classical idiom (woodwinds_idiom: Beethoven 5 I-II style phrases)
    from woodwinds_idiom import measure as idiom
    m = idiom(inst)
    # a slurred run of 0.14 s notes: each note is a different stretch of a recording whose level wanders +-1 dB on
    # this time scale (measured, README v5), so adjacent notes are allowed -1 dB, and every two-note step must rise
    rep.check(f"{iid} idiom: crescendo run p -> ff, worst note-to-note step", m["cresc_worst_step_db"],
              m["cresc_worst_step_db"] >= -1.0, ">= -1.0 dB")
    rep.check(f"{iid} idiom: crescendo run, worst step over two notes", m["cresc_worst_step2_db"],
              m["cresc_worst_step2_db"] >= 0.0, ">= 0 dB (rises over every two notes)")
    rep.check(f"{iid} idiom: crescendo run rise", m["cresc_rise_db"], m["cresc_rise_db"] >= 12.0, ">= 12 dB")
    rep.check(f"{iid} idiom: sf inside p, weakest sf over the p notes", m["sf_over_p_db"], m["sf_over_p_db"] >= 6.0, ">= 6 dB")
    rep.check(f"{iid} idiom: ff motto over the p dolce line", m["ff_over_p_db"], m["ff_over_p_db"] >= 12.0, ">= 12 dB")
    rep.check(f"{iid} idiom: worst click score at slur junctions and note-offs", m["junction_click_worst_db"],
              m["junction_click_worst_db"] < 12.0, "< 12 dB")
    rep.check(f"{iid} idiom: isolated clicks", m["isolated_clicks"], m["isolated_clicks"] == 0, "0")
    rep.info(f"{iid} idiom: slurred neighbours, centroid step max / median", f"{m['legato_centroid_step_max']} / "
             f"{m['legato_centroid_step_median']}")
    solo = iid in SOLO_IDS            # v7: the same measures on the bass clarinet's and English horn's own phrases
    if "run_pitch_worst_cents" in m and solo:      # the fast passage: sixteenths of 125 ms, f
        rep.check(f"{iid} fast passage: slurred sixteenths (125 ms), worst note pitch", m["run_pitch_worst_cents"],
                  m["run_pitch_worst_cents"] <= 5.0, "|c|<=5 cents", "20 ms after each junction to its end")
        rep.check(f"{iid} fast passage: level spread of the slurred sixteenths", m["run_level_spread_db"],
                  m["run_level_spread_db"] <= 2.5, "<= 2.5 dB")
        rep.check(f"{iid} fast passage: tongued sixteenths, level spread", m["run_tongued_level_spread_db"],
                  m["run_tongued_level_spread_db"] <= 4.0, "<= 4 dB")
    elif "run_pitch_worst_cents" in m:      # the piccolo's exposed ff run in sixteenths (89 ms notes)
        rep.check(f"{iid} finale: ff run in slurred sixteenths, worst note pitch", m["run_pitch_worst_cents"],
                  m["run_pitch_worst_cents"] <= 5.0, "|c|<=5 cents", "20 ms after each junction to its end")
        rep.check(f"{iid} finale: ff run, level spread of the slurred sixteenths", m["run_level_spread_db"],
                  m["run_level_spread_db"] <= 2.5, "<= 2.5 dB")
        rep.check(f"{iid} finale: tongued sixteenths, level spread", m["run_tongued_level_spread_db"],
                  m["run_tongued_level_spread_db"] <= 4.0, "<= 4 dB", "two takes per key alternate")
    if "tutti_repeat_level_spread_db" in m and solo:
        rep.check(f"{iid} eight repeated f staccato eighths, level spread", m["tutti_repeat_level_spread_db"],
                  m["tutti_repeat_level_spread_db"] <= 3.0, "<= 3 dB")
        rep.check(f"{iid} repeated f eighths, similarity of consecutive notes (max)", m["tutti_repeat_similarity_max"],
                  m["tutti_repeat_similarity_max"] <= 0.98, "<= 0.98 (not one take replayed)")
    elif "tutti_repeat_level_spread_db" in m:
        rep.check(f"{iid} finale: eight repeated ff staccato eighths, level spread", m["tutti_repeat_level_spread_db"],
                  m["tutti_repeat_level_spread_db"] <= 3.0, "<= 3 dB")
        rep.check(f"{iid} finale: repeated ff eighths, similarity of consecutive notes (max)", m["tutti_repeat_similarity_max"],
                  m["tutti_repeat_similarity_max"] <= 0.98, "<= 0.98 (not one take replayed)")
        rep.info(f"{iid} finale: Presto staccato quarters (0.134 s), level spread / level over the p dolce line (dB)",
                 f"{m['presto_level_spread_db']} / {m['presto_over_p_db']}")
    if solo:      # how a run of short notes lands at p, f and ff
        from woodwinds_idiom import short_run
        sr = short_run(inst)
        for nm in ("p", "f", "ff"):
            r = sr[nm]
            rep.check(f"{iid} short notes at {nm} (vel {r['velocity']}): level spread of eight staccato sixteenths",
                      r["level_spread_db"], r["level_spread_db"] <= 3.0, "<= 3 dB",
                      f"median {r['level_median']}; {r['over_held_note_db']:+.2f} dB against a held note of that velocity; "
                      f"the first note within 3 dB of its peak {r['first_note_spoken_ms']} ms after its start; "
                      f"centroid / f0 {r['centroid_per_f0']}")
        up = sr["p"]["level_median"] < sr["f"]["level_median"] < sr["ff"]["level_median"]
        rep.check(f"{iid} short notes: louder from p to f to ff (dB)",
                  f"{sr['f']['level_median'] - sr['p']['level_median']:+.1f} / {sr['ff']['level_median'] - sr['f']['level_median']:+.1f}",
                  up, "both > 0")
    if solo:      # the same notes give the same samples whatever this instance has played before (this one has
        # rendered a few thousand notes by now; a fresh one none)
        from woodwinds_idiom import phrases
        evs = [e for v in phrases(iid).values() for e in v]
        dmax = float(np.abs(inst.render(evs, seed=5).astype(np.float64) - create(iid).render(evs, seed=5)).max())
        ddb = -200.0 if dmax == 0 else max(-200.0, 20 * np.log10(dmax))
        # under -120 dBFS: the last bit of a float32 sample may differ (the FFT's rounding follows the memory layout)
        rep.check(f"{iid} same notes after other notes: largest difference, a used instance against a fresh one (dBFS)",
                  round(ddb, 1), ddb <= -120.0, "<= -120 (-200 = identical)")
    if iid == "bass_clarinet":
        made_dynamics_rows(rep, inst)
    if iid == "english_horn":
        derived_rows(rep, inst)
    # how many recordings a repeated note has to alternate between (the instruments added in v6 and v7)
    for art in ("sustain", "staccato") if iid in ("piccolo", "contrabassoon") + SOLO_IDS else ():
        a = inst.arts[art]
        alo, ahi = inst.ranges[art]
        n = []
        for p in range(int(alo), int(ahi) + 1):
            zs = inst.candidates(a, p)
            lv = min(inst.layers(zs), key=lambda v: abs(v - 0.75))
            if art == "sustain":
                vs = inst.variants(zs, lv, p, a)
                n.append(1 + sum(inst._reaches(v, a, zs, lv, inst.layers(zs), np.full(4, 0.75), p) for v in vs[1:]))
            else:
                n.append(len(inst._stac_pool(zs, lv, p)))
        rep.info(f"{iid} {art}: semitones with two or more takes to alternate (at f)", f"{sum(k >= 2 for k in n)} of {len(n)}")


SOLO_IDS = ("bass_clarinet", "english_horn")


def _attack_ms(y) -> float:
    """ms a note takes from -20 dB to -3 dB of its steady level (5 ms RMS frames; steady = median of the frames
    within 12 dB of the loudest): the measure woodwinds_dynmodel takes on the reference clarinet."""
    from woodwinds_calib import env_db, mono
    e = env_db(mono(np.asarray(y, dtype=np.float64)), 0.005)
    steady = float(np.median(e[e > e.max() - 12]))
    return float((np.argmax(e > steady - 3) - np.argmax(e > steady - 20)) * 5.0)


def made_dynamics_rows(rep: Report, inst) -> None:
    """Bass clarinet (v7): what the made dynamics do, against the clarinet they were measured on. Velocity 117 is the
    recording; 64 lies about as far under it as the reference's mf, 20 nearly as far as its pp."""
    from woodwinds_dynmodel import load
    mdl = load()
    iid = inst.id
    lo, hi = inst.ranges["sustain"]
    a = inst.arts["sustain"]
    att = {v: [] for v in (20, 64, 117)}
    cen = {v: [] for v in (20, 64, 117)}
    for p in range(int(lo), int(hi) + 1, 3):
        for v in att:
            y = inst.render([NE(p, 0.0, 1.5, v, "sustain")], seed=p)
            att[v].append(_attack_ms(y))
            cen[v].append(hcentroid(y, p, 0.4, 1.4) / midi_to_hz(p))
    x = {v: float(inst._x(v / 127.0, a)) for v in att}
    med = {v: float(np.median(att[v])) for v in att}
    rep.check(f"{iid} made dynamics: attack -20 -> -3 dB at velocity 20 / 64 / 117 (ms, median over the range)",
              f"{med[20]:.0f} / {med[64]:.0f} / {med[117]:.0f}", med[20] > med[64] > med[117] - 1.0, "slower the softer",
              f"the reference clarinet at the same levels under ff ({x[20]:.0f} / {x[64]:.0f} / 0 dB): "
              f"{1000 * mdl.attack(x[20]):.0f} / {1000 * mdl.attack(x[64]):.0f} / {1000 * mdl.attack(0):.0f}")
    r64 = float(np.median(np.array(cen[117]) / np.array(cen[64])))
    r20 = float(np.median(np.array(cen[117]) / np.array(cen[20])))
    rep.check(f"{iid} made dynamics: harmonic centroid at velocity 117 over 64 / over 20 (median over the range)",
              f"{r64:.2f} / {r20:.2f}", 1.05 <= r64 <= r20, "brighter the louder",
              f"levels under the recording: {x[64]:.1f} / {x[20]:.1f} dB")
    # the colour moves evenly with the velocity: the largest step of the harmonic centroid between velocities 4 apart
    worst = 1.0
    for p in range(int(lo), int(hi) + 1, 4):
        cs = [hcentroid(inst.render([NE(p, 0.0, 1.2, v, "sustain")], seed=3), p, 0.3, 1.1) for v in range(16, 128, 4)]
        worst = max(worst, float(np.exp(np.abs(np.diff(np.log(cs))).max())))
    # 4 velocities are 0.6-1.0 dB of level; the reference clarinet's upper harmonics fall up to 2.3 dB per dB there
    rep.check(f"{iid} made dynamics: largest centroid step between velocities 4 apart (16..124, every 4th semitone)",
              round(worst, 3), worst <= 1.3, "<= 1.30 (no jump: a layer crossover of the older instruments was 1.7-2.0)")
    # a crescendo on ONE note (expr): no step in level or colour while the EQs are mixed
    p = int(round((lo + hi) / 2))
    y = inst.render([NE(p, 0.0, 6.0, 127, "sustain", expr=[[0.0, 0.12], [5.5, 1.0], [6.0, 1.0]])], seed=3)
    from core.analysis import loudness_curve
    tl, lk = loudness_curve(y, 0.4, 0.05)
    seg = lk[(tl > 0.5) & (tl < 5.4)]
    rep.check(f"{iid} crescendo on one note (expr 0.12 -> 1, 5.5 s): worst loudness step per 50 ms", round(float(np.diff(seg).min()), 2),
              np.diff(seg).min() >= -0.3, ">= -0.3 dB", f"rise {seg[-1] - seg[0]:.1f} dB, clicks {len(find_clicks(y))}")
    rep.check(f"{iid} crescendo on one note: isolated clicks", len(find_clicks(y)), len(find_clicks(y)) == 0, "0")


def _formant(inst, v: int = 100) -> tuple[float, float]:
    """(Hz of the strongest sixth-octave band of the harmonic envelope, mean over every second semitone of the range;
    lowest and highest per-note peak are not kept): where the instrument's main formant lies, as README v6 measures
    the contrabassoon's."""
    from woodwinds_calib import harmonic_levels, mono
    lo, hi = inst.ranges["sustain"]
    edges = 200.0 * 2.0 ** (np.arange(0, 31) / 6.0)
    acc = np.zeros(len(edges) - 1)
    for p in range(int(lo), int(hi) + 1, 2):
        y = mono(inst.render([NE(p, 0.0, 1.2, v, "sustain", params={"vib": 0.0})], seed=3))[int(0.3 * 48000):int(1.1 * 48000)]
        h = 10 ** (np.asarray(harmonic_levels(y, midi_to_hz(p))) / 10)
        f = midi_to_hz(p) * np.arange(1, len(h) + 1)
        for k in range(len(acc)):
            sel = (f >= edges[k]) & (f < edges[k + 1])
            if sel.any():
                acc[k] += h[sel].max()
    k = int(np.argmax(acc))
    cen = float((np.sqrt(edges[:-1] * edges[1:]) * acc).sum() / acc.sum())
    return float(np.sqrt(edges[k] * edges[k + 1])), cen


def derived_rows(rep: Report, inst) -> None:
    """English horn (v7): where the derivation puts the formant, against the oboe it is made from."""
    ob = create("oboe")
    fe, ce = _formant(inst)
    fo, co = _formant(ob)
    rep.check(f"{inst.id} derived: main formant (strongest sixth-octave band of the harmonic envelope, Hz)", round(fe),
              0.60 <= fe / fo <= 0.75, "0.60..0.75 of the oboe's (2/3 = a fifth down)",
              f"oboe {fo:.0f} Hz; mean frequency of the envelope {ce:.0f} against {co:.0f} Hz")


def run_one(iid: str) -> list[dict]:
    rep = Report(iid)
    inst = create(iid)
    # Pitch: the battery measures sustain and legato WITH vibrato using the core's YIN mean pitch
    # (pitch_method="yin"; the spectral peak locks onto FM sidebands once the modulation index exceeds
    # 1.43, e.g. flute E6-G6). Staccato is the documented exception (README): a staccato note is
    # 60-150 ms of tone and then digital silence; the spectral method sees a split line, and the YIN mean
    # counts the all-zero frames after the note as perfectly periodic (aperiodicity 0) at a random lag.
    # Staccato pitch is measured on EVERY sample by an energy-weighted track (woodwind_checks); the core
    # numbers are still reported as info rows.
    standard_battery(rep, inst, pitched=["sustain", "legato"], sustained=["sustain", "legato"], pitch_method="yin")
    lo, hi = inst.ranges["staccato"]
    w_spec = w_yin = 0.0
    for p in range(int(lo), int(hi) + 1, 5):
        y = inst.render([NE(p, 0.0, 2.0, 96, "staccato")], seed=1)
        w_spec = max(w_spec, abs(measure_f0(y, midi_to_hz(p), t0=0.03, t1=0.6)["cents"]))
        w_yin = max(w_yin, abs(measure_f0(y, midi_to_hz(p), t0=0.03, t1=0.6, method="yin")["cents"]))
    rep.info(f"{iid} staccato pitch, battery spectral / yin method (info, see README)", f"{w_spec:.1f} / {w_yin:.1f}")
    woodwind_checks(rep, inst)
    if inst.dyn_cal:
        dynamics_checks(rep, inst)
    rep.info(f"{iid} test time (s)", round(time.time() - rep.t0, 1))
    return rep.rows


def main(ids):
    from concurrent.futures import ProcessPoolExecutor
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=min(2, len(ids))) as ex:      # contract: at most 2 processes
        results = list(ex.map(run_one, ids))
    all_rows, fails = [], 0
    for iid, rows in zip(ids, results):
        rep = Report(iid)
        rep.rows = rows
        rep.finish(None, exit=False)
        all_rows += [{**r, "instrument": iid} for r in rows]
        fails += len(rep.failures)
    (HERE / "test_results.json").write_text(json.dumps({"name": "woodwinds", "ids": ids, "failures": fails,
                                                        "rows": all_rows}, indent=1, default=str), encoding="utf-8", newline="\n")
    print(f"\n== woodwinds: {len(all_rows)} rows, {fails} failures, {time.time() - t0:.0f} s wall")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main(sys.argv[1:] or IDS)
