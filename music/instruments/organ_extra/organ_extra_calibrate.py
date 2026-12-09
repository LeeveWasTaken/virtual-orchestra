"""Measures what the two organs need and writes calibration.json.

    python music/instruments/organ_extra/organ_extra_calibrate.py            # both
    python music/instruments/organ_extra/organ_extra_calibrate.py chamber    # the recordings of organ_chamber
    python music/instruments/organ_extra/organ_extra_calibrate.py drawbar    # the key levels of organ_drawbar

organ_chamber, per recording (81 files): high-pass corner, the lag and polarity that bring the two microphones
into phase, the L/R balance, the start of the pipe's speech, the key release, the end of the file, the pitch of
every rank (FFT peak with parabolic interpolation on the held part), a long loop (best correlation), how far the
tone stands above what lies between its harmonics (the pipe's breath) and, in closed loop through the instrument,
the gain that puts one note at velocity 96 on its stop's level.
organ_drawbar: the gain per key that puts one note of the default registration at -20 LUFS (momentary max).
Run it after changing organ_extra_prep.py (bump PREP_VERSION there) or the engines. About 1 minute.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import numpy as np
from scipy import signal

HERE = Path(__file__).resolve().parent
for _p in (str(HERE.parents[1]), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import SR  # noqa: E402
from core.analysis import lufs_momentary_max  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.paths import library  # noqa: E402
from core.samples import load_sample  # noqa: E402
from core.theory import midi_to_hz, name_to_midi  # noqa: E402

import organ_extra_common as C  # noqa: E402
import organ_extra_prep as P  # noqa: E402

CAL_PATH = HERE / "calibration.json"
FOLDERS = {"8": "8'", "4": "4'", "full": "Full"}
# loop: one rank is a steady, near-periodic tone: a long loop, a short crossfade. The Full's ranks drift against
# each other by fractions of a cent, so their phases never line up twice and the mismatch at the seam grows with
# the length of the loop: its loop start is searched over the whole held part, the longest loop whose correlation
# is within LOOP_RHO_SLACK of the best is taken, and the seam is a long crossfade (one more slow beat)
LOOP_XFADE = {"8": 0.12, "4": 0.12, "full": 0.60}   # s
LOOP_END_BEFORE_REL = 0.30    # s
LOOP_START_AFTER_ONSET = {"8": 0.60, "4": 0.60, "full": 0.30}  # s after the onset where the crossfade may begin
LOOP_SEARCH = 1.2             # s span in which the loop start is searched (8', 4')
LOOP_MIN = {"8": 2.0, "4": 2.0, "full": 1.2}        # s, shortest loop
LOOP_RHO_SLACK = 0.01
HELD_PTP_MAX = 4.0            # dB: a recording whose held level swings more than this (100 ms windows) is left out
FULL_RANKS = (1, 2, 3, 4, 6, 8)   # partials of the key's 8' pitch at which the Full may have a rank
FULL_STRONG_DB = -14.0        # a partial this strong (re the strongest) counts as a rank that must be in tune
FULL_SPREAD_MAX = 12.0        # cents between the Full's ranks above which a recording is left out
FULL_FUND_MAX = 3.0           # the 8' fundamental stays within this many cents after tuning the Full
PURE_QUINT_CENTS = 1.955      # a quint rank is tuned pure: 3:1 lies this far above the tempered twelfth
BORROW_8_FROM_4 = (84, 86, 88)  # 8' keys played by the 4' rank an octave lower in key (reason in the zone)
BREATH_HALF_HZ = 14.0         # "at a harmonic" = within this (+ 0.4 % of the frequency) of it


def _envelope(x: np.ndarray, hop: float = 0.005) -> np.ndarray:
    """Power per `hop` frame (mean over both channels, so anti-phase channels do not cancel), dB."""
    w = int(hop * SR)
    nf = len(x) // w
    p = (x[: nf * w].astype(np.float64) ** 2).mean(axis=1).reshape(nf, w).mean(axis=1)
    return 10 * np.log10(p + 1e-16)


def _peak_hz(m: np.ndarray, f: float, cents: float = 60.0) -> tuple[float, float]:
    """(frequency, level dB) of the strongest spectral peak within +-cents of f (Hann, zero-padded, parabolic)."""
    n = 1 << int(np.ceil(np.log2(len(m) * 4)))
    S = np.abs(np.fft.rfft((m - m.mean()) * np.hanning(len(m)), n))
    lo, hi = int(f * 2 ** (-cents / 1200) * n / SR), int(np.ceil(f * 2 ** (cents / 1200) * n / SR))
    i = lo + int(np.argmax(S[lo: hi + 1]))
    a, b, c = (np.log(S[i - 1] + 1e-30), np.log(S[i] + 1e-30), np.log(S[i + 1] + 1e-30))
    den = a - 2 * b + c
    d = 0.5 * (a - c) / den if den != 0 else 0.0
    return (i + d) * SR / n, float(20 * np.log10(S[i] + 1e-30))


def tone_to_breath_db(m: np.ndarray, partials: list[float]) -> float:
    """Sound at the harmonics of the listed fundamentals against everything between them, from 0.75 x the lowest
    partial to 12 kHz, dB (Welch, Blackman-Harris). In these recordings what lies between is the pipe's breath."""
    nper = 1 << 15
    f, Pw = signal.welch(m, SR, nperseg=nper, noverlap=nper * 3 // 4, window="blackmanharris", scaling="spectrum")
    keep = np.zeros(len(f), dtype=bool)
    for f0 in partials:
        k = np.maximum(1.0, np.round(f / f0))
        keep |= np.abs(f - k * f0) < (BREATH_HALF_HZ + 0.004 * k * f0)
    band = (f >= 0.75 * min(partials)) & (f <= 12000.0)
    return float(10 * np.log10(Pw[band & keep].sum() / (Pw[band & ~keep].sum() + 1e-30)))


def measure_file(stop: str, path: Path, root: Path) -> dict:
    name = re.search(r"Room_([A-G]#?\d)_", path.name).group(1)
    filekey = name_to_midi(name) + 12                 # the library's "C1" is the keyboard's low C = MIDI 36
    mult = 2 if stop == "4" else 1
    f_low = midi_to_hz(filekey) * mult
    z = {"id": f"{stop}:{name}", "stop": stop, "file": str(path.relative_to(root)).replace("\\", "/"),
         "filekey": filekey, "nominal": filekey + (12 if stop == "4" else 0),
         "hp_hz": round(max(P.HP_MIN, P.HP_RATIO * f_low), 2), "use": True}
    x = P.highpass(load_sample(path).astype(np.float64), z["hp_hz"])
    # ---- landmarks -----------------------------------------------------------------------------------
    hop = 0.005
    env = _envelope(x, hop)
    held0 = float(np.median(env[env > np.percentile(env, 95) - 6.0]))
    above = env > held0 - 35.0
    i_on = int(np.argmax(above))
    z["onset"] = round(i_on * hop, 4)
    sm = np.convolve(10 ** (env / 10), np.ones(6) / 6, mode="same")           # 30 ms
    i_rel = len(sm) - 1 - int(np.argmax(10 * np.log10(sm[::-1] + 1e-16) > held0 - 3.0))
    z["rel"] = round(i_rel * hop, 4)
    z["end"] = round(len(x) / SR - 0.002, 4)
    s0, s1 = int((z["onset"] + 0.5) * SR), int((z["rel"] - 0.2) * SR)
    # ---- the two microphones -------------------------------------------------------------------------
    al = P.channel_lag(x, f_low, s0, s1)
    z["lag"], z["flip"] = round(al["lag"], 3), al["flip"]
    z["corr_before"], z["corr_after"] = round(al["corr_before"], 3), round(al["corr_after"], 3)
    x = P.apply_lag(x, z["lag"], z["flip"])
    bal = 10 * np.log10(np.mean(x[s0:s1, 0] ** 2) / np.mean(x[s0:s1, 1] ** 2))
    z["bal_db"] = round(float(bal), 2)
    gl, gr = P.balance_gains(z["bal_db"])
    x[:, 0] *= gl
    x[:, 1] *= gr
    m = x.mean(axis=1)
    z["held_db"] = round(float(10 * np.log10(np.mean(x[s0:s1] ** 2))), 2)
    w100 = int(0.1 * SR)
    nf = (s1 - s0) // w100
    e100 = 10 * np.log10((m[s0: s0 + nf * w100] ** 2).reshape(nf, w100).mean(axis=1) + 1e-20)
    z["held_ptp_db"] = round(float(np.ptp(e100)), 2)
    if z["held_ptp_db"] > HELD_PTP_MAX:
        z["use"] = False
        z["reason"] = f"its held level swings by {z['held_ptp_db']:.1f} dB (an unsteady pipe, or two beating)"
    # ---- pitch of every rank -------------------------------------------------------------------------
    f8 = midi_to_hz(filekey)
    ranks = {"8": (1,), "4": (2,), "full": FULL_RANKS}[stop]
    meas = {k: _peak_hz(m[s0:s1], f8 * k) for k in ranks}
    top = max(v[1] for v in meas.values())
    cents = {k: 1200 * np.log2(meas[k][0] / (f8 * k)) - (PURE_QUINT_CENTS if k in (3, 6) else 0.0) for k in ranks}
    if stop == "full":
        strong = [k for k in ranks if meas[k][1] - top >= FULL_STRONG_DB]
        octs = [k for k in (1, 2, 4) if k in strong] or [1]
        w = np.array([10 ** (meas[k][1] / 10) for k in octs])
        c = float(np.sum(w * np.array([cents[k] for k in octs])) / w.sum())
        c = float(np.clip(c, cents[1] - FULL_FUND_MAX, cents[1] + FULL_FUND_MAX))
        z["ranks"] = [f"{k}x" for k in strong]
        z["rank_spread"] = round(float(max(cents[k] for k in strong) - min(cents[k] for k in strong)), 2)
        if z["rank_spread"] > FULL_SPREAD_MAX:
            z["use"] = False
            z["reason"] = (z.get("reason", "") + "; " if z.get("reason") else "") + ("its ranks are " + f"{z['rank_spread']:.0f}" + " cents apart ("
                           + ", ".join(f"{k}x {cents[k]:+.1f}" for k in strong)
                           + "): no tuning puts all of them within 5 cents")
        keep = strong
    else:
        c = float(cents[ranks[0]])
        keep = list(ranks)
    z["rank_cents"] = {str(k): round(float(cents[k]), 2) for k in keep}
    z["rank_db"] = {str(k): round(float(meas[k][1] - top), 1) for k in keep}
    z["tune_cents"] = round(c, 2)
    z["sound"] = round(z["nominal"] + c / 100.0, 5)       # the pitch its reference rank sounds, fractional MIDI
    # every rank's own frequency, reduced to the octave of the lowest one, marks where its harmonics lie
    z["breath_db"] = round(tone_to_breath_db(m[s0:s1], [float(meas[k][0]) for k in keep]), 1)
    # ---- loop ----------------------------------------------------------------------------------------
    lx = int(LOOP_XFADE[stop] * SR)
    le = int((z["rel"] - LOOP_END_BEFORE_REL) * SR)
    lo = int((z["onset"] + LOOP_START_AFTER_ONSET[stop]) * SR) + lx
    if stop == "full":
        first, curve = C.match_curve(m[le - lx: le], m, lo, le - int(LOOP_MIN[stop] * SR))
        k = int(np.argmax(curve >= curve.max() - LOOP_RHO_SLACK))      # the earliest start that is nearly the best
        k += int(np.argmax(curve[k: k + int(0.02 * SR)]))              # ... at its own local peak
        ls, rho = first + k, float(curve[k])
    else:
        ls, rho = C.best_match(m[le - lx: le], m, lo, min(lo + int(LOOP_SEARCH * SR), le - int(LOOP_MIN[stop] * SR)))
    z["loop"] = {"ls": round(ls / SR, 5), "le": round(le / SR, 5), "xfade": LOOP_XFADE[stop], "rho": round(rho, 4)}
    a = 10 * np.log10(np.mean(m[le - lx: le] ** 2) + 1e-20)
    b = 10 * np.log10(np.mean(m[ls - lx: ls] ** 2) + 1e-20)
    z["loop"]["level_step_db"] = round(float(b - a), 2)
    z["gain_db"] = 0.0
    return z


def calibrate_chamber() -> dict:
    import organ_extra_chamber as CH
    root = library(P.LIB)
    zones = []
    for stop, folder in FOLDERS.items():
        files = sorted((root / P.LIB_DIR / folder).glob("*.wav"),
                       key=lambda q: name_to_midi(re.search(r"Room_([A-G]#?\d)_", q.name).group(1)))
        for p in files:
            zones.append(measure_file(stop, p, root))
    # the three highest 8' recordings are 20-30 dB weaker than the rest of the rank and noisy: those keys are
    # played by the 4' rank an octave lower in key, which sounds the same pitch (an organ builder's "extension")
    med8 = float(np.median([z["held_db"] for z in zones if z["stop"] == "8"]))
    for z in zones:
        if z["stop"] == "8" and z["filekey"] in BORROW_8_FROM_4:
            z["use"] = False
            z["reason"] = (f"held level {z['held_db']:.0f} dB (the rank's median is {med8:.0f}), only "
                           f"{z['breath_db']:.0f} dB above its noise: played by the 4' rank an octave lower in key")
    for k in BORROW_8_FROM_4:
        src = next(z for z in zones if z["stop"] == "4" and z["nominal"] == k)
        b = dict(src)
        b["loop"] = dict(src["loop"])
        b["id"] = "8<-" + src["id"]
        b["stop"] = "8"
        b["borrowed"] = True
        zones.append(b)
    cal = {"prep_version": P.PREP_VERSION, "library": P.LIB, "folder": P.LIB_DIR, "zones": zones}
    # ---- closed loop: the gain that puts one note at velocity 96 on its stop's level -------------------
    inst = CH.OrganChamber(calibration=cal)
    for z in zones:
        if not z["use"]:
            continue
        reg = {"8": "8", "4": "4", "full": "full"}[z["stop"]]
        pitch = z["nominal"]
        y = inst.render([NoteEvent(pitch, 0.0, 2.0, 96, "sustain", params={"registration": reg, "_zone": z["id"]})],
                        strict=False)
        z["gain_db"] = round(CH.STOP_LUFS[z["stop"]] - lufs_momentary_max(y), 2)
    return cal


def calibrate_drawbar() -> dict:
    import organ_extra_drawbar as DB
    inst = DB.OrganDrawbar(calibrated=False)
    lo, hi = inst.ranges["sustain"]
    pitches = list(range(int(lo), int(hi) + 1))
    raw = []
    for p in pitches:
        # three seeds: the rotary speaker's phase at the loudest 400 ms differs with the seed
        v = [lufs_momentary_max(inst.render([NoteEvent(p, 0.0, 2.0, 96, "sustain")], seed=s)) for s in (1, 2, 3)]
        raw.append(float(np.mean(v)))
    raw = np.array(raw)
    # a smooth curve over the keys (5-key running mean of the measured levels): the calibration follows the
    # instrument's slope over the keyboard, not the accidents of single keys
    pad = np.pad(raw, 2, mode="edge")
    sm = np.convolve(pad, np.ones(5) / 5, mode="valid")
    return {"pitch": pitches, "gain_db": [round(float(-20.0 - v), 2) for v in sm],
            "raw_lufs": [round(float(v), 2) for v in raw]}


def main(which: list[str]) -> None:
    t0 = time.time()
    cal = json.loads(CAL_PATH.read_text(encoding="utf-8")) if CAL_PATH.exists() else {}
    if not which or "chamber" in which:
        ch = calibrate_chamber()
        cal.update(ch)
        used = [z for z in ch["zones"] if z["use"]]
        print(f"chamber: {len(ch['zones'])} zones, {len(used)} used; {time.time() - t0:.1f}s")
        for z in ch["zones"]:
            if not z["use"]:
                print(f"  not used {z['id']}: {z['reason']}")
    if not which or "drawbar" in which:
        cal["organ_drawbar"] = calibrate_drawbar()
        g = np.array(cal["organ_drawbar"]["gain_db"])
        print(f"drawbar: key gains {g.min():+.2f} .. {g.max():+.2f} dB; {time.time() - t0:.1f}s")
    CAL_PATH.write_text(json.dumps(cal, indent=1), encoding="utf-8", newline="\n")
    print("wrote", CAL_PATH)


if __name__ == "__main__":
    main(sys.argv[1:])
