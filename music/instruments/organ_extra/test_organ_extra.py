"""Tests for the organ_extra folder: organ_drawbar and organ_chamber.

    python music/instruments/organ_extra/test_organ_extra.py      (from the repo root; exits 1 on any failure)
    python music/vo.py test organ_extra

core.testkit.standard_battery for each instrument (pitch, loudness calibration and spread, dynamics, headroom, DC,
clicks, release, determinism, playability), then what each organ is made of.

organ_drawbar
  * the generator: 91 wheels against equal temperament, exact octaves, the foldback wiring heard in the spectrum
  * aliasing, measured as the synth folder measures it (strongest component that is not an expected partial, Kaiser
    window; here the expected partials are the wheels a key reaches): generator alone, with the scanner, with the
    rotary speaker; two wrong signals as negative controls
  * key click: band-limited, grows with `click`, absent at 0, found only at note onsets
  * percussion: decay times, 2nd / 3rd, normal / soft, single trigger (first note of a legato group only), what it
    does to the drawbars
  * scanner vibrato and chorus: rate, depth per mode, mean pitch
  * rotary speaker: rates slow and fast, how long the horn and the drum take to change, stop, off, mono fold-down
  * drawbars: 3 dB per step, the named registrations, wheel impurity (2nd harmonic, compartment leak)
  * velocity steps (no step down), the swell pedal, a 30 s note, speed
organ_chamber
  * pitch and loudness of every key with every registration ("4" alone at sounding pitch)
  * velocity steps, sustained notes (30 s: level, loop seams, pitch), release of every 4th key, short notes
  * mono fold-down (the recordings' channels are brought into phase), ranges per registration, speed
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
from scipy import signal  # noqa: E402

from core import SR  # noqa: E402
from core.analysis import (click_score, find_clicks, lufs_momentary_max, measure_f0, peak_db,  # noqa: E402
                           release_report, true_peak_db)
from core.events import NoteEvent  # noqa: E402
from core.instrument import PlayabilityError  # noqa: E402
from core.testkit import Report, standard_battery  # noqa: E402
from core.theory import midi_to_hz, midi_to_name  # noqa: E402

import instrument as I  # noqa: E402
import organ_extra_analysis as A  # noqa: E402
import organ_extra_chamber as CH  # noqa: E402
import organ_extra_drawbar as DB  # noqa: E402
import organ_extra_tonewheel as T  # noqa: E402

N = NoteEvent
ALIAS_LIMIT_DB = -80.0
VELS = (1, 16, 30, 48, 64, 80, 96, 112, 120, 127)


def rejected(inst, notes) -> bool:
    try:
        inst.render(notes)
        return False
    except PlayabilityError:
        return True


def velocity_table(rep: Report, inst, pitch: int, params: dict, label: str) -> list[float]:
    """Loudness of one 2 s note at rising velocities: must rise at every step; velocity 96 is the reference."""
    lv = [lufs_momentary_max(inst.render([N(pitch, 0.0, 2.0, v, params=dict(params))], seed=2)) for v in VELS]
    steps = np.diff(lv)
    rep.check(f"velocity steps {label}: smallest step (dB)", round(float(steps.min()), 2), steps.min() > 0.0,
              "> 0 (no step down)", "vel " + "/".join(str(v) for v in VELS))
    for v, x in zip(VELS, lv):
        rep.info(f"velocity table {label}: vel {v} (LUFS M max)", round(float(x), 2))
    return lv


def level_curve(y: np.ndarray, t0: float, t1: float, win: float = 0.4) -> np.ndarray:
    m = y.mean(axis=1).astype(np.float64)
    w = int(win * SR)
    return np.array([10 * np.log10(np.mean(m[i:i + w] ** 2) + 1e-20) for i in range(int(t0 * SR), int(t1 * SR) - w, w // 2)])


# ============================================================================================ organ_drawbar
def expected(inst, pitch: int, drawbars: str, perc: int | None = None) -> list[float]:
    """Every frequency the generator puts out for this key and these drawbars (wheels, their 2nd and 3rd harmonic,
    the same of their compartment partners)."""
    fr = []
    for k, v in enumerate(DB.parse_drawbars(drawbars)):
        if v > 0:
            fr += [f for f, _ in inst.gen.partials(T.wheel_for(pitch, T.DRAWBAR_SEMITONES[k]))]
    if perc:
        fr += [f for f, _ in inst.gen.partials(T.wheel_for(pitch, perc))]
    return fr


def wheel_level_db(y: np.ndarray, hz: float, t0: float, t1: float) -> float:
    m = y.mean(axis=1).astype(np.float64)[int(t0 * SR):int(t1 * SR)]
    n = 1 << int(np.ceil(np.log2(len(m) * 4)))
    S = np.abs(np.fft.rfft(m * np.hanning(len(m)), n)) / (len(m) / 4)
    f = np.fft.rfftfreq(n, 1 / SR)
    sel = (f > hz * 0.99) & (f < hz * 1.01)
    return float(20 * np.log10(S[sel].max() + 1e-30))


def test_drawbar() -> Report:
    rep = Report("organ_drawbar")
    inst = I.INSTRUMENTS["organ_drawbar"]()
    dry = I.INSTRUMENTS["organ_drawbar"](rotary="off")
    # The default has the rotary speaker turning slowly. Its Doppler turns every partial above 800 Hz into side
    # bands (modulation index 7 at any speed: the carrier nearly vanishes), so a spectral peak says nothing about
    # the pitch there, and YIN cannot follow a 16' + 5 1/3' + 8' registration at all. The battery's pitch check
    # therefore runs with the speaker off; the mean pitch through the speaker and through the scanner is
    # measured below, over whole turns. Everything else in the battery runs on the default instrument
    others = ("loudness", "dynamics", "clipping", "dc", "clicks", "release", "determinism", "playability")
    standard_battery(rep, dry, pitched=["sustain", "legato"], sustained=["sustain", "legato"], reference_art="sustain", skip=others)
    standard_battery(rep, inst, pitched=["sustain", "legato"], sustained=["sustain", "legato"], reference_art="sustain", skip=("pitch",))
    G = inst.gen
    # ---- the generator ---------------------------------------------------------------------------------
    cents = np.array([1200 * np.log2(T.wheel_hz(w) / midi_to_hz(23 + w)) for w in range(1, 92)])
    rep.check("wheels 1-84 against equal temperament: worst |cents|", round(float(np.abs(cents[:84]).max()), 2),
              np.abs(cents[:84]).max() <= 1.0, "<= 1.0 (the gear ratios give 0.71)")
    rep.check("wheels 85-91 (192 teeth) against equal temperament: range (cents)",
              f"{cents[84:].min():+.2f}..{cents[84:].max():+.2f}", 0.0 < cents[84:].min() and cents[84:].max() <= 2.5,
              "0..+2.5")
    rep.check("wheel 46 = A4", T.wheel_hz(46), abs(T.wheel_hz(46) - 440.0) < 1e-9, "440 Hz exactly")
    oct_err = max(abs(T.wheel_hz(w + 12) / T.wheel_hz(w) - 2.0) for w in range(1, 73))
    rep.check("octaves between wheels 1-84 are exactly 2:1", oct_err, oct_err < 1e-12, "< 1e-12")
    worst = 0.0
    for p in range(36, 97):
        y = dry.render([N(p, 0.0, 1.5, 96)], seed=1)
        worst = max(worst, abs(measure_f0(y, midi_to_hz(p), t0=0.1, t1=1.5)["cents"]))
    rep.check("pitch of every key, speaker off (spectral): worst |cents|", round(worst, 2), worst <= 1.0, "<= 1.0")
    wc = 0.0
    for mode in ("slow", "fast"):
        rot = I.INSTRUMENTS["organ_drawbar"](rotary=mode)
        for p in (36, 48, 60, 72, 84, 96):
            f = T.wheel_hz(T.wheel_for(p, 0))
            rate_ = (T.HORN_HZ if f > T.XOVER_HZ else T.DRUM_HZ)[mode]
            turns = int(5.5 * rate_)                                   # whole turns of the rotor that carries it
            for sd in (4, 5, 6):
                y = rot.render([N(p, 0.0, 6.2, 96)], seed=sd)
                c = A.mean_pitch_cents(y[:, 0], f, 0.3, 0.3 + turns / rate_) + 1200 * np.log2(f / midi_to_hz(p))
                wc = max(wc, abs(c))
    rep.check("mean pitch through the rotary speaker over whole turns, 6 keys x 3 seeds x slow/fast: worst |cents|",
              round(wc, 2), wc <= 5.0, "<= 5", "the speaker's Doppler is +-5 cents at slow and +-40 at fast above 800 Hz")
    # foldback
    rep.check("foldback: the 16' of the lowest octave repeats the second octave",
              f"{T.wheel_for(36, -12)}/{T.wheel_for(48, -12)}", T.wheel_for(36, -12) == T.wheel_for(48, -12) == 13, "wheel 13")
    rep.check("foldback: the 1' reaches wheel 91 at key F#5 and drops an octave from G5 (the 44th key)",
              f"{T.wheel_for(78, 36)}/{T.wheel_for(79, 36)}", T.wheel_for(78, 36) == 91 and T.wheel_for(79, 36) == 80, "91 / 80")
    rep.check("foldback: the 1' of the top key has dropped two octaves", T.wheel_for(96, 36),
              T.wheel_for(96, 36) == 85, "wheel 85")
    y = dry.render([N(36, 0.0, 2.0, 96, params={"drawbars": "800000000"})], seed=1)
    a, b = wheel_level_db(y, T.wheel_hz(13), 0.2, 1.9), wheel_level_db(y, T.wheel_hz(1), 0.2, 1.9)
    rep.check("foldback heard: low C, 16' alone, 65 Hz against 33 Hz (dB)", round(a - b, 1), a - b > 60.0, "> 60 dB",
              "nothing sounds an octave below the 8'")
    y = dry.render([N(96, 0.0, 2.0, 96, params={"drawbars": "000000008"})], seed=1)
    a, b = wheel_level_db(y, T.wheel_hz(85), 0.2, 1.9), A.hf_share_db(y, 13000.0, 0.2, 1.9)
    rep.check("foldback heard: top C, 1' alone, sounds wheel 85 (4189 Hz); energy above 13 kHz (dB re total)",
              round(b, 1), b < -40.0, "< -40 dB", f"wheel 85 at {a:.1f} dBFS")
    # ---- aliasing --------------------------------------------------------------------------------------
    worst = -999.0
    for p in (96, 91, 84, 72, 60, 48, 36):
        for vel in (96, 127):
            y = dry.render([N(p, 0.0, 3.0, vel, params={"drawbars": "888888888", "click": 1.0})], seed=3)
            r = A.partial_floor(y, expected(dry, p, "888888888"), 0.3, 2.9)
            worst = max(worst, r["floor_db"])
            rep.check(f"alias floor, generator, full drawbars {midi_to_name(p)} vel{vel}", round(r["floor_db"], 1),
                      r["floor_db"] < ALIAS_LIMIT_DB, f"< {ALIAS_LIMIT_DB} dB re the strongest wheel", f"worst at {r['at_hz']:.0f} Hz")
    rep.info("alias floor generator, worst (dB)", round(worst, 1))
    # the scanner crossfades between fixed taps: its side bands are those of a triangular phase modulation plus the
    # 110 Hz grain of the crossfades, a skirt that is 74 dB down 2 kHz from a 5.9 kHz wheel and gone at 3 kHz.
    # Further than 3 kHz from a partial nothing may be left: an alias would land anywhere
    for p, dbs, off in ((78, "000000008", 36), (96, "008000000", 0), (60, "008000000", 0)):
        fr = [f for f, _ in dry.gen.partials(T.wheel_for(p, off))]
        for mode in ("v3", "c3"):
            y = dry.render([N(p, 0.0, 3.0, 127, params={"drawbars": dbs, "vibrato": mode})], seed=3)
            r = A.partial_floor(y, fr, 0.3, 2.9, guard_hz=3000.0)
            rep.check(f"alias floor, scanner {mode}, one wheel at {fr[0]:.0f} Hz ({midi_to_name(p)})", round(r["floor_db"], 1),
                      r["floor_db"] < ALIAS_LIMIT_DB, f"< {ALIAS_LIMIT_DB} dB beyond 3 kHz of a partial", f"worst at {r['at_hz']:.0f} Hz")
    for mode in ("fast", "slow"):
        rot = I.INSTRUMENTS["organ_drawbar"](rotary=mode)
        for p, dbs, off in ((78, "000000008", 36), (96, "008000000", 0), (72, "008000000", 0)):
            fr = [f for f, _ in rot.gen.partials(T.wheel_for(p, off))]
            y = rot.render([N(p, 0.0, 3.0, 127, params={"drawbars": dbs})], seed=3)
            r = A.partial_floor(y, fr, 0.3, 2.9, guard_hz=60.0, guard_rel=0.04)
            rep.check(f"alias floor, rotary {mode}, one wheel at {fr[0]:.0f} Hz ({midi_to_name(p)})", round(r["floor_db"], 1),
                      r["floor_db"] < ALIAS_LIMIT_DB, f"< {ALIAS_LIMIT_DB} dB beyond 60 Hz + 4 % of a partial", f"worst at {r['at_hz']:.0f} Hz")
    t = np.arange(3 * SR) / SR
    r = A.partial_floor(A.naive_delay(0.2 * np.sin(2 * np.pi * 5924.0 * t), 6.75, 53.0), [5924.0], 0.3, 2.9,
                        guard_hz=60.0, guard_rel=0.04)
    rep.check("alias detector sensitivity: a delay line read with linear interpolation, 5.9 kHz", round(r["floor_db"], 1),
              r["floor_db"] > -60.0, "> -60 dB (must detect)")
    # ---- key click -------------------------------------------------------------------------------------
    sos = signal.butter(4, 2500, "high", fs=SR, output="sos")

    def click_re_tone(c: float, p: int = 60) -> float:
        v = []
        for sd in range(6):
            m = dry.render([N(p, 0.5, 1.0, 96, params={"click": c})], seed=sd).mean(axis=1).astype(np.float64)
            h = signal.sosfilt(sos, m)
            w = int(0.002 * SR)
            e = np.sqrt(np.convolve(h[int(0.495 * SR):int(0.52 * SR)] ** 2, np.ones(w) / w, mode="valid").max())
            v.append(20 * np.log10(e / np.sqrt(np.mean(m[int(0.8 * SR):int(1.4 * SR)] ** 2)) + 1e-12))
        return float(np.mean(v))
    c0, c5, c1 = click_re_tone(0.0), click_re_tone(0.5), click_re_tone(1.0)
    rep.check("key click grows with `click` (HF burst re the tone, dB, click 0 / 0.5 / 1)",
              f"{c0:.1f}/{c5:.1f}/{c1:.1f}", c0 < c5 - 10 and c5 < c1 - 3, "0 << 0.5 < 1")
    rep.check("key click at the default (0.5): HF burst above 2.5 kHz re the tone (dB)", round(c5, 1), -32.0 <= c5 <= -16.0,
              "-32..-16 dB", "an audible tick, well under the note")
    y = dry.render([N(72, 0.5, 1.0, 96, params={"click": 1.0, "drawbars": "888888888"})], seed=5)
    hf = A.hf_share_db(y, 16000.0, 0.49, 0.53)
    rep.check("key click is band-limited: energy above 16 kHz in the onset (dB re total)", round(hf, 1), hf < -80.0, "< -80 dB")
    ng = A.hf_share_db(A.naive_gate(2093.0, 1.0), 16000.0)
    rep.check("click detector sensitivity: a hard-gated sine, energy above 16 kHz", round(ng, 1), ng > -45.0, "> -45 dB (must detect)")
    line = [N(60 + (k * 5) % 12, 0.3 + 0.25 * k, 0.2, 96, params={"click": 1.0}) for k in range(12)]
    y = dry.render(line, seed=7)
    cl = find_clicks(y)
    stray = [t0 for t0, _ in cl if min(abs(t0 - e.start) for e in line) > 0.008]
    rep.check("clicks found away from a note onset (12-note line, click 1)", len(stray), len(stray) == 0, "0",
              f"{len(cl)} found at onsets")
    y = dry.render([N(e.pitch, e.start, e.duration, 96, params={"click": 0.0}) for e in line], seed=7)
    rep.check("click 0: no clicks at all", len(find_clicks(y)), len(find_clicks(y)) == 0, "0")
    a = dry.render(line[:2], seed=1)
    b = dry.render(line[:2], seed=2)
    rep.check("different seed -> the wheels stand elsewhere (another click)", bool(not np.array_equal(a, b)), not np.array_equal(a, b))
    # ---- percussion ------------------------------------------------------------------------------------
    for dec, lim in (("fast", DB.PERC_TAU["fast"]), ("slow", DB.PERC_TAU["slow"])):
        for har in ("2nd", "3rd"):
            y = dry.render([N(60, 0.2, 2.0, 96, params={"drawbars": "000000000", "percussion": har, "perc_decay": dec})], seed=2)
            w = T.wheel_for(60, DB.PERC_SEMITONES[har])
            e = A.band_env(y, T.wheel_hz(w))
            i0, i1 = int(0.23 * SR), int((0.23 + 3 * lim) * SR)
            tau = -(i1 - i0) / SR / np.log(e[i1] / e[i0])
            rep.check(f"percussion {har} {dec}: decay time constant (s), wheel {w}", round(float(tau), 3),
                      abs(tau - lim) <= 0.1 * lim, f"{lim} +-10 %", f"{T.wheel_hz(w):.1f} Hz")
    prm = {"registration": "jazz", "vibrato": "off"}
    notes = [N(60 + 2 * k, 0.2 + 0.3 * k, 0.26, 96, params=dict(prm)) for k in range(4)]
    notes += [N(60 + 2 * k, 1.6 + 0.3 * k, 0.30, 96, "legato" if k else "sustain", params=dict(prm)) for k in range(4)]
    y = dry.render(notes, seed=2)

    def perc_at(e, dt=0.025):
        env = A.band_env(y, T.wheel_hz(T.wheel_for(int(e.pitch), 19)), half=40.0)
        return float(20 * np.log10(env[int((e.start + dt) * SR)] + 1e-9))
    det = [perc_at(e) for e in notes[:5]]
    leg = [perc_at(e) for e in notes[5:]]
    rep.check("percussion strikes on every detached note (level 25 ms in, dB: min of 5)", round(min(det), 1),
              min(det) > max(det) - 3.0, "within 3 dB of each other")
    rep.check("percussion: silent on slurred notes (dB under a struck note: least of 3)", round(min(det) - max(leg), 1),
              min(det) - max(leg) > 20.0, "> 20 dB", "the first note of a legato group only")
    ch = [N(p, 0.2, 1.0, 96, params=dict(prm)) for p in (60, 64, 67)] + [N(72, 0.5, 0.7, 96, params=dict(prm))]
    y = dry.render(ch, seed=2)
    lv = [perc_at(e) for e in ch[:3]]
    late = perc_at(ch[3], 0.02) - (lv[0] - 20 * np.log10(np.e) * (0.3 - 0.005) / DB.PERC_TAU["fast"])
    rep.check("percussion: every note of a chord is struck (spread dB)", round(float(np.ptp(lv)), 1), np.ptp(lv) < 3.0, "< 3 dB")
    rep.check("percussion: a note added under held keys gets what is left of the decay (dB from the running decay)",
              round(float(late), 1), abs(late) < 6.0, "|d| < 6 dB", "no new strike")

    def one(params, hz, t0=0.21, t1=0.26):
        yy = dry.render([N(60, 0.2, 1.5, 96, params=params)], seed=2)
        return wheel_level_db(yy, hz, t0, t1)
    w3, w8 = T.wheel_hz(T.wheel_for(60, 19)), T.wheel_hz(T.wheel_for(60, 0))
    d = one({"drawbars": "000000000", "percussion": "3rd", "perc_volume": "normal"}, w3) - \
        one({"drawbars": "000000000", "percussion": "3rd", "perc_volume": "soft"}, w3)
    rep.check("percussion normal - soft (dB)", round(d, 2), abs(d - 6.0) < 0.5, "6 +-0.5")
    d = one({"drawbars": "008000000"}, w8, 0.6, 1.4) - one({"drawbars": "008000000", "percussion": "3rd"}, w8, 0.6, 1.4)
    rep.check("percussion normal turns the drawbars down (dB)", round(d, 2), abs(d - 3.0) < 0.3, "3 +-0.3")
    w1 = T.wheel_hz(T.wheel_for(60, 36))
    d = one({"drawbars": "000000008"}, w1, 0.6, 1.4) - one({"drawbars": "000000008", "percussion": "2nd"}, w1, 0.6, 1.4)
    rep.check("percussion on silences the 1' drawbar (dB)", round(d, 1), d > 40.0, "> 40 dB", "its contact triggers the percussion")
    # ---- scanner vibrato and chorus -------------------------------------------------------------------------
    depth = {}
    for mode in ("v1", "v2", "v3"):
        y = dry.render([N(69, 0.0, 3.0, 96, params={"drawbars": "008000000", "vibrato": mode})], seed=2)
        c = A.inst_freq_cents(y, 440.0, half=60.0, smooth=0.01)[int(0.5 * SR):int(2.5 * SR)]
        depth[mode] = float((np.percentile(c, 95) - np.percentile(c, 5)) / 2)
        rate = A.mod_rate(c[::48], SR / 48)
        rep.check(f"scanner {mode}: rate (Hz)", round(rate, 2), abs(rate - T.SCANNER_HZ) < 0.1, f"{T.SCANNER_HZ} +-0.1")
        rep.check(f"scanner {mode}: depth (+-cents)", round(depth[mode], 1),
                  abs(depth[mode] - T.vibrato_cents(mode)) <= 0.2 * T.vibrato_cents(mode), f"{T.vibrato_cents(mode):.1f} +-20 %")
    rep.check("scanner: v1 < v2 < v3", "/".join(f"{depth[m]:.1f}" for m in depth), depth["v1"] < depth["v2"] < depth["v3"], "rising")
    wm = 0.0
    cyc = 20 / T.SCANNER_HZ                                            # 20 turns of the scanner
    for mode in ("v1", "v2", "v3", "c1", "c2", "c3"):
        for p in (48, 69, 84):
            f = T.wheel_hz(T.wheel_for(p, 0))
            y = dry.render([N(p, 0.0, 3.5, 96, params={"vibrato": mode})], seed=2)
            wm = max(wm, abs(A.mean_pitch_cents(y, f, 0.3, 0.3 + cyc) + 1200 * np.log2(f / midi_to_hz(p))))
    rep.check("scanner: mean pitch over 20 turns, 6 modes x 3 keys: worst |cents|", round(wm, 2), wm <= 5.0, "<= 5")
    y = dry.render([N(69, 0.0, 3.0, 96, params={"drawbars": "008000000", "vibrato": "c3"})], seed=2)
    e = A.band_env(y, 440.0, half=60.0)[int(0.5 * SR):int(2.5 * SR)]
    am = float(20 * np.log10(e.max() / e.min()))
    rep.check("chorus c3: the straight and the vibrato signal beat (level swing dB, A4)", round(am, 1), am > 3.0, "> 3 dB")
    # ---- rotary speaker ----------------------------------------------------------------------------------
    sw = [[0, "slow"], [8.0, "fast"], [20.0, "slow"]]
    y = inst.render([N(84, 0.0, 32.0, 96, params={"drawbars": "008000000", "rotary": sw})], seed=2)
    sp = inst.last_rotor["horn_hz"]
    c = A.inst_freq_cents(y[:, 0], T.wheel_hz(T.wheel_for(84, 0)), half=150.0, smooth=0.01)

    def rate(sig, a, b):
        return A.mod_rate(sig[int(a * SR):int(b * SR):48], SR / 48, 0.3, 12.0)
    r_slow, r_fast = rate(c, 1.0, 7.9), rate(c, 12.0, 19.9)
    rep.check("rotary horn: slow rate (Hz)", round(r_slow, 2), abs(r_slow - T.HORN_HZ["slow"]) < 0.08, f"{T.HORN_HZ['slow']} +-0.08")
    rep.check("rotary horn: fast rate (Hz)", round(r_fast, 2), abs(r_fast - T.HORN_HZ["fast"]) < 0.1, f"{T.HORN_HZ['fast']} +-0.1")
    span = T.HORN_HZ["fast"] - T.HORN_HZ["slow"]

    def t90(speed, t_sw, lo, hi, up):
        seg = speed[int(t_sw * SR):]
        thr = lo + 0.9 * (hi - lo) if up else hi - 0.9 * (hi - lo)
        return float(np.argmax(seg >= thr if up else seg <= thr) / SR)
    hu, hd = t90(sp, 8.0, T.HORN_HZ["slow"], T.HORN_HZ["fast"], True), t90(sp, 20.0, T.HORN_HZ["slow"], T.HORN_HZ["fast"], False)
    rep.check("rotary horn: time to 90 % of the way up (s)", round(hu, 2), 0.6 <= hu <= 1.5, "0.6..1.5 s")
    rep.check("rotary horn: time to 90 % of the way down (s)", round(hd, 2), 1.0 <= hd <= 2.2, "1.0..2.2 s")
    r_mid = rate(c, 8.3, 8.9)
    rep.check("rotary horn: 0.3-0.9 s after the switch it is between the speeds (Hz)", round(r_mid, 2),
              T.HORN_HZ["slow"] + 0.15 * span < r_mid < T.HORN_HZ["fast"] - 0.05 * span, "between slow and fast",
              f"model {sp[int(8.6 * SR)]:.2f}")
    r_after = rate(c, 26.0, 31.9)
    rep.check("rotary horn: back at the slow rate 6 s after the switch (Hz)", round(r_after, 2), abs(r_after - T.HORN_HZ["slow"]) < 0.1, "0.8 +-0.1")
    y = inst.render([N(48, 0.0, 44.0, 96, params={"drawbars": "008000000", "rotary": [[0, "slow"], [8.0, "fast"], [24.0, "slow"]]})], seed=2)
    spd = inst.last_rotor["drum_hz"]
    e = 20 * np.log10(A.band_env(y[:, 0], T.wheel_hz(T.wheel_for(48, 0)), half=30.0, smooth=0.02) + 1e-12)
    d_slow, d_fast = rate(e, 1.0, 7.9), rate(e, 18.0, 23.9)
    rep.check("rotary drum: slow rate (Hz)", round(d_slow, 2), abs(d_slow - T.DRUM_HZ["slow"]) < 0.08, f"{T.DRUM_HZ['slow']} +-0.08")
    rep.check("rotary drum: fast rate (Hz)", round(d_fast, 2), abs(d_fast - T.DRUM_HZ["fast"]) < 0.15, f"{T.DRUM_HZ['fast']} +-0.15")
    du, dd = t90(spd, 8.0, T.DRUM_HZ["slow"], T.DRUM_HZ["fast"], True), t90(spd, 24.0, T.DRUM_HZ["slow"], T.DRUM_HZ["fast"], False)
    rep.check("rotary drum: time to 90 % of the way up (s)", round(du, 2), 3.5 <= du <= 6.0, "3.5..6 s")
    rep.check("rotary drum: time to 90 % of the way down (s)", round(dd, 2), 2.8 <= dd <= 5.0, "2.8..5 s")
    rep.check("rotary: the drum is slower to change than the horn (s up: horn / drum)", f"{hu:.2f}/{du:.2f}", du > 2.5 * hu, "drum > 2.5 x horn")
    d_mid = rate(e, 9.5, 11.5)
    rep.check("rotary drum: 1.5-3.5 s after the switch, measured against its model (Hz)", round(d_mid, 2),
              abs(d_mid - float(np.mean(spd[int(9.5 * SR):int(11.5 * SR)]))) < 0.5, "model +-0.5",
              f"model {np.mean(spd[int(9.5 * SR):int(11.5 * SR)]):.2f}")
    am = float(np.ptp(e[int(18 * SR):int(23.9 * SR)]))
    rep.check("rotary drum: level swing (dB)", round(am, 1), 3.0 <= am <= 7.0, "3..7 dB")
    y = inst.render([N(84, 0.0, 16.0, 96, params={"drawbars": "008000000", "rotary": [[0, "fast"], [2.0, "stop"]]})], seed=2)
    e2 = 20 * np.log10(A.band_env(y[:, 0], T.wheel_hz(T.wheel_for(84, 0)), half=150.0, smooth=0.02) + 1e-12)
    still = float(np.ptp(e2[int(11 * SR):int(15.5 * SR)]))
    rep.check("rotary stop: the horn has come to rest 9 s after the brake (level swing dB)", round(still, 2), still < 0.5, "< 0.5 dB")
    y = dry.render([N(p, 0.0, 2.0, 96) for p in (48, 60, 64, 67)], seed=2)
    rep.check("rotary off: L == R", bool(np.array_equal(y[:, 0], y[:, 1])), bool(np.array_equal(y[:, 0], y[:, 1])))
    chord = [N(p, 0.0, 8.0, 90, params={"registration": "full"}) for p in (36, 48, 55, 60, 64, 67, 72)]
    for mode in ("slow", "fast"):
        y = I.INSTRUMENTS["organ_drawbar"](rotary=mode).render(chord, seed=3)
        mc = A.mono_compat(y[: int(8 * SR)])
        rep.check(f"rotary {mode}: mono fold-down loss, 7-note full chord (dB)", round(mc["drop_db"], 2), mc["drop_db"] <= 1.5, "<= 1.5 dB")
        rep.check(f"rotary {mode}: mono fold-down worst octave band (dB)", round(mc["worst_band_drop_db"], 2),
                  mc["worst_band_drop_db"] <= 3.5, "<= 3.5 dB", "the horn's band, two microphones 90 degrees apart")
        rep.check(f"rotary {mode}: stereo, L/R correlation", round(mc["corr"], 3), 0.3 <= mc["corr"] <= 0.99, "0.3..0.99")
    # ---- drawbars, registrations, the wheels' impurity ------------------------------------------------------
    lv = [wheel_level_db(dry.render([N(60, 0.0, 1.5, 96, params={"drawbars": f"00{v}000000"})], seed=1), w8, 0.3, 1.4) for v in range(1, 9)]
    st = np.diff(lv)
    rep.check("drawbar steps 1..8 (dB per step, min/max)", f"{st.min():.2f}/{st.max():.2f}", np.all(np.abs(st - 3.0) < 0.1), "3 +-0.1")
    y = dry.render([N(60, 0.0, 1.0, 96, params={"drawbars": "000000000"})], seed=1)
    rep.check("all drawbars in: silence (peak dBFS)", round(peak_db(y), 1), peak_db(y) < -120.0, "< -120")
    lv = {r: lufs_momentary_max(inst.render([N(60, 0.0, 2.0, 96, params={"registration": r})], seed=2)) for r in DB.REGISTRATIONS}
    for r, v in lv.items():
        rep.info(f"registration {r} ({inst.describe()['registrations'][r]}): C4 vel 96 (LUFS M max)", round(v, 2))
    rep.check("registrations: full > default > flute (LUFS)", f"{lv['full']:.1f}/{lv['default']:.1f}/{lv['flute']:.1f}",
              lv["full"] > lv["default"] + 1.0 and lv["default"] > lv["flute"] + 1.0, "at least 1 dB apart")
    y = dry.render([N(43, 0.0, 3.0, 96, params={"drawbars": "008000000"})], seed=1)
    w = T.wheel_for(43, 0)
    h1 = wheel_level_db(y, G.hz[w - 1], 0.3, 2.9)
    h2 = wheel_level_db(y, 2 * G.hz[w - 1], 0.3, 2.9) - h1
    lk = wheel_level_db(y, G.hz[T.partner(w) - 1], 0.3, 2.9) - h1
    rep.check(f"wheel {w} is not pure: 2nd harmonic (dB re fundamental)", round(h2, 1), abs(h2 - G.h2_db[w - 1]) < 0.5,
              f"{G.h2_db[w - 1]:.1f} +-0.5 (as built)")
    exp_lk = G.leak_db[w - 1] + G.level_db[T.partner(w) - 1] - G.level_db[w - 1]
    rep.check(f"wheel {w}: leak of wheel {T.partner(w)} from the same compartment (dB re fundamental)", round(lk, 1),
              abs(lk - exp_lk) < 0.5, f"{exp_lk:.1f} +-0.5 (as built)")
    # ---- levels ------------------------------------------------------------------------------------------
    vals = np.array([lufs_momentary_max(inst.render([N(p, 0.0, 2.0, 96)], seed=9)) for p in range(36, 97)])
    rep.check("loudness spread, every key, default registration, seed 9", round(float(np.ptp(vals)), 2), np.ptp(vals) <= 3.0, "<= 3 dB",
              f"median {np.median(vals):.2f}")
    for r in ("full", "flute"):
        v = np.array([lufs_momentary_max(inst.render([N(p, 0.0, 2.0, 96, params={"registration": r})], seed=9)) for p in range(36, 97, 3)])
        rep.info(f"loudness over the keyboard, registration {r} (LUFS min/median/max)", f"{v.min():.1f}/{np.median(v):.1f}/{v.max():.1f}")
    lvv = velocity_table(rep, inst, 60, {}, "default C4")
    rep.check("velocity 96 is the reference (LUFS M max)", round(lvv[VELS.index(96)], 2), abs(lvv[VELS.index(96)] + 20.0) <= 1.0, "-20 +-1")
    y = dry.render([N(60, 0.0, 6.0, 127, expr=[[0.0, 0.2], [5.0, 1.0], [6.0, 1.0]])], seed=2)
    lc = level_curve(y, 0.1, 5.9, 0.2)
    rep.check("swell pedal (expr 0.2 -> 1): level rises throughout (largest fall, dB)", round(float(-np.diff(lc).min()), 2),
              np.diff(lc[: -5]).min() > -0.05, "no fall", f"range {lc.max() - lc.min():.1f} dB")
    want = 20 * DB.GAMMA * np.log10(1.0 / (0.2 + 0.8 * 0.2 / 5.0))        # the first window is centred on 0.2 s
    rep.check("swell pedal: range from 0.2 s to the top (dB)", round(float(lc.max() - lc.min()), 1),
              abs((lc.max() - lc.min()) - want) < 1.0, f"{want:.1f} +-1 (level = d ** {DB.GAMMA})")
    y = dry.render([N(57, 0.0, 30.0, 96)], seed=2)
    lc = level_curve(y, 0.5, 29.5)
    rep.check("30 s note, speaker off: level (ptp dB)", round(float(np.ptp(lc)), 3), np.ptp(lc) < 0.1, "< 0.1 dB", "it holds as long as the key")
    rep.check("30 s note: no clicks after the onset", len([c for c in find_clicks(y) if c[0] > 0.05]),
              len([c for c in find_clicks(y) if c[0] > 0.05]) == 0, "0")
    ff = [N(p, 0.0, 3.0, 127, params={"registration": "full"}) for p in (36, 43, 48, 52, 55, 60, 64, 67, 72, 76)]
    y = inst.render(ff, seed=4)
    rep.check("10-note full chord ff: peak (dBFS)", round(peak_db(y), 2), peak_db(y) < -1.0, "< -1")
    rep.check("10-note full chord ff: true peak (dBTP)", round(true_peak_db(y), 2), true_peak_db(y) < -0.5, "< -0.5")
    rep.info("output leveller, 10-note full chord ff (dB)", round(inst.last_gain_reduction_db, 2))
    for label, notes_ in (("4-note default chord vel 96", [N(p, 0.0, 3.0, 96) for p in (48, 60, 64, 67)]),
                          ("6-note default chord vel 110", [N(p, 0.0, 3.0, 110) for p in (41, 48, 57, 60, 65, 69)]),
                          ("5-note full chord vel 100", [N(p, 0.0, 3.0, 100, params={"registration": "full"}) for p in (38, 50, 57, 62, 65)])):
        inst.render(notes_, seed=4)
        rep.info(f"output leveller, {label} (dB)", round(inst.last_gain_reduction_db, 2))
    inst.render([N(p, 0.0, 3.0, 96) for p in (48, 60, 64, 67)], seed=4)
    rep.check("output leveller idle on a 4-note chord at velocity 96 (dB)", round(inst.last_gain_reduction_db, 2),
              inst.last_gain_reduction_db == 0.0, "0")
    one_ = lufs_momentary_max(dry.render([N(60, 0.0, 2.0, 96, params={"drawbars": "008000000"})], seed=1))
    two_ = lufs_momentary_max(dry.render([N(60, 0.0, 2.0, 96, params={"drawbars": "008000000"}), N(67, 0.0, 2.0, 96, params={"drawbars": "000000000"})], seed=1))
    rep.check("key compression: a second key down lowers the first (dB)", round(one_ - two_, 2),
              abs((one_ - two_) - 20 * DB.KEY_COMPRESSION * np.log10(2.0)) < 0.2, f"{20 * DB.KEY_COMPRESSION * np.log10(2.0):.2f} +-0.2")
    # ---- what the player cannot ask for ---------------------------------------------------------------------
    rep.check("unknown registration rejected", rejected(inst, [N(60, 0, 1, 96, params={"registration": "theatre"})]), rejected(inst, [N(60, 0, 1, 96, params={"registration": "theatre"})]), "PlayabilityError")
    rep.check("ten drawbars rejected", rejected(inst, [N(60, 0, 1, 96, params={"drawbars": "8888888888"})]), rejected(inst, [N(60, 0, 1, 96, params={"drawbars": "8888888888"})]), "PlayabilityError")
    rep.check("unknown rotary speed rejected", rejected(inst, [N(60, 0, 1, 96, params={"rotary": "warp"})]), rejected(inst, [N(60, 0, 1, 96, params={"rotary": "warp"})]), "PlayabilityError")
    a = inst.render([N(60, 0, 1, 96, params={"registration": "jazz"}), N(64, 1.1, 1, 96, params={"registration": "gospel", "rotary": "fast"})], seed=11)
    b = inst.render([N(60, 0, 1, 96, params={"registration": "jazz"}), N(64, 1.1, 1, 96, params={"registration": "gospel", "rotary": "fast"})], seed=11)
    rep.check("deterministic with percussion, chorus and a speed change", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))
    # ---- speed -------------------------------------------------------------------------------------------
    prog = [[38, 45, 50, 53, 57, 62, 65, 69], [46, 50, 53, 58, 62, 65, 70, 74], [43, 50, 55, 58, 62, 67, 70, 74], [45, 49, 52, 57, 61, 64, 69, 73]]
    notes = [N(p, b * 2.5, 2.4, 84, params={"registration": "full", "vibrato": "c3"}) for b in range(48) for p in prog[b % 4]]
    notes += [N(74 + (k * 7) % 12, 0.3125 * k, 0.25, 96, params={"registration": "jazz"}) for k in range(384)][::2]
    inst.render(notes[:4], seed=0)
    t0 = time.time()
    y = inst.render(notes, seed=0)
    dt = time.time() - t0
    rep.check("render speed: 120 s, 8-voice full chords with chorus and a percussion line", round(dt, 2), dt < 30.0, "< 30 s",
              f"{len(notes)} notes, {len(y) / SR:.0f} s audio")
    return rep


# ============================================================================================ organ_chamber
def test_chamber() -> Report:
    rep = Report("organ_chamber")
    inst = I.INSTRUMENTS["organ_chamber"]()
    standard_battery(rep, inst, pitched=["sustain", "legato"], sustained=["sustain", "legato"], reference_art="sustain")
    cal = inst.cal
    used = [z for z in cal["zones"] if z["use"]]
    rep.info("recordings used / measured", f"{len(used)}/{len(cal['zones'])}",
             "; ".join(z["id"] for z in cal["zones"] if not z["use"]) + " left out (reasons in calibration.json)")
    # ---- pitch and loudness of every key with every registration ---------------------------------------------
    for reg, keys in (("8", range(36, 89)), ("4", range(48, 101)), ("8+4", range(36, 89)), ("full", range(36, 89))):
        wc, lv, rise, endl, t20, t60 = 0.0, [], 0.0, -300.0, [], []
        at = 0
        for p in keys:
            y = inst.render([N(p, 0.0, 2.0, 96, params={"registration": reg})])
            c = abs(measure_f0(y, midi_to_hz(p), t0=0.12, t1=2.0)["cents"])
            if c > wc:
                wc, at = c, p
            lv.append(lufs_momentary_max(y))
            if (p - keys[0]) % 4 == 0:
                r = release_report(y, 2.0)
                rise, endl = max(rise, r["max_rise_db"]), max(endl, r["end_level_dbfs"])
                t60.append(r["t60_s"] if r["t60_s"] is not None else 99.0)
                m = y.mean(axis=1).astype(np.float64)
                w = int(0.02 * SR)
                ref = 10 * np.log10(np.mean(m[int(1.7 * SR):int(1.98 * SR)] ** 2))
                env = np.array([10 * np.log10(np.mean(m[i:i + w] ** 2) + 1e-20) for i in range(int(2.0 * SR), len(m) - w, w // 4)])
                t20.append(float(np.argmax(env < ref - 20) * (w // 4) / SR))
        lv = np.array(lv)
        rep.check(f"pitch of every key, registration {reg}: worst |cents|", round(wc, 2), wc <= 5.0, "<= 5", f"at {midi_to_name(at)}")
        target = CH.STOP_LUFS[reg] if reg in CH.STOP_LUFS else None
        rep.check(f"loudness spread over every key, registration {reg} (dB)", round(float(np.ptp(lv)), 2), np.ptp(lv) <= 3.0, "<= 3 dB",
                  f"median {np.median(lv):.2f} LUFS")
        if target is not None:
            rep.check(f"level of registration {reg} (median LUFS M max)", round(float(np.median(lv)), 2), abs(np.median(lv) - target) <= 0.5,
                      f"{target} +-0.5")
        else:
            rep.info(f"level of registration {reg} (median LUFS M max)", round(float(np.median(lv)), 2))
        rep.check(f"release, registration {reg}, every 4th key: worst re-swell (dB)", round(rise, 2), rise < 4.0, "< 4 dB")
        rep.check(f"release, registration {reg}: loudest end of buffer (dBFS)", round(endl, 1), endl < -70.0, "< -70")
        rep.check(f"release, registration {reg}: a pipe's, 20 dB down within (s, min..max)", f"{min(t20):.2f}..{max(t20):.2f}",
                  0.01 <= min(t20) and max(t20) <= 0.5, "0.01..0.5 s", f"60 dB down in {min(t60):.2f}..{max(t60):.2f} s")
        rep.check(f"release, registration {reg}: fits the tail (longest 60 dB time, s)", round(max(t60), 2), max(t60) < inst.tail, f"< {inst.tail}")
    # the Full's ranks after tuning (from the calibration): how far each rank is from equal temperament
    dev = []
    for z in used:
        if z["stop"] == "full":
            dev += [abs(v - z["tune_cents"]) for v in z["rank_cents"].values()]
    rep.info("Full: ranks against equal temperament after tuning (cents, median / worst)", f"{np.median(dev):.1f}/{max(dev):.1f}",
             "the recordings' ranks are not all in tune with each other")
    # ---- velocity and expression -----------------------------------------------------------------------------
    lvv = velocity_table(rep, inst, 62, {}, "8' D4")
    rep.check("velocity 96 is the reference (LUFS M max)", round(lvv[VELS.index(96)], 2), abs(lvv[VELS.index(96)] + 20.0) <= 1.0, "-20 +-1")
    velocity_table(rep, inst, 62, {"registration": "full"}, "full D4")
    y = inst.render([N(62, 0.0, 6.0, 127, expr=[[0.0, 0.2], [5.0, 1.0], [6.0, 1.0]])])
    lc = level_curve(y, 0.3, 5.9, 0.2)
    rep.check("expression 0.2 -> 1 on a held note: level rises throughout (largest fall, dB)", round(float(-np.diff(lc).min()), 2),
              np.diff(lc[:-5]).min() > -0.3, "no fall beyond 0.3 dB", f"range {lc.max() - lc.min():.1f} dB")
    # ---- sustained notes: as long as the key -------------------------------------------------------------------
    for reg, p, lim in (("8", 41, 1.5), ("8", 60, 1.5), ("8", 79, 1.5), ("4", 65, 1.5), ("4", 92, 2.5), ("8+4", 67, 1.5),
                        ("full", 43, 2.5), ("full", 62, 2.5), ("full", 78, 2.5)):
        y = inst.render([N(p, 0.0, 30.0, 96, params={"registration": reg})])
        lc = level_curve(y, 1.0, 29.5)
        rep.check(f"30 s note {reg} {midi_to_name(p)}: level (ptp dB)", round(float(np.ptp(lc)), 2), np.ptp(lc) <= lim, f"<= {lim} dB")
        nc = len([c for c in find_clicks(y) if 0.3 < c[0] < 29.9])
        rep.check(f"30 s note {reg} {midi_to_name(p)}: clicks at the loop seams", nc, nc == 0, "0")
        a = measure_f0(y, midi_to_hz(p), t0=1.0, t1=6.0)["cents"]
        b = measure_f0(y, midi_to_hz(p), t0=24.0, t1=29.0)["cents"]
        rep.check(f"30 s note {reg} {midi_to_name(p)}: pitch first / last 5 s (cents)", f"{a:+.2f}/{b:+.2f}", abs(a - b) <= 1.5 and abs(b) <= 5.0, "drift <= 1.5")
    # ---- short notes ------------------------------------------------------------------------------------------
    for reg, p in (("8", 62), ("full", 50), ("4", 84)):
        y = inst.render([N(p, 0.2, 0.06, 100, params={"registration": reg})])
        yl = inst.render([N(p, 0.2, 1.0, 100, params={"registration": reg})])
        sc = click_score(y, 0.26)
        rep.check(f"60 ms note {reg} {midi_to_name(p)}: click at note-off", round(sc, 2), sc < 12.0, "< 12 dB")
        d = lufs_momentary_max(yl) - lufs_momentary_max(y)
        rep.check(f"60 ms note {reg} {midi_to_name(p)}: quieter than the held note (dB)", round(d, 1), d > 2.0, "> 2 dB",
                  "the release starts from where the pipe's speech has got to")
    # ---- mono fold-down -----------------------------------------------------------------------------------------
    cb = np.array([z["corr_before"] for z in used])
    ca = np.array([z["corr_after"] for z in used])
    rep.info("L/R correlation of the recordings, before -> after the channels are brought into phase (min / median)",
             f"{cb.min():.2f}/{np.median(cb):.2f} -> {ca.min():.2f}/{np.median(ca):.2f}")
    for reg, keys in (("8", range(36, 89)), ("4", range(48, 101)), ("full", range(36, 89))):
        worst, at = -99.0, 0
        for p in keys:
            y = inst.render([N(p, 0.0, 1.0, 96, params={"registration": reg})]).astype(np.float64)
            m = y.mean(axis=1)
            d = 10 * np.log10(np.sum(y ** 2) / (2 * np.sum(m ** 2) + 1e-30))
            if d > worst:
                worst, at = d, p
        rep.check(f"mono fold-down, registration {reg}: worst loss of a single note (dB)", round(float(worst), 2), worst <= 3.0, "<= 3 dB", f"at {midi_to_name(at)}")
    ch = [N(p, 0.5 * k, 0.48, 90, params={"registration": "8+4"}) for k, p in enumerate(range(36, 89, 2))]
    mc = A.mono_compat(inst.render(ch))
    rep.check("mono fold-down, a scale over the whole range, 8+4 (dB)", round(mc["drop_db"], 2), mc["drop_db"] <= 1.5, "<= 1.5 dB")
    rep.check("stereo: L/R correlation of that scale", round(mc["corr"], 3), 0.5 <= mc["corr"] <= 0.999, "0.5..0.999 (two microphones, in phase)")
    # ---- ranges and registrations ---------------------------------------------------------------------------------
    ok = not rejected(inst, [N(100, 0, 0.5, 96, params={"registration": "4"})]) and not rejected(inst, [N(48, 0, 0.5, 96, params={"registration": "4"})])
    rep.check("registration 4 alone is written at sounding pitch: C3..E7 accepted", ok, ok)
    rep.check("registration 4: B2 rejected", rejected(inst, [N(47, 0, 0.5, 96, params={"registration": "4"})]), rejected(inst, [N(47, 0, 0.5, 96, params={"registration": "4"})]), "PlayabilityError")
    rep.check("registration 8: F6 rejected", rejected(inst, [N(89, 0, 0.5, 96)]), rejected(inst, [N(89, 0, 0.5, 96)]), "PlayabilityError")
    rep.check("unknown registration rejected", rejected(inst, [N(60, 0, 0.5, 96, params={"registration": "16"})]), rejected(inst, [N(60, 0, 0.5, 96, params={"registration": "16"})]), "PlayabilityError")
    y8 = inst.render([N(60, 0.0, 2.0, 96)])
    y84 = inst.render([N(60, 0.0, 2.0, 96, params={"registration": "8+4"})])
    d = wheel_level_db(y84, midi_to_hz(72), 0.3, 1.9) - wheel_level_db(y84, midi_to_hz(60), 0.3, 1.9)
    d8 = wheel_level_db(y8, midi_to_hz(72), 0.3, 1.9) - wheel_level_db(y8, midi_to_hz(60), 0.3, 1.9)
    rep.check("8+4 adds the octave: 2nd partial re fundamental, 8+4 / 8 alone (dB)", f"{d:.1f}/{d8:.1f}", d > d8 + 15.0 and -12.0 < d < 6.0, "the 4' is there")
    a = inst.render([N(60, 0, 1, 96), N(64, 0.5, 1, 96, params={"registration": "full"})], seed=1)
    b = inst.render([N(60, 0, 1, 96), N(64, 0.5, 1, 96, params={"registration": "full"})], seed=2)
    rep.check("the same for every seed (a pipe speaks the same way each time)", bool(np.array_equal(a, b)), bool(np.array_equal(a, b)))
    # ---- headroom, speed ---------------------------------------------------------------------------------------------
    ff = [N(p, 0.0, 3.0, 127, params={"registration": "full"}) for p in (36, 43, 48, 52, 55, 60, 64, 67, 72, 76)]
    y = inst.render(ff)
    rep.check("10-note full chord ff: peak (dBFS)", round(peak_db(y), 2), peak_db(y) < -1.0, "< -1")
    rep.check("10-note full chord ff: true peak (dBTP)", round(true_peak_db(y), 2), true_peak_db(y) < -0.5, "< -0.5")
    rep.info("output leveller, 10-note full chord ff (dB)", round(inst.last_gain_reduction_db, 2))
    inst.render([N(p, 0.0, 3.0, 96, params={"registration": "8+4"}) for p in (50, 57, 62, 65)])
    rep.check("output leveller idle on a 4-part chord, 8+4, velocity 96 (dB)", round(inst.last_gain_reduction_db, 2), inst.last_gain_reduction_db == 0.0, "0")
    sat = [[62, 57, 53, 38], [64, 57, 52, 37], [65, 57, 53, 38], [62, 58, 55, 46], [61, 57, 52, 45], [62, 57, 53, 38]]
    notes = [N(p, 1.25 * k, 1.2, 90, "legato" if k else "sustain", params={"registration": "8+4"}) for k in range(48) for p in sat[k % 6]]
    inst.render(notes)                                   # warm-up: every recording prepared, numba loaded
    t0 = time.time()
    y = inst.render(notes)
    dt = time.time() - t0
    rep.check("render speed: 60 s of four-part writing, 8+4 (eight pipes at a time)", round(dt, 2), dt < 30.0, "< 30 s",
              f"{len(notes)} notes, {len(y) / SR:.0f} s audio; the time is core.resample's")
    nc = len(find_clicks(y))
    rep.check("that chorale: clicks", nc, nc == 0, "0", "the pipes' chiff is not a click")
    return rep


def main():
    t0 = time.time()
    which = sys.argv[1:] or ["organ_drawbar", "organ_chamber"]
    reports = []
    for name, fn in (("organ_drawbar", test_drawbar), ("organ_chamber", test_chamber)):
        if name in which:
            rep = fn()
            rep.finish(None, exit=False)
            reports.append(rep)
    nfail = sum(len(r.failures) for r in reports)
    nrows = sum(len([x for x in r.rows if x["ok"] is not None]) for r in reports)
    summary = {"name": "organ_extra", "checks": nrows, "failures": nfail, "seconds": round(time.time() - t0, 1),
               "instruments": {r.name: {"failures": len(r.failures), "rows": r.rows} for r in reports}}
    if len(reports) == 2:
        (HERE / "test_results.json").write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8", newline="\n")
    print(f"\n== organ_extra: {nrows} checks, {nfail} failures, {time.time() - t0:.1f}s")
    for r in reports:
        for f in r.failures:
            print(f"   FAIL {r.name}: {f['check']} = {f['value']} ({f['limit']})")
    sys.exit(1 if nfail else 0)


if __name__ == "__main__":
    main()
