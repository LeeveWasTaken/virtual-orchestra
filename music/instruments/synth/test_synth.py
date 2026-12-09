"""Tests for the synth folder: synth_sub, synth_arp, synth_pad (the dark layer) and synth_lead, synth_bass,
synth_keys, synth_strings (the songwriter synths).

    python music/instruments/synth/test_synth.py              (from the repo root; exits 1 on any failure)
    python music/instruments/synth/test_synth.py lead keys    (only these; test_results.json is not rewritten)

core.testkit.standard_battery for each instrument (pitch, loudness calibration and spread, dynamics,
headroom, DC, clicks, release, determinism, playability) plus synth-specific checks:
  * aliasing: strongest non-harmonic component of the highest notes (filter wide open, velocity 127)
    must be < -80 dB re the fundamental; a naive saw is measured as a negative control
  * pitch across several seeds (the per-note drift must never leave +-5 cents)
  * loudness at EVERY semitone with another seed (the calibration must generalise)
  * velocity changes timbre (spectral centroid / harmonic levels), not just level
  * mono compatibility of the stereo arp and pad (fold-down loss overall and per octave band)
  * sub: mono (L == R), band energy 20-60/60-120/120-250 Hz, harmonic levels, no attack overshoot,
    glide and re-articulation junctions without clicks
  * pad: attack and release times, the filter keeps moving on a held chord (evolving)
  * subtle per-note analog variation (not robotic) that stays subtle
  * speed: 120 s of dense writing per instrument
The songwriter synths, for EVERY named sound: pitch with the modulation off (every 6 semitones), level at every
semitone, loudness rising at each of 8 velocities in 3 registers (no step down), velocity changing the tone,
the alias floor over the WHOLE range (every 6 semitones, wide open) and in the attack, note-off clicks and
release re-swell over the range. Then per instrument:
  * lead: vibrato that comes in on held notes (and can be switched off), glide, slurred against re-struck
    notes, lines with a change of sound on every note, bend, mono
  * bass: the filter pluck, the octave-below sine and where it stops, nothing infrasonic, accents, slide
  * keys: decay while held (longer in the bass), release, expression, the FM partials (tine, bell), tremolo,
    chords in stereo and mono, limiter
  * strings: the ensemble (pitch unmoved, upper partials shimmer, still without it), attack and release,
    expression opening the filter, chords in stereo and mono, limiter
Writes test_results.json next to this file.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402

from core import SEC_PER_BEAT, SR  # noqa: E402
from core.analysis import (click_score, find_clicks, lufs_momentary_max, measure_f0,  # noqa: E402
                           pitch_track_yin, release_report, spectral_centroid)
from core.events import NoteEvent  # noqa: E402
from core.instrument import PlayabilityError  # noqa: E402
from core.testkit import Report, standard_battery  # noqa: E402
from core.theory import midi_to_hz, midi_to_name  # noqa: E402

import instrument as I  # noqa: E402
from synth_analysis import (alias_floor, harmonic_levels, mono_compat, naive_saw,  # noqa: E402
                            onset_overshoot_db, release_rise_db, sub_bands)

ALIAS_LIMIT_DB = -80.0


def stft_centroid(y, t0, t1, win=0.2, hop=0.1):
    m = y.mean(axis=1)
    out = []
    t = t0
    while t + win <= t1:
        out.append(spectral_centroid(m[int(t * SR):int((t + win) * SR)]))
        t += hop
    return np.array(out)


def hf_share_db(y, t0, t1, f_split):
    from scipy import signal as sg
    m = y[int(t0 * SR):int(t1 * SR)].mean(axis=1)
    f, p = sg.periodogram(m * np.hanning(len(m)), SR)
    return float(10 * np.log10(p[f >= f_split].sum() / p.sum()))


def common_checks(rep: Report, inst, art: str, alias_notes: list[int], alias_params: dict, alias_seg: tuple,
                  alias_dur: float):
    lo, hi = inst.ranges[art]
    # --- aliasing ---------------------------------------------------------------------------------------
    worst = -999.0
    for p in alias_notes:
        for vel in (96, 127):
            y = inst.render([NoteEvent(p, 0.0, alias_dur, vel, art, params=alias_params)], seed=3)
            r = alias_floor(y, midi_to_hz(p), *alias_seg)
            worst = max(worst, r["floor_db"])
            rep.check(f"alias floor {midi_to_name(p)} vel{vel}", round(r["floor_db"], 1), r["floor_db"] < ALIAS_LIMIT_DB,
                      f"< {ALIAS_LIMIT_DB} dB re f0", f"worst at {r['at_hz']:.0f} Hz")
    rep.info("alias floor worst (dB re fundamental)", round(worst, 1))
    # --- pitch robustness across seeds ----------------------------------------------------------------------
    wc = 0.0
    for p in range(int(lo), int(hi) + 1, 4):
        for sd in (4, 5, 6):
            y = inst.render([NoteEvent(p, 0.0, 2.0, 96, art)], seed=sd)
            wc = max(wc, abs(measure_f0(y, midi_to_hz(p), t0=0.12, t1=2.0)["cents"]))
    rep.check("pitch worst |cents|, every 4 st x 3 seeds", round(wc, 2), wc <= 5.0, "<= 5 cents")
    # --- loudness at every semitone with another seed ---------------------------------------------------------
    vals = {}
    for p in range(int(lo), int(hi) + 1):
        vals[p] = lufs_momentary_max(inst.render([NoteEvent(p, 0.0, 2.0, 96, art)], seed=9))
    v = np.array(list(vals.values()))
    rep.check("loudness spread, every semitone, seed 9", round(float(v.max() - v.min()), 2), v.max() - v.min() <= 6.0,
              "<= 6 dB", f"min {midi_to_name(min(vals, key=vals.get))} {v.min():.1f} / max {midi_to_name(max(vals, key=vals.get))} {v.max():.1f}")
    rep.info("loudness median vel96 (LUFS M max)", round(float(np.median(v)), 2))
    # --- variation: the same note repeated is not a copy, but stays subtle ---------------------------------
    mid = int(round((lo + hi) / 2))
    # 10 repeats of one note in one render. Per-note level in 5 harmonic bands (h1, h2, h3-4, h5-8, h9+):
    # the std across notes must show life (> 0.1 dB somewhere) but stay subtle (<= 3 dB in every band).
    # (the pad needs long, separated notes: its 2.6 s release would otherwise overlap the next window)
    dur, gap, w0, w1 = (2.5, 5.6, 1.5, 2.4) if art == "pad" else (0.5, 0.6, 0.05, 0.45)
    K = 10
    rep_notes = [NoteEvent(mid, gap * k, dur, 96, art) for k in range(K)]
    y = inst.render(rep_notes, seed=12)
    f0 = midi_to_hz(mid)
    from scipy import signal as sg
    B = []
    for k in range(1, K):
        m = y[int((gap * k + w0) * SR):int((gap * k + w1) * SR)].mean(axis=1)
        f, P = sg.periodogram(m * np.hanning(len(m)), SR)
        B.append([10 * np.log10(P[(f >= a * f0) & (f < b * f0)].sum() + 1e-30)
                  for a, b in ((0.5, 1.5), (1.5, 2.5), (2.5, 4.5), (4.5, 8.5), (8.5, 30.0))])
    bs = np.array(B).std(axis=0)
    if art == "sub":   # a sine has no timbre to vary: its life is the pitch drift
        cs = [measure_f0(y[int((gap * k + 0.1) * SR):int((gap * k + 0.5) * SR)], f0, t0=0.0, t1=0.4)["cents"] for k in range(1, K)]
        cvar = float(np.std(cs))
        rep.check("per-note variation: f0 std cents (repeated note)", round(cvar, 2), 0.1 <= cvar <= 2.0, "0.1..2 cents",
                  "analog drift: alive, not out of tune")
    else:
        rep.check("per-note variation: band-level std, max over bands (dB)", round(float(bs.max()), 2),
                  0.1 <= bs.max() <= 3.0, "0.1..3 dB", "h1/h2/h3-4/h5-8/h9+ = " + "/".join(f"{v:.1f}" for v in bs))
    lv = [lufs_momentary_max(y[int(gap * k * SR):int((gap * k + dur) * SR)]) for k in range(1, K)]
    rep.check("per-note variation: level spread dB (repeated note)", round(float(np.ptp(lv)), 2), float(np.ptp(lv)) <= 2.0, "<= 2 dB")
    # --- release: no re-swell anywhere in the range (5 pitches x 3 seeds). Period-synchronous RMS window
    # (synth_analysis.release_rise_db); the core 10 ms window reads the waveform of notes below ~80 Hz
    # as re-swells, so its value at the lowest note is reported for transparency only
    worst = 0.0
    for p in np.linspace(lo, hi, 5).round().astype(int):
        for sd in (7, 8, 9):
            y = inst.render([NoteEvent(int(p), 0.0, 1.0, 100, art)], seed=sd)
            worst = max(worst, release_rise_db(y, 1.0, midi_to_hz(int(p))))
    rep.check("release: worst re-swell, 5 pitches x 3 seeds", round(worst, 2), worst < 4.0, "< 4 dB")
    y = inst.render([NoteEvent(int(lo), 0.0, 1.0, 100, art)], seed=7)
    rep.info(f"release: core 10 ms metric at {midi_to_name(int(lo))} (window < 1 period)", round(release_report(y, 1.0)["max_rise_db"], 2))
    # --- seed changes the drift (deterministic per seed, but not frozen) ---------------------------------
    a = inst.render(rep_notes[:2], seed=1)
    b = inst.render(rep_notes[:2], seed=2)
    rep.check("different seed -> different drift", bool(not np.array_equal(a, b)), not np.array_equal(a, b))


def mono_identity(rep: Report, iid: str, notes: list[NoteEvent]):
    """The bus widener must not change the mono fold-down at all: (L+R)/2 with width 1 == with width 0."""
    a = I.INSTRUMENTS[iid](width=1.0, limiter=False).render(notes, seed=5).astype(np.float64)
    b = I.INSTRUMENTS[iid](width=0.0, limiter=False).render(notes, seed=5).astype(np.float64)
    ma, mb = a.mean(axis=1), b.mean(axis=1)
    err = float(20 * np.log10(np.max(np.abs(ma - mb)) / np.max(np.abs(mb)) + 1e-30))
    rep.check("widener leaves the mono fold-down unchanged (max diff dB re peak)", round(err, 1), err < -100.0, "< -100 dB",
              "float32 rounding only")


def speed_check(rep: Report, inst, notes: list[NoteEvent], label: str):
    inst.render(notes[:4], seed=0)            # warm-up (numba cache load)
    t0 = time.time()
    y = inst.render(notes, seed=0)
    dt = time.time() - t0
    rep.check(f"render speed: {label}", round(dt, 2), dt < 30.0, "< 30 s for 120 s of music",
              f"{len(notes)} notes, {len(y) / SR:.0f} s audio")
    return y


# ============================================================================================= SUB
def test_sub() -> Report:
    rep = Report("synth_sub")
    inst = I.INSTRUMENTS["synth_sub"]()
    standard_battery(rep, inst, pitched=["sub", "sustain", "legato"], sustained=["sub", "sustain", "legato"],
                     reference_art="sub")
    common_checks(rep, inst, "sub", [55, 48, 36, 24], {}, (0.3, 2.8), 3.0)
    # mono
    y = inst.render([NoteEvent(38, 0.0, 1.0, 100, "sub"), NoteEvent(45, 1.0, 1.0, 100, "sub")], seed=1)
    rep.check("mono: L == R", bool(np.array_equal(y[:, 0], y[:, 1])), bool(np.array_equal(y[:, 0], y[:, 1])))
    # band energy, harmonic levels, overshoot per register
    for p in (26, 38, 45, 50):
        y = inst.render([NoteEvent(p, 0.0, 2.0, 96, "sub")], seed=2)
        b = sub_bands(y)
        rep.info(f"bands {midi_to_name(p)} 20-60/60-120/120-250 dB",
                 f"{b['20_60']:.1f}/{b['60_120']:.1f}/{b['120_250']:.1f}", f"below 20 Hz {b['below_20']:.1f}, above 250 {b['above_250']:.1f}")
        rep.check(f"no infrasonic energy {midi_to_name(p)}", round(b["below_20"], 1), b["below_20"] < -35.0, "< -35 dB re total")
        h = harmonic_levels(y, midi_to_hz(p), 0.3, 1.9, 3)
        rep.check(f"2nd harmonic {midi_to_name(p)} vel96", round(h[0], 1), -20.0 <= h[0] <= -8.0, "-20..-8 dB re f0")
        rep.check(f"3rd harmonic {midi_to_name(p)} vel96", round(h[1], 1), -30.0 <= h[1] <= -14.0, "-30..-14 dB re f0")
        ov = onset_overshoot_db(y, 0.0, 2.0, midi_to_hz(p))
        rep.check(f"no attack overshoot {midi_to_name(p)}", round(ov, 2), ov < 0.5, "< 0.5 dB")
    # attack time (10 -> 90 % of the settled envelope)
    y = inst.render([NoteEvent(38, 0.2, 1.5, 96, "sub")], seed=2)[:, 0]
    env = np.sqrt(np.convolve(y ** 2, np.ones(480) / 480, mode="same"))
    st = np.median(env[int(1.0 * SR):int(1.6 * SR)])
    t10 = np.argmax(env > 0.1 * st) / SR
    t90 = np.argmax(env > 0.9 * st) / SR
    rep.check("soft attack 10-90 % (ms)", round((t90 - t10) * 1000, 1), 15.0 <= (t90 - t10) * 1000 <= 90.0, "15..90 ms")
    # velocity opens the tone
    hs = harmonic_levels(inst.render([NoteEvent(38, 0.0, 2.0, 30, "sub")], seed=2), midi_to_hz(38), 0.3, 1.9, 2)
    hl = harmonic_levels(inst.render([NoteEvent(38, 0.0, 2.0, 127, "sub")], seed=2), midi_to_hz(38), 0.3, 1.9, 2)
    rep.check("velocity timbre: 2nd harmonic vel127 - vel30", round(hl[0] - hs[0], 1), hl[0] - hs[0] >= 6.0, ">= 6 dB")
    # glide
    y = inst.render([NoteEvent(38, 0.0, 1.0, 96, "sub"), NoteEvent(45, 1.0, 1.2, 96, "sub", params={"glide": 0.25})], seed=2)
    from scipy.signal import butter, hilbert, sosfiltfilt
    m = sosfiltfilt(butter(8, 120.0, "low", fs=SR, output="sos"), y[:, 0])     # fundamental only
    ph = np.unwrap(np.angle(hilbert(m)))
    fi = np.diff(ph) * SR / (2 * np.pi)
    fmid = float(np.median(fi[int(1.11 * SR):int(1.14 * SR)]))
    f_lo, f_hi = midi_to_hz(38), midi_to_hz(45)
    rep.check("glide: frequency mid-glide between the notes (Hz)", round(fmid, 1), f_lo * 1.05 < fmid < f_hi * 0.95,
              f"{f_lo:.1f} < f < {f_hi:.1f}")
    c_end = measure_f0(y[int(1.4 * SR):int(2.2 * SR)], f_hi, t0=0.0, t1=0.8)["cents"]
    rep.check("glide: lands in tune (cents)", round(c_end, 2), abs(c_end) <= 5.0, "|c| <= 5")
    rep.check("glide: junction click", round(click_score(y, 1.0), 2), click_score(y, 1.0) < 12.0, "< 12 dB")
    fs_ = np.convolve(fi, np.ones(720) / 720, mode="same")[int(1.0 * SR):int(1.25 * SR):48]
    fmono = bool(np.all(np.diff(fs_) > -0.05))
    rep.check("glide: monotonic rise", bool(fmono), bool(fmono))
    # re-articulated repeated notes and a gap
    y = inst.render([NoteEvent(38, 0.0, 0.5, 96, "sub"), NoteEvent(38, 0.5, 0.5, 96, "sub"),
                     NoteEvent(41, 1.2, 0.5, 96, "sub"), NoteEvent(36, 1.7, 0.6, 110, "legato")], seed=2)
    for tt in (0.5, 1.0, 1.2, 1.7, 2.3):
        sc = click_score(y, tt)
        rep.check(f"click at boundary t={tt}", round(sc, 2), sc < 12.0, "< 12 dB")
    rep.check("find_clicks on a bass line", len(find_clicks(y)), len(find_clicks(y)) == 0, "0")
    # speed + dense line band balance
    rng = np.random.default_rng(5)
    line = [38, 38, 45, 38, 34, 34, 41, 34, 31, 31, 38, 31, 33, 33, 40, 37]
    notes = []
    t = 0.0
    while t < 120.0:
        for p in line:
            notes.append(NoteEvent(p, t, SEC_PER_BEAT / 2 * 0.9, 90 + int(rng.integers(-8, 9)), "sub"))
            t += SEC_PER_BEAT / 2
    y = speed_check(rep, inst, notes, "sub 8ths")
    b = sub_bands(y)
    rep.info("bands bass line 20-60/60-120/120-250 dB", f"{b['20_60']:.1f}/{b['60_120']:.1f}/{b['120_250']:.1f}")
    return rep


# ============================================================================================= ARP
def arp_pattern(bars: int = 4, t0: float = 0.0, vel: float = 92) -> list[NoteEvent]:
    chords = [[62, 65, 69], [58, 62, 65], [55, 58, 62], [57, 61, 64]]       # Dm Bb Gm A
    out = []
    s16 = SEC_PER_BEAT / 4
    for b in range(bars):
        c = chords[b % 4]
        tones = [c[0], c[1], c[2], c[0] + 12, c[1] + 12, c[2] + 12, c[0] + 24]
        seq = tones + tones[-2:0:-1] + tones[:2]
        for k in range(16):
            acc = 1.0 if k % 4 == 0 else (0.86 if k % 2 == 0 else 0.76)
            out.append(NoteEvent(seq[k % len(seq)], t0 + (b * 16 + k) * s16, s16 * 0.9, vel * acc, "arp"))
    return out


def test_arp() -> Report:
    rep = Report("synth_arp")
    inst = I.INSTRUMENTS["synth_arp"]()
    standard_battery(rep, inst, pitched=["arp"], sustained=[], reference_art="arp")
    common_checks(rep, inst, "arp", [96, 93, 90, 84, 72], {"cutoff": 8.0}, (1.2, 2.9), 3.0)
    # negative control: the same detector on a naive (aliasing) saw must see the folded partials
    nf = alias_floor(naive_saw(midi_to_hz(96), 1.5), midi_to_hz(96), 0.2, 1.4)["floor_db"]
    rep.check("alias detector sensitivity: naive saw C7", round(nf, 1), nf > -60.0, "> -60 dB (must detect)")
    # the bright attack (filter envelope open, shimmer present) must be alias-free too
    w = -999.0
    for p in (96, 91, 86):
        y = inst.render([NoteEvent(p, 0.0, 1.0, 127, "arp", params={"cutoff": 8.0, "shimmer": 2.0})], seed=3)
        w = max(w, alias_floor(y, midi_to_hz(p), 0.03, 0.5)["floor_db"])
    rep.check("alias floor attack segment (cutoff x8, shimmer x2)", round(w, 1), w < ALIAS_LIMIT_DB, f"< {ALIAS_LIMIT_DB} dB")
    # velocity opens the filter (timbre, not only level)
    cs = spectral_centroid(inst.render([NoteEvent(72, 0.0, 0.4, 30, "arp")], seed=2))
    cl = spectral_centroid(inst.render([NoteEvent(72, 0.0, 0.4, 120, "arp")], seed=2))
    rep.check("velocity timbre: centroid vel120 / vel30", round(cl / cs, 2), cl / cs >= 1.4, ">= 1.4")
    # pluck: bright attack that closes
    y = inst.render([NoteEvent(60, 0.0, 1.0, 100, "arp")], seed=2)
    hf0 = hf_share_db(y, 0.005, 0.045, 5 * midi_to_hz(60))
    hf1 = hf_share_db(y, 0.25, 0.45, 5 * midi_to_hz(60))
    rep.check("filter envelope: share above 5 f0, attack - body (dB)", round(hf0 - hf1, 1), hf0 - hf1 >= 8.0, ">= 8 dB",
              f"attack {hf0:.1f} dB, body {hf1:.1f} dB")
    # the 16th pattern: mono compatibility, clicks only at onsets
    notes = arp_pattern(4)
    y = inst.render(notes, seed=1)
    mc = mono_compat(y)
    rep.check("mono fold-down loss (pattern)", round(mc["drop_db"], 2), mc["drop_db"] <= 1.5, "<= 1.5 dB")
    rep.check("mono fold-down worst octave band", round(mc["worst_band_drop_db"], 2), mc["worst_band_drop_db"] <= 3.0, "<= 3 dB")
    rep.check("stereo: L/R correlation", round(mc["corr"], 3), 0.2 <= mc["corr"] <= 0.995, "0.2..0.995 (wide, never anti-phase)")
    rep.check("stereo: side/mid energy dB", round(mc["side_db"], 1), -16.0 <= mc["side_db"] <= -3.0, "-16..-3 dB (audibly wide)")
    mono_identity(rep, "synth_arp", notes)
    # (core find_clicks is not used here: a band-limited saw below ~400 Hz concentrates its HF in one edge
    # per period, which 1 ms frames see as a regular train of "spikes"; click_score at the boundaries is
    # the meaningful check)
    scs = [click_score(y, e.end) for e in notes]
    worst = float(max(scs))
    rep.check("pattern: worst note-off click score (64 notes)", round(worst, 2), worst < 12.0, "< 12 dB",
              f"at t={notes[int(np.argmax(scs))].end:.2f}")
    # speed: 120 s of 16ths with 2-note doubling every beat (4-voice overlaps in the tails)
    notes = []
    t = 0.0
    while t < 120.0:
        for e in arp_pattern(4, t):
            notes.append(e)
        t += 4 * 4 * SEC_PER_BEAT
    notes = [e for e in notes if e.start < 120.0]
    notes += [NoteEvent(e.pitch + 12 if e.pitch + 12 <= 96 else e.pitch - 12, e.start, e.duration, e.velocity * 0.8, "arp")
              for e in notes[::4]]
    speed_check(rep, inst, notes, "arp 16ths + doubling")
    return rep


# ============================================================================================= PAD
def test_pad() -> Report:
    rep = Report("synth_pad")
    inst = I.INSTRUMENTS["synth_pad"]()
    standard_battery(rep, inst, pitched=["pad"], sustained=["pad"], reference_art="pad")
    common_checks(rep, inst, "pad", [84, 81, 78, 72], {"cutoff": 8.0}, (1.6, 3.4), 3.5)
    # attack and release times
    y = inst.render([NoteEvent(57, 0.0, 4.0, 96, "pad")], seed=2)
    m = y.mean(axis=1)
    env = np.sqrt(np.convolve(m ** 2, np.ones(2400) / 2400, mode="same"))
    st = np.median(env[int(2.5 * SR):int(3.8 * SR)])
    t3 = np.argmax(env > st * 10 ** (-3 / 20)) / SR
    rep.check("attack: time to -3 dB of sustain (s)", round(t3, 2), 0.5 <= t3 <= 2.0, "0.5..2.0 s")
    r = release_report(y, 4.0)
    rep.check("release: t60 (s)", r["t60_s"], r["t60_s"] is not None and 1.0 <= r["t60_s"] <= inst.tail, f"1.0..{inst.tail} s")
    # velocity -> cutoff
    cs = spectral_centroid(inst.render([NoteEvent(57, 0.0, 2.5, 30, "pad")], seed=2)[int(1.5 * SR):int(2.5 * SR)])
    cl = spectral_centroid(inst.render([NoteEvent(57, 0.0, 2.5, 120, "pad")], seed=2)[int(1.5 * SR):int(2.5 * SR)])
    rep.check("velocity timbre: centroid vel120 / vel30", round(cl / cs, 2), cl / cs >= 1.3, ">= 1.3")
    # an expression swell opens the filter too
    y = inst.render([NoteEvent(57, 0.0, 6.0, 120, "pad", expr=[[0, 0.25], [5.5, 1.0]])], seed=2)
    c_a = spectral_centroid(y[int(1.5 * SR):int(2.5 * SR)])
    c_b = spectral_centroid(y[int(5.0 * SR):int(6.0 * SR)])
    rep.check("expression swell: centroid end / start", round(c_b / c_a, 2), c_b / c_a >= 1.2, ">= 1.2")
    # held chord: mono compatibility and slow evolution of the filter
    chord = [NoteEvent(p, 0.0, 12.0, 90, "pad") for p in (38, 45, 50, 53, 57, 60, 64, 69)]
    y = inst.render(chord, seed=3)
    mc = mono_compat(y[: int(12 * SR)])
    rep.check("mono fold-down loss (8-note chord)", round(mc["drop_db"], 2), mc["drop_db"] <= 1.5, "<= 1.5 dB")
    rep.check("mono fold-down worst octave band", round(mc["worst_band_drop_db"], 2), mc["worst_band_drop_db"] <= 3.0, "<= 3 dB")
    rep.check("stereo: L/R correlation", round(mc["corr"], 3), 0.2 <= mc["corr"] <= 0.97, "0.2..0.97 (wide, never anti-phase)")
    rep.check("stereo: side/mid energy dB", round(mc["side_db"], 1), -16.0 <= mc["side_db"] <= -3.0, "-16..-3 dB (audibly wide)")
    mono_identity(rep, "synth_pad", chord)
    cen = stft_centroid(y, 2.5, 11.5, 0.5, 0.25)
    mv = float(np.std(cen) / np.mean(cen) * 100)
    rep.check("evolving: centroid movement on a held chord (std %)", round(mv, 2), 2.0 <= mv <= 25.0, "2..25 %")
    rep.check("held chord: no clicks", len(find_clicks(y)), len(find_clicks(y)) == 0, "0")
    # limiter engagement at the battery's ff chord
    lo, hi = inst.ranges["pad"]
    midp = int(round((lo + hi) / 2))
    ff = [NoteEvent(p, 0.0, 2.0, 127, "pad") for p in (midp - 12, midp - 5, midp, midp + 4, midp + 7, midp + 12, midp + 16, midp + 19)]
    inst.render(ff, seed=4)
    rep.info("safety limiter gain reduction, 8-note ff chord (dB)", round(inst.last_limiter_gr_db, 2))
    for vel in (64, 96, 127):
        inst.render([NoteEvent(p, 0.0, 4.0, vel, "pad") for p in (38, 45, 50, 53, 57, 60, 64, 69)], seed=3)
        rep.info(f"safety limiter gain reduction, 8-note chord vel{vel} (dB)", round(inst.last_limiter_gr_db, 2))
    inst.render([NoteEvent(p, 0.0, 4.0, 90, "pad") for p in (38, 45, 50, 57, 62, 65)], seed=3)
    rep.check("safety limiter idle on a 6-note mf chord (vel 90)", round(inst.last_limiter_gr_db, 2), inst.last_limiter_gr_db == 0.0, "0 dB")
    # speed: 48 bars of 8-voice chords
    prog = [[38, 45, 50, 53, 57, 62, 65, 69], [46, 50, 53, 58, 62, 65, 70, 74], [43, 50, 55, 58, 62, 67, 70, 74],
            [45, 49, 52, 57, 61, 64, 69, 73]]
    notes = [NoteEvent(p, b * 2.5, 2.45, 84, "pad") for b in range(48) for p in prog[b % 4]]
    speed_check(rep, inst, notes, "pad 48 bars x 8 voices")
    return rep


# =================================================================================== the songwriter synths
# synth_lead, synth_bass, synth_keys, synth_strings. Each of their named sounds gets the same rows
# (song_sound_checks): pitch, level over the range, velocity steps, velocity timbre, aliasing over the whole
# range, note-off clicks, release; then the checks of what is special about each instrument.
VELS = [20, 36, 50, 64, 78, 92, 108, 127]                       # the grid of music/tools/dynamic_tables.py
STILL = {"vibrato": 0.0, "tremolo": 0.0, "ensemble": 0.0}       # modulation off: for strict spectral measurements
OPEN = {"cutoff": 8.0, "bright": 2.0}                           # filter wide open, FM index doubled


def _one(inst, p, dur, vel, art="sustain", seed=1, t=0.0, **params):
    return inst.render([NoteEvent(p, t, dur, vel, art, params=params)], seed=seed)


def _level_db(y, t0, t1):
    seg = np.asarray(y[int(t0 * SR):int(t1 * SR)], dtype=np.float64)
    return float(10 * np.log10(np.mean(seg ** 2) + 1e-30))


def _partial_db(y, f_hz, t0, t1, ref_hz):
    """Level of the spectral peak at f_hz relative to the one at ref_hz (dB), Kaiser window."""
    m = np.asarray(y[int(t0 * SR):int(t1 * SR)], dtype=np.float64).mean(axis=1)
    w = np.kaiser(len(m), 14.0)
    nfft = 1 << int(np.ceil(np.log2(len(m) * 4)))
    S = np.abs(np.fft.rfft(m * w, nfft))
    f = np.fft.rfftfreq(nfft, 1.0 / SR)
    half = max(6.0 * SR / len(m), 0.01 * f_hz)

    def pk(fr):
        return S[(f > fr - half) & (f < fr + half)].max()
    return float(20 * np.log10(pk(f_hz) / pk(ref_hz) + 1e-30))


def _unknown_sound(rep: Report, inst):
    try:
        inst.render([NoteEvent(60, 0.0, 0.5, 90, "sustain", params={"sound": "no such sound"})])
        ok = False
    except PlayabilityError:
        ok = True
    rep.check("unknown sound name rejected", ok, ok, "PlayabilityError")


def _glide_check(rep, inst, p0, p1, lp_hz, **params):
    """A slurred note with a written 0.25 s glide: the fundamental travels between the notes, rises
    monotonically, lands in tune, and the junction does not click."""
    from scipy.signal import butter, hilbert, sosfiltfilt
    y = inst.render([NoteEvent(p0, 0.0, 1.0, 96, "sustain", params=dict(params)),
                     NoteEvent(p1, 1.0, 1.2, 96, "legato", params=dict(params, glide=0.25))], seed=2)
    m = sosfiltfilt(butter(8, lp_hz, "low", fs=SR, output="sos"), y[:, 0].astype(np.float64))     # fundamental only
    fi = np.diff(np.unwrap(np.angle(hilbert(m)))) * SR / (2 * np.pi)
    fmid = float(np.median(fi[int(1.11 * SR):int(1.14 * SR)]))
    f_lo, f_hi = midi_to_hz(p0), midi_to_hz(p1)
    rep.check("glide: frequency mid-glide between the notes (Hz)", round(fmid, 1), f_lo * 1.05 < fmid < f_hi * 0.95,
              f"{f_lo:.1f} < f < {f_hi:.1f}")
    c_end = measure_f0(y[int(1.4 * SR):int(2.2 * SR)], f_hi, t0=0.0, t1=0.8)["cents"]
    rep.check("glide: lands in tune (cents)", round(c_end, 2), abs(c_end) <= 2.0, "|c| <= 2")
    sc = click_score(y, 1.0)
    rep.check("glide: junction click", round(sc, 2), sc < 12.0, "< 12 dB")
    w = int(4 * SR / f_lo)
    fs_ = np.convolve(fi, np.ones(w) / w, mode="same")[int(1.0 * SR):int(1.25 * SR):48]
    rep.check("glide: monotonic rise", bool(np.all(np.diff(fs_) > -0.05)), bool(np.all(np.diff(fs_) > -0.05)))


def song_sound_checks(rep: Report, iid: str, snd: str, target: float = -20.0, base: int = 1, timbre: str = "centroid",
                      timbre_min: float = 1.2, attack_guard_hz: float = 60.0):
    """The rows every named sound gets. base: the partials are multiples of f0 / base (2: an octave-below
    oscillator, or the bell's 2 : 7 pair). timbre: how "velocity changes the tone" is measured: "centroid"
    (ratio vel 120 / vel 30), "h3" (3rd harmonic re the fundamental, dB) or "attack" (share above 5 f0 in the
    first 150 ms, dB). attack_guard_hz: in the attack the envelopes (amplitude, filter, FM index) modulate
    every partial, which widens its line by some tens of Hz (measured: the residue sits 18-30 Hz beside the
    fundamental and is gone with the envelope switched off; a folded partial would land anywhere). The
    attack-segment row therefore widens its windows by this much and uses notes from C4 up, whose partials
    lie far enough apart; 150 Hz for the acid bass, whose resonance sweeps past the partials."""
    inst = I.INSTRUMENTS[iid](sound=snd)
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    mid = (lo + hi) // 2
    tag = f"[{snd}] "
    # --- pitch, modulation off -----------------------------------------------------------------------
    wc = 0.0
    for k, p in enumerate(range(lo, hi + 1, 6)):
        y = _one(inst, p, 2.0, 96, seed=4 + k % 3, **STILL)
        wc = max(wc, abs(measure_f0(y, midi_to_hz(p), t0=0.12, t1=2.0)["cents"]))
    rep.check(tag + "pitch worst |cents|, every 6 st, 3 seeds (modulation off)", round(wc, 2), wc <= 2.0, "<= 2 cents",
              "includes the per-note drift of +-0.8 cents")
    # --- level at every semitone -----------------------------------------------------------------------
    vals = {p: lufs_momentary_max(_one(inst, p, 2.0, 96, seed=9)) for p in sorted(set(range(lo, hi + 1, 2)) | {hi})}
    v = np.array(list(vals.values()))
    rep.check(tag + "loudness spread, every 2nd semitone (on and between the calibration points), seed 9", round(float(v.max() - v.min()), 2), v.max() - v.min() <= 6.0, "<= 6 dB",
              f"min {midi_to_name(min(vals, key=vals.get))} {v.min():.1f} / max {midi_to_name(max(vals, key=vals.get))} {v.max():.1f}")
    med = float(np.median(v))
    rep.check(tag + "level vel96, median over the range (LUFS M max)", round(med, 2), abs(med - target) <= 2.0, f"{target}+-2")
    # --- velocity: loudness rises at every step, and the tone changes ------------------------------------------
    steps, spans = [], []
    for p in sorted({int(round(lo + f * (hi - lo))) for f in (0.25, 0.5, 0.75)}):
        t = [lufs_momentary_max(_one(inst, p, 2.0, vel)) for vel in VELS]
        steps += list(np.diff(t))
        spans.append(t[-1] - t[0])
    rep.check(tag + "velocity steps: smallest rise, 8 velocities x 3 registers (dB)", round(float(min(steps)), 2), min(steps) > 0.0,
              "> 0 dB (no step down)", "vel20 -> vel127 low/mid/high: " + "/".join(f"{s:.1f}" for s in spans) + " dB")
    ys, yl = _one(inst, mid, 2.0, 30, seed=2, **STILL), _one(inst, mid, 2.0, 120, seed=2, **STILL)
    if timbre == "h3":
        d = harmonic_levels(yl, midi_to_hz(mid), 0.3, 1.9, 3)[1] - harmonic_levels(ys, midi_to_hz(mid), 0.3, 1.9, 3)[1]
        rep.check(tag + "velocity timbre: 3rd harmonic vel120 - vel30 (dB)", round(d, 1), d >= timbre_min, f">= {timbre_min} dB")
    elif timbre == "attack":
        d = hf_share_db(yl, 0.005, 0.155, 5 * midi_to_hz(mid)) - hf_share_db(ys, 0.005, 0.155, 5 * midi_to_hz(mid))
        rep.check(tag + "velocity timbre: share above 5 f0 in the attack, vel120 - vel30 (dB)", round(d, 1), d >= timbre_min, f">= {timbre_min} dB")
    else:
        r = spectral_centroid(yl[: SR]) / spectral_centroid(ys[: SR])
        rep.check(tag + "velocity timbre: centroid vel120 / vel30", round(r, 2), r >= timbre_min, f">= {timbre_min}")
    # --- aliasing over the whole range (filter wide open, FM index doubled, velocity 127) ------------------------
    worst, at = -999.0, ""
    for p in sorted(set(range(lo, hi + 1, 6)) | {hi - 3, hi}):
        r = alias_floor(_one(inst, p, 3.0, 127, seed=3, **STILL, **OPEN), midi_to_hz(p), 1.2, 2.9, base_hz=midi_to_hz(p) / base)
        if r["floor_db"] > worst:
            worst, at = r["floor_db"], f"worst at {midi_to_name(p)}, {r['at_hz']:.0f} Hz"
    rep.check(tag + "alias floor, whole range every 6 st, vel 127, wide open (dB re f0)", round(worst, 1), worst < ALIAS_LIMIT_DB,
              f"< {ALIAS_LIMIT_DB} dB", at)
    for p in (hi - 3, hi):
        r = alias_floor(_one(inst, p, 3.0, 96, seed=3, **STILL, **OPEN), midi_to_hz(p), 1.2, 2.9, base_hz=midi_to_hz(p) / base)
        rep.check(tag + f"alias floor {midi_to_name(p)} vel96", round(r["floor_db"], 1), r["floor_db"] < ALIAS_LIMIT_DB,
                  f"< {ALIAS_LIMIT_DB} dB re f0", f"worst at {r['at_hz']:.0f} Hz")
    w = max(alias_floor(_one(inst, p, 1.0, 127, seed=3, **STILL, **OPEN), midi_to_hz(p), 0.03, 0.5, base_hz=midi_to_hz(p) / base,
                        guard_hz=attack_guard_hz)["floor_db"] for p in ((hi, hi - 2, hi - 5) if attack_guard_hz > 100 else (hi, hi - 5, max(mid, 60))))
    rep.check(tag + f"alias floor, attack segment, windows +{attack_guard_hz:.0f} Hz (dB re f0)", round(w, 1), w < ALIAS_LIMIT_DB,
              f"< {ALIAS_LIMIT_DB} dB", "the envelopes of the attack widen each partial's line")
    # --- clicks and release over the range ----------------------------------------------------------------------
    scs = [click_score(_one(inst, p, 1.0, 100, seed=6, t=0.2), 1.2) for p in (lo, lo + 7, mid, hi - 7, hi)]
    rep.check(tag + "worst note-off click score, 5 pitches (dB)", round(float(max(scs)), 2), max(scs) < 12.0, "< 12 dB")
    worst = 0.0
    for p in np.linspace(lo, hi, 5).round().astype(int):
        for sd in (7, 8):
            worst = max(worst, release_rise_db(_one(inst, int(p), 1.0, 100, seed=sd), 1.0, midi_to_hz(int(p))))
    rep.check(tag + "release: worst re-swell, 5 pitches x 2 seeds", round(worst, 2), worst < 4.0, "< 4 dB")


def _line_checks(rep: Report, inst, notes: list[NoteEvent], label: str):
    """A monophonic line: click score at every boundary (note starts after a connection, ends, slurs)."""
    y = inst.render(notes, seed=2)
    times = sorted({round(e.end, 4) for e in notes} | {round(e.start, 4) for e in notes[1:]})
    scs = [click_score(y, t) for t in times]
    rep.check(f"{label}: worst click score at {len(times)} boundaries (dB)", round(float(max(scs)), 2), max(scs) < 12.0, "< 12 dB",
              f"at t={times[int(np.argmax(scs))]:.2f}")
    n = len(find_clicks(y))
    rep.check(f"{label}: find_clicks", n, n == 0, "0")
    return y


def _repeat_checks(rep: Report, iid: str, pitches: tuple, dur: float, gap: float):
    """Ten repeats of one note, for every sound, low and middle: alive (the level is not a copy), subtle
    (within 2 dB)."""
    K_ = 10
    for snd in I.INSTRUMENTS[iid]().SOUNDS:
        inst = I.INSTRUMENTS[iid](sound=snd)
        worst, least = 0.0, 99.0
        for p in pitches:
            notes = [NoteEvent(p, gap * k, dur, 96, "sustain") for k in range(K_)]
            y = inst.render(notes, seed=12)
            lv = [lufs_momentary_max(y[int(gap * k * SR):int((gap * k + dur) * SR)]) for k in range(1, K_)]
            worst, least = max(worst, float(np.ptp(lv))), min(least, float(np.ptp(lv)))
        rep.check(f"[{snd}] per-note variation: level spread of a repeated note, {len(pitches)} pitches (dB)", round(worst, 2),
                  0.01 <= least and worst <= 2.0, "0.01..2 dB", f"alive, but subtle (least {least:.2f})")
    a, b = inst.render(notes[:2], seed=1), inst.render(notes[:2], seed=2)
    rep.check("different seed -> different drift", bool(not np.array_equal(a, b)), not np.array_equal(a, b))


def _stereo_checks(rep: Report, iid: str, notes: list[NoteEvent], side=(-20.0, -3.0), **kw):
    y = I.INSTRUMENTS[iid](**kw).render(notes, seed=3)
    end = int(max(e.end for e in notes) * SR)
    mc = mono_compat(y[:end])
    rep.check("mono fold-down loss (chord)", round(mc["drop_db"], 2), mc["drop_db"] <= 1.5, "<= 1.5 dB")
    rep.check("mono fold-down worst octave band", round(mc["worst_band_drop_db"], 2), mc["worst_band_drop_db"] <= 3.0, "<= 3 dB")
    rep.check("stereo: L/R correlation", round(mc["corr"], 3), 0.2 <= mc["corr"] <= 0.995, "0.2..0.995 (never anti-phase)")
    rep.check("stereo: side/mid energy dB", round(mc["side_db"], 1), side[0] <= mc["side_db"] <= side[1], f"{side[0]}..{side[1]} dB")
    return y


# ============================================================================================= LEAD
def test_lead() -> Report:
    rep = Report("synth_lead")
    inst = I.INSTRUMENTS["synth_lead"]()
    # the battery measures the mean pitch through the vibrato (YIN); the per-sound rows below measure it exactly
    standard_battery(rep, inst, pitched=["sustain"], sustained=["sustain"], reference_art="sustain", pitch_method="yin")
    _unknown_sound(rep, inst)
    for snd, how, lim in (("saw", "centroid", 1.2), ("square", "centroid", 1.2), ("soft", "h3", 6.0)):
        song_sound_checks(rep, "synth_lead", snd, timbre=how, timbre_min=lim)
    y = inst.render([NoteEvent(60, 0.0, 1.0, 100, "sustain"), NoteEvent(67, 1.0, 1.0, 100, "legato")], seed=1)
    rep.check("mono: L == R", bool(np.array_equal(y[:, 0], y[:, 1])), bool(np.array_equal(y[:, 0], y[:, 1])))
    # the square is hollow: no even harmonics
    h = harmonic_levels(_one(I.INSTRUMENTS["synth_lead"](sound="square"), 60, 2.0, 96, **STILL), midi_to_hz(60), 0.3, 1.9, 4)
    rep.check("[square] even harmonics (2nd, 4th) re f0 (dB)", round(max(h[0], h[2]), 1), max(h[0], h[2]) < -60.0, "< -60 dB",
              f"3rd harmonic {h[1]:.1f} dB")
    # vibrato comes in on held notes
    y = _one(inst, 69, 2.4, 96)
    c0 = 1200 * np.log2(pitch_track_yin(y, 440.0, 0.05, 0.27)[0] / 440.0)
    c1 = 1200 * np.log2(pitch_track_yin(y, 440.0, 1.2, 2.3)[0] / 440.0)
    rep.check("vibrato: pitch deviation in the first 0.25 s (std cents)", round(float(np.std(c0)), 2), np.std(c0) <= 1.5, "<= 1.5 cents")
    rep.check("vibrato: pitch deviation of the held note, 1.2-2.3 s (std cents)", round(float(np.std(c1)), 2), 5.0 <= np.std(c1) <= 16.0,
              "5..16 cents", f"peak {np.max(np.abs(c1 - np.mean(c1))):.1f} cents")
    spec = np.abs(np.fft.rfft((c1 - c1.mean()) * np.hanning(len(c1)), 4096))
    rate = float(np.fft.rfftfreq(4096, 0.005)[int(np.argmax(spec))])
    rep.check("vibrato: rate (Hz)", round(rate, 2), 4.5 <= rate <= 6.5, "4.5..6.5 Hz")
    c2 = 1200 * np.log2(pitch_track_yin(_one(inst, 69, 2.4, 96, vibrato=0.0), 440.0, 1.2, 2.3)[0] / 440.0)
    rep.check("vibrato: off with params vibrato=0 (std cents)", round(float(np.std(c2)), 2), np.std(c2) <= 1.0, "<= 1 cent")
    # glide between slurred notes
    _glide_check(rep, inst, 60, 67, 450.0, vibrato=0.0)
    # a slurred note keeps the envelopes running; a re-struck one starts a new filter envelope
    from scipy import signal as sg
    hp = sg.butter(4, 4500.0, "high", fs=SR, output="sos")
    two = {art: inst.render([NoteEvent(60, 0.0, 1.0, 100, "sustain", params={"vibrato": 0.0}),
                             NoteEvent(62, 1.0, 1.0, 100, art, params={"vibrato": 0.0, "glide": 0.0})], seed=2)
           for art in ("sustain", "legato")}
    bite = {art: _level_db(sg.sosfilt(hp, y.astype(np.float64), axis=0), 1.005, 1.065) for art, y in two.items()}
    d = bite["sustain"] - bite["legato"]
    rep.check("connected note: energy above 4.5 kHz in its first 60 ms, re-struck - slurred (dB)", round(d, 1), d >= 3.0, ">= 3 dB",
              "a re-struck note starts a new filter envelope, a slurred one does not")
    d = _level_db(two["legato"], 1.01, 1.05) - _level_db(two["legato"], 0.95, 0.99)
    rep.check("slurred note: level just after the junction re just before (dB)", round(d, 2), abs(d) <= 1.0, "+-1 dB (no new attack)")
    # lines: re-struck notes, a gap, slurs, and a change of sound from note to note
    _line_checks(rep, inst, [NoteEvent(62, 0.0, 0.5, 96), NoteEvent(62, 0.5, 0.5, 96), NoteEvent(65, 1.2, 0.5, 96),
                             NoteEvent(69, 1.7, 0.4, 110, "legato"), NoteEvent(70, 2.1, 0.2, 100, "legato"),
                             NoteEvent(69, 2.3, 0.6, 100, "legato"), NoteEvent(57, 2.9, 0.6, 80)], "line")
    seq = ["saw", "square", "soft", "saw", "soft", "square"]
    _line_checks(rep, inst, [NoteEvent(60 + 2 * k, 0.4 * k, 0.4, 96, "legato" if k % 2 else "sustain", params={"sound": s})
                             for k, s in enumerate(seq)], "line changing sound on every note")
    y = _one(inst, 60, 2.0, 96, vibrato=0.0, bend=[[0.0, 0.0], [1.0, 2.0]])
    c = measure_f0(y[int(1.2 * SR):int(2.0 * SR)], midi_to_hz(62), t0=0.0, t1=0.8)["cents"]
    rep.check("bend: +2 semitones lands on the note above (cents)", round(c, 2), abs(c) <= 2.0, "|c| <= 2")
    _repeat_checks(rep, "synth_lead", (48, 66, 84), 0.5, 0.75)
    line = [62, 65, 69, 74, 72, 69, 65, 64, 62, 60, 57, 60, 62, 69, 67, 65]
    notes = [NoteEvent(line[k % 16], k * SEC_PER_BEAT / 2, SEC_PER_BEAT / 2 * (1.0 if k % 4 == 1 else 0.9), 80 + (k * 7) % 30,
                       "legato" if k % 4 == 2 else "sustain") for k in range(int(120 / (SEC_PER_BEAT / 2)))]
    speed_check(rep, inst, notes, "lead 8ths")
    return rep


# ============================================================================================= BASS
def test_bass() -> Report:
    rep = Report("synth_bass")
    inst = I.INSTRUMENTS["synth_bass"]()
    standard_battery(rep, inst, pitched=["sustain", "legato"], sustained=["sustain"], reference_art="sustain")
    _unknown_sound(rep, inst)
    for snd, base, how, lim, guard in (("round", 2, "h3", 4.0, 60.0), ("acid", 1, "attack", 2.0, 150.0), ("sub", 1, "h3", 4.0, 60.0)):
        song_sound_checks(rep, "synth_bass", snd, base=base, timbre=how, timbre_min=lim, attack_guard_hz=guard)
    y = inst.render([NoteEvent(36, 0.0, 1.0, 100, "sustain"), NoteEvent(43, 1.0, 1.0, 100, "legato")], seed=1)
    rep.check("mono: L == R", bool(np.array_equal(y[:, 0], y[:, 1])), bool(np.array_equal(y[:, 0], y[:, 1])))
    # the filter envelope makes the pluck
    for snd in ("round", "acid"):
        y = _one(I.INSTRUMENTS["synth_bass"](sound=snd), 43, 1.0, 100, seed=2)
        hf0, hf1 = hf_share_db(y, 0.005, 0.045, 5 * midi_to_hz(43)), hf_share_db(y, 0.4, 0.8, 5 * midi_to_hz(43))
        rep.check(f"[{snd}] filter envelope: share above 5 f0, attack - body (dB)", round(hf0 - hf1, 1), hf0 - hf1 >= 8.0, ">= 8 dB",
                  f"attack {hf0:.1f} dB, body {hf1:.1f} dB")
    # the bottom: a sine an octave below from about E2 up, none below (it would be under 20 Hz); the sub sound is
    # carried by its fundamental; nothing infrasonic
    rnd = I.INSTRUMENTS["synth_bass"](sound="round")
    d = _partial_db(_one(rnd, 48, 2.0, 96, seed=2), midi_to_hz(36), 0.4, 1.9, midi_to_hz(48))
    rep.check("[round] octave-below sine at C3 (dB re the fundamental)", round(d, 1), -20.0 <= d <= 3.0, "-20..+3 dB")
    d = _partial_db(_one(rnd, 26, 2.0, 96, seed=2), midi_to_hz(14), 0.4, 1.9, midi_to_hz(26))
    rep.check("[round] octave-below sine at D1 (18 Hz) is off (dB re the fundamental)", round(d, 1), d < -40.0, "< -40 dB")
    h = harmonic_levels(_one(I.INSTRUMENTS["synth_bass"](sound="sub"), 36, 2.0, 96, seed=2), midi_to_hz(36), 0.4, 1.9, 3)
    rep.check("[sub] 2nd harmonic of the held note (dB re the fundamental)", round(h[0], 1), h[0] <= -25.0, "<= -25 dB", "the fundamental carries it")
    for snd in inst.SOUNDS:
        for p in (24, 31):
            b = sub_bands(_one(I.INSTRUMENTS["synth_bass"](sound=snd), p, 2.0, 96, seed=2))
            rep.check(f"[{snd}] no infrasonic energy {midi_to_name(p)}", round(b["below_20"], 1), b["below_20"] < -35.0, "< -35 dB re total",
                      f"20-60/60-120/120-250: {b['20_60']:.1f}/{b['60_120']:.1f}/{b['120_250']:.1f}")
    # accents (velocity above 96): a deeper, shorter filter envelope
    ac = I.INSTRUMENTS["synth_bass"](sound="acid")
    f5 = 5 * midi_to_hz(43)
    d = hf_share_db(_one(ac, 43, 1.0, 124, seed=2), 0.005, 0.105, f5) - hf_share_db(_one(ac, 43, 1.0, 96, seed=2), 0.005, 0.105, f5)
    rep.check("[acid] accent: share above 5 f0 in the attack, vel124 - vel96 (dB)", round(d, 1), d >= 2.0, ">= 2 dB")
    # slide: a slurred note glides
    _glide_check(rep, ac, 36, 43, 115.0)
    line = [NoteEvent(38, 0.0, 0.3, 100), NoteEvent(38, 0.3, 0.3, 84), NoteEvent(45, 0.6, 0.28, 118), NoteEvent(41, 1.1, 0.3, 96),
            NoteEvent(50, 1.4, 0.3, 100, "legato"), NoteEvent(38, 1.7, 0.6, 110, "legato"), NoteEvent(33, 2.5, 0.5, 90)]
    for snd in inst.SOUNDS:
        _line_checks(rep, I.INSTRUMENTS["synth_bass"](sound=snd), line, f"[{snd}] line")
    seq = ["round", "acid", "sub", "acid", "round", "sub"]
    _line_checks(rep, inst, [NoteEvent(36 + 2 * k, 0.4 * k, 0.4, 96, "legato" if k % 2 else "sustain", params={"sound": s})
                             for k, s in enumerate(seq)], "line changing sound on every note")
    _repeat_checks(rep, "synth_bass", (28, 43, 60), 0.5, 0.7)
    rng = np.random.default_rng(5)
    pat = [38, 38, 45, 38, 34, 34, 41, 34, 31, 31, 38, 31, 33, 33, 40, 37]
    notes = [NoteEvent(pat[k % 16], k * SEC_PER_BEAT / 2, SEC_PER_BEAT / 2 * 0.9, 90 + int(rng.integers(-8, 9)), "sustain")
             for k in range(int(120 / (SEC_PER_BEAT / 2)))]
    y = speed_check(rep, inst, notes, "bass 8ths")
    b = sub_bands(y)
    rep.info("bands bass line 20-60/60-120/120-250 dB", f"{b['20_60']:.1f}/{b['60_120']:.1f}/{b['120_250']:.1f}", f"below 20 Hz {b['below_20']:.1f}")
    return rep


# ============================================================================================= KEYS
def test_keys() -> Report:
    rep = Report("synth_keys")
    inst = I.INSTRUMENTS["synth_keys"]()
    standard_battery(rep, inst, pitched=["sustain"], sustained=["sustain"], reference_art="sustain")
    _unknown_sound(rep, inst)
    for snd, base, lim in (("pluck", 1, 1.2), ("epiano", 1, 1.2), ("bell", 2, 1.5)):
        song_sound_checks(rep, "synth_keys", snd, target=-21.0, base=base, timbre="centroid", timbre_min=lim)
    for snd in inst.SOUNDS:
        k = I.INSTRUMENTS["synth_keys"](sound=snd)
        # natural decay while the key is held, longer in the bass; damped at the release
        dr = {p: _level_db(_one(k, p, 3.0, 96), 1.6, 2.0) - _level_db(_one(k, p, 3.0, 96), 0.05, 0.45) for p in (48, 84)}
        rep.check(f"[{snd}] decay while held, C3: level at 1.6-2.0 s re 0.05-0.45 s (dB)", round(dr[48], 1), -30.0 <= dr[48] <= -2.5, "-30..-2.5 dB")
        rep.check(f"[{snd}] the bass rings longer: decay C6 - decay C3 (dB)", round(dr[84] - dr[48], 1), dr[84] - dr[48] <= -2.0, "<= -2 dB")
        y = _one(k, 60, 1.0, 96)
        r = release_report(y, 1.0)
        rep.check(f"[{snd}] release: t60 after the key is lifted (s)", r["t60_s"], r["t60_s"] is not None and 0.1 <= r["t60_s"] <= inst.tail, f"0.1..{inst.tail} s")
        # expression shapes a held note
        ye = k.render([NoteEvent(60, 0.0, 2.0, 96, "sustain", expr=[[0.0, 1.0], [0.3, 1.0], [1.2, 0.3]])], seed=1)
        yn = _one(k, 60, 2.0, 96)
        d = (_level_db(ye, 1.3, 1.9) - _level_db(yn, 1.3, 1.9)) - (_level_db(ye, 0.05, 0.25) - _level_db(yn, 0.05, 0.25))
        rep.check(f"[{snd}] expression 1 -> 0.3 on a held note: level change (dB)", round(d, 1), -20.0 <= d <= -8.0, "-20..-8 dB")
    # what makes the FM sounds FM: the electric piano's tine partials (13th, 15th) in the attack, gone in the body;
    # the bell's partials at 2.5 and 4.5 x the note and none at 2 x
    ep = _one(I.INSTRUMENTS["synth_keys"](sound="epiano"), 48, 2.0, 110, **STILL)
    f0 = midi_to_hz(48) * 2 ** (-0.57 / 1200)
    a = max(_partial_db(ep, 13 * f0, 0.004, 0.064, f0), _partial_db(ep, 15 * f0, 0.004, 0.064, f0))
    b = max(_partial_db(ep, 13 * f0, 1.0, 1.8, f0), _partial_db(ep, 15 * f0, 1.0, 1.8, f0))
    rep.check("[epiano] tine partials 13/15 in the first 60 ms (dB re f0)", round(a, 1), a >= -40.0, ">= -40 dB")
    rep.check("[epiano] tine partials 13/15 at 1.0-1.8 s (dB re f0)", round(b, 1), b <= a - 30.0, "30 dB below the attack")
    bl = _one(I.INSTRUMENTS["synth_keys"](sound="bell"), 60, 2.0, 110, **STILL)
    f0 = midi_to_hz(60) * 2 ** (-0.57 / 1200)
    a, b, c = (_partial_db(bl, r * f0, 0.02, 0.5, f0) for r in (2.5, 4.5, 2.0))
    rep.check("[bell] partial at 2.5 x the note, first 0.5 s (dB re f0)", round(a, 1), a >= -25.0, ">= -25 dB", f"4.5 x: {b:.1f} dB")
    rep.check("[bell] nothing at 2 x the note (dB re f0)", round(c, 1), c <= -80.0, "<= -80 dB", "the partials are not harmonics")
    # with modulation on (tremolo of the electric piano): the sidebands lie +-4.6 Hz around each partial
    w = max(alias_floor(_one(I.INSTRUMENTS["synth_keys"](sound="epiano"), p, 3.0, 127, seed=3, tremolo=0.5, **OPEN), midi_to_hz(p), 1.2, 2.9,
                        guard_hz=40.0)["floor_db"] for p in (96, 91, 84))
    rep.check("[epiano] alias floor with tremolo, top notes (windows +40 Hz) (dB re f0)", round(w, 1), w < ALIAS_LIMIT_DB, f"< {ALIAS_LIMIT_DB} dB")
    # chords: stereo, mono fold-down, limiter
    chord = [NoteEvent(p, 0.0, 2.0, 88, "sustain") for p in (48, 55, 60, 64, 67, 72)]
    for snd in inst.SOUNDS:
        y = I.INSTRUMENTS["synth_keys"](sound=snd).render(chord, seed=3)
        mc = mono_compat(y[: 2 * SR])
        rep.check(f"[{snd}] 6-note chord: mono fold-down loss / worst octave band (dB)", round(mc["drop_db"], 2),
                  mc["drop_db"] <= 1.5 and mc["worst_band_drop_db"] <= 3.0, "<= 1.5 / <= 3 dB", f"worst band {mc['worst_band_drop_db']:.2f}")
        rep.check(f"[{snd}] 6-note chord: side/mid (dB), L/R correlation", round(mc["side_db"], 1),
                  -20.0 <= mc["side_db"] <= -3.0 and 0.2 <= mc["corr"] <= 0.995, "-20..-3 dB, corr 0.2..0.995", f"corr {mc['corr']:.3f}")
        mono_identity(rep, "synth_keys", [NoteEvent(e.pitch, e.start, e.duration, e.velocity, "sustain", params={"sound": snd}) for e in chord])
        for nn, vel in ((4, 80), (6, 96), (10, 127)):
            k = I.INSTRUMENTS["synth_keys"](sound=snd)
            k.render([NoteEvent(p, 0.0, 1.5, vel, "sustain") for p in (48, 52, 55, 60, 64, 67, 72, 76, 79, 84)[:nn]], seed=4)
            if nn == 4:
                rep.check(f"[{snd}] safety limiter idle on a 4-note chord at vel 80 (dB)", round(k.last_limiter_gr_db, 2), k.last_limiter_gr_db == 0.0, "0 dB")
            else:
                rep.info(f"[{snd}] safety limiter gain reduction, {nn}-note chord vel{vel} (dB)", round(k.last_limiter_gr_db, 2))
    _repeat_checks(rep, "synth_keys", (38, 50, 66), 0.6, 2.2)
    prog = [[50, 57, 62, 65], [46, 53, 58, 62], [43, 50, 55, 58], [45, 52, 57, 61]]
    notes = [NoteEvent(p, k * SEC_PER_BEAT / 2, SEC_PER_BEAT / 2 * 0.9, 70 + (k * 11) % 40, "sustain",
                       params={"sound": ("pluck", "epiano", "bell")[(k // 64) % 3]})
             for k in range(int(120 / (SEC_PER_BEAT / 2))) for p in prog[(k // 8) % 4]]
    speed_check(rep, inst, notes, "keys 4-note chords in 8ths, all three sounds")
    return rep


# ============================================================================================= STRINGS
def test_strings() -> Report:
    rep = Report("synth_strings")
    inst = I.INSTRUMENTS["synth_strings"]()
    standard_battery(rep, inst, pitched=["sustain"], sustained=["sustain"], reference_art="sustain")
    _unknown_sound(rep, inst)
    song_sound_checks(rep, "synth_strings", "strings", target=-21.5, timbre="centroid", timbre_min=1.3)
    same = bool(np.array_equal(_one(inst, 60, 2.0, 96, art="pad", seed=3), _one(inst, 60, 2.0, 96, seed=3)))
    rep.check("articulation 'pad' is 'sustain'", same, same)
    # the ensemble is on in normal use: the pitch stays where it is (the unmodulated saw is the strongest line)
    wc = max(abs(measure_f0(_one(inst, p, 2.0, 96, seed=4 + k % 3), midi_to_hz(p), t0=0.12, t1=2.0)["cents"]) for k, p in enumerate(range(36, 97, 6)))
    rep.check("pitch worst |cents| with the ensemble on, every 6 st, 3 seeds", round(wc, 2), wc <= 2.0, "<= 2 cents")
    w = max(alias_floor(_one(inst, p, 3.0, 127, seed=3, cutoff=8.0), midi_to_hz(p), 1.2, 2.9, spread_cents=20.0, guard_hz=110.0)["floor_db"]
            for p in (96, 93, 90, 84))
    rep.check("alias floor with the ensemble on, top notes (windows +110 Hz) (dB re f0)", round(w, 1), w < ALIAS_LIMIT_DB, f"< {ALIAS_LIMIT_DB} dB",
              "below about C6 the ensemble's own sidebands fill the gaps between the partials: measured without it")
    # slow attack and release; a short note still speaks
    y = _one(inst, 57, 4.0, 96, seed=2)
    m = y.mean(axis=1)
    env = np.sqrt(np.convolve(m ** 2, np.ones(1200) / 1200, mode="same"))
    st = np.median(env[int(2.5 * SR):int(3.8 * SR)])
    t3 = np.argmax(env > st * 10 ** (-3 / 20)) / SR
    rep.check("attack: time to -3 dB of sustain (s)", round(t3, 3), 0.1 <= t3 <= 0.6, "0.1..0.6 s")
    r = release_report(y, 4.0)
    rep.check("release: t60 (s)", r["t60_s"], r["t60_s"] is not None and 0.6 <= r["t60_s"] <= inst.tail, f"0.6..{inst.tail} s")
    short = lufs_momentary_max(_one(inst, 60, 0.3, 96, seed=2))
    rep.check("a 0.3 s note still speaks (LUFS M max)", round(short, 1), short >= -27.0, ">= -27 LUFS")
    # the filter opens with expression too
    y = inst.render([NoteEvent(57, 0.0, 6.0, 120, "sustain", expr=[[0, 0.25], [5.5, 1.0]])], seed=2)
    d = hf_share_db(y, 5.0, 6.0, 4 * midi_to_hz(57)) - hf_share_db(y, 0.5, 1.5, 4 * midi_to_hz(57))
    rep.check("expression swell: share above 4 f0, end - start (dB)", round(d, 1), d >= 4.0, ">= 4 dB", "the filter opens")
    d = _level_db(y, 5.0, 6.0) - _level_db(y, 0.5, 1.5)
    rep.check("expression swell: level end - start (dB)", round(d, 1), d >= 6.0, ">= 6 dB")

    # the ensemble: the upper partials shimmer; without it (and without detune) the tone stands still
    def shimmer_db(**params):
        from scipy import signal as sg
        yy = _one(inst, 72, 6.0, 96, seed=2, **params).mean(axis=1).astype(np.float64)
        sos = sg.butter(4, [3.6 * midi_to_hz(72), 4.4 * midi_to_hz(72)], "band", fs=SR, output="sos")
        b = sg.sosfilt(sos, yy)[int(1.0 * SR):int(5.8 * SR)]
        e = 10 * np.log10(np.convolve(b ** 2, np.ones(1440) / 1440, mode="valid")[::480] + 1e-30)
        return float(np.std(e))
    on, off = shimmer_db(), shimmer_db(ensemble=0.0, detune=0.0)
    rep.check("ensemble: level movement of the 4th harmonic on a held note (std dB)", round(on, 2), 0.8 <= on <= 8.0, "0.8..8 dB")
    rep.check("ensemble off, detune off: the 4th harmonic stands still (std dB)", round(off, 2), off <= 0.3, "<= 0.3 dB")
    # chords
    chord = [NoteEvent(p, 0.0, 8.0, 90, "sustain") for p in (38, 45, 50, 53, 57, 60, 64, 69)]
    y = _stereo_checks(rep, "synth_strings", chord, side=(-14.0, -3.0))
    mono_identity(rep, "synth_strings", chord)
    rep.check("held chord: no clicks", len(find_clicks(y)), len(find_clicks(y)) == 0, "0")
    for vel in (64, 96, 127):
        inst.render([NoteEvent(e.pitch, 0.0, 4.0, vel, "sustain") for e in chord], seed=3)
        rep.info(f"safety limiter gain reduction, 8-note chord vel{vel} (dB)", round(inst.last_limiter_gr_db, 2))
    inst.render([NoteEvent(p, 0.0, 4.0, 90, "sustain") for p in (38, 45, 50, 57, 62, 65)], seed=3)
    rep.check("safety limiter idle on a 6-note mf chord (vel 90)", round(inst.last_limiter_gr_db, 2), inst.last_limiter_gr_db == 0.0, "0 dB")
    _repeat_checks(rep, "synth_strings", (40, 66), 1.5, 3.4)
    prog = [[38, 45, 50, 53, 57, 62, 65, 69], [46, 50, 53, 58, 62, 65, 70, 74], [43, 50, 55, 58, 62, 67, 70, 74],
            [45, 49, 52, 57, 61, 64, 69, 73]]
    notes = [NoteEvent(p, b * 2.5, 2.45, 84, "sustain") for b in range(48) for p in prog[b % 4]]
    speed_check(rep, inst, notes, "strings 48 bars x 8 voices")
    return rep


TESTS = {"sub": test_sub, "arp": test_arp, "pad": test_pad, "lead": test_lead, "bass": test_bass, "keys": test_keys,
         "strings": test_strings}


def main():
    """All seven ids, or the ones named (sub arp pad lead bass keys strings); test_results.json is only written
    by a full run."""
    t0 = time.time()
    names = [a[6:] if a.startswith("synth_") else a for a in sys.argv[1:]]
    unknown = [a for a in names if a not in TESTS]
    if unknown:
        sys.exit(f"no such test: {unknown} (have {list(TESTS)})")
    reports = []
    for name, fn in TESTS.items():
        if names and name not in names:
            continue
        rep = fn()
        rep.finish(None, exit=False)
        reports.append(rep)
    nfail = sum(len(r.failures) for r in reports)
    nrows = sum(len([x for x in r.rows if x["ok"] is not None]) for r in reports)
    summary = {"name": "synth", "checks": nrows, "failures": nfail, "seconds": round(time.time() - t0, 1),
               "instruments": {r.name: {"failures": len(r.failures), "rows": r.rows} for r in reports}}
    if not names:
        (HERE / "test_results.json").write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8", newline="\n")
    print(f"\n== synth: {nrows} checks, {nfail} failures, {time.time() - t0:.1f}s")
    for r in reports:
        for f in r.failures:
            print(f"   FAIL {r.name}: {f['check']} = {f['value']} ({f['limit']})")
    sys.exit(1 if nfail else 0)


if __name__ == "__main__":
    main()
