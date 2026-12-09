"""Solo violin: the recordings (VSCO 2 CE "Solo Violin", 161 files) and how each is prepared for playing.

inventory()      one dict per recording, from the library's SFZ files: art (sus, trem, spic, pizz), file, key
                 (the pitch it SOUNDS: the Trem and spic files are named an octave low), layer (p / f), rr.
take(file)       the prepared recording, (n, 2) float32 at 48 kHz, read-only, cached in memory. Preparation
                 uses the numbers in calibration.json (solo_violin_calib.py measures them).

Preparation, every recording:
  * ONE microphone. The two channels of these recordings are a spaced pair in a room: per note their level
    differs by up to 8 dB and their partials have arbitrary phase against each other (correlation -0.8 .. +1
    per band), so the mono sum the mixer pans cancels different partials on every note. The left channel
    (the louder one on 12 of the 15 pitches, and the brighter one where the right is louder) is the signal;
    what the right microphone has that the left has not (the right channel minus its projection on the left,
    followed over 0.4 s, one-shots 0.15 s) is added as a side signal 12 dB down (left = signal + side,
    right = signal - side). The image is centred by construction (equal power left and right at every moment),
    the mono sum is exactly the one microphone.
  * a 4th-order high-pass at 0.72 x the recording's fundamental, at most 180 Hz (a violin's lowest note is
    196 Hz; several takes carry room rumble at 110 to 130 Hz that the gain of a soft take would lift), the
    silence before the onset cut.
Sustained recordings (sus, trem) are also cut before their recorded release, and two slow envelopes are
held steady from the end of the attack on: the loudness (1 s mean; the soft takes swell for a second and
drift by several dB, the tremolo takes start 7 to 18 dB hot) and the colour, the level of the band above the
8th harmonic against the rest (0.4 s mean; inside one soft take it wanders by up to 10 dB with the bow's
pressure, so a note would be brighter or duller by where in the take it is read). The bow's own faster movement and the
vibrato's amplitude are not touched. One-shots (spic, pizz) start 6 ms before they are 9 dB under their peak
(this player's spiccato lands softly: its loudest moment is 40 to 90 ms after the bow touches) and end where
their decay ends.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy import signal
from scipy.ndimage import uniform_filter1d

from core import SR
from core.analysis import _kweight
from core.paths import library
from core.samples import load_sample
from core.sfz import parse_sfz
from solo_violin_engine import frames_power, smoothstep, split_hi

HERE = Path(__file__).resolve().parent
CAL_PATH = HERE / "calibration.json"

SOURCES = {"sus": "SViolinVib.sfz", "trem": "SViolinTrem.sfz", "spic": "SViolinSpic.sfz", "pizz": "SViolinPizz.sfz"}
SUSTAINED = ("sus", "trem")
CHANNEL = 0                         # the microphone that is the signal (left)
SIDE_DB = -12.0                     # the second microphone's own part, relative to the first
# dynamics (d = velocity / 127 x expression): where the soft and the loud take sit, where the instrument
# changes from one to the other, and the dynamic the reference level refers to (velocity 96)
D_P, D_F, D_SWITCH, D_REF = 0.33, 0.80, 0.52, 96 / 127
HPF_REL, HPF_MAX = 0.72, 180.0      # high-pass: this x the take's fundamental, at most this (Hz)
PRE_ROLL = 0.002                    # s kept before the onset of a sustained take
# sustained takes: (seconds by which the level is steady, dB an attack may stand above the steady level,
#                   largest correction dB)
FLATTEN = {("sus", "p"): (0.25, 2.0, 12.0), ("sus", "f"): (0.15, 3.0, 8.0),
           ("trem", "p"): (0.06, 1.5, 20.0), ("trem", "f"): (0.06, 1.5, 20.0)}
COLOUR_MAX_DB = 10.0                # largest correction of a sustained take's colour drift
ONESHOT_START_DB = 9.0              # a one-shot starts ONESHOT_LEAD before it is this far under its peak
ONESHOT_LEAD = 0.006

# recordings that are not used (measured, README "Sources"): file name -> why
EXCLUDE = {
    "LLVln_Pizz_A3_p_RR1.wav": "peak -50 dBFS in a 16-bit file: 46 dB above the quantisation noise",
    "LLVln_Pizz_A3_p_RR2.wav": "peak -50 dBFS in a 16-bit file",
    "LLVln_Pizz_C7_f.wav": "no measurable pitch (periodic in 6 % of the frames): a click",
}
SOFT_PIZZ = ("soft pizzicato takes are not used: 9 of the 19 peak under -30 dBFS in 16-bit files, and against the "
             "loud takes their colour is erratic (-10 .. +10 dB above the 8th harmonic)")



@lru_cache(maxsize=64)
def _hpf(key: int) -> np.ndarray:
    fc = min(HPF_REL * 440.0 * 2 ** ((key - 69) / 12), HPF_MAX)
    return signal.butter(4, fc, "high", fs=SR, output="sos")


def inventory() -> list[dict]:
    lib = library("vsco2ce")
    out, seen = [], set()
    for art, sfz in SOURCES.items():
        for r in parse_sfz(lib / sfz):
            name = r.sample.name
            if name in seen:
                continue
            seen.add(name)
            low = name.lower()
            layer = "f" if ("_f_" in low or "_f." in low or "_v2_" in low) else "p"
            out.append({"art": art, "file": str(r.sample.relative_to(lib)).replace("\\", "/"), "name": name,
                        "key": int(r.root), "layer": layer, "rr": 1 if "rr2" in low else 0,
                        "excluded": EXCLUDE.get(name) or (SOFT_PIZZ if (art == "pizz" and layer == "p") else None)})
    out.sort(key=lambda d: (d["art"], d["key"], d["layer"], d["rr"]))
    return out


def raw(file: str) -> np.ndarray:
    return load_sample(library("vsco2ce") / file)


# ------------------------------------------------------------------------------------------ one microphone
def matrix(x: np.ndarray, ch: int, window: float = 0.4) -> np.ndarray:
    """Signal = channel `ch`; side = the other channel minus its projection on the signal, the projection
    followed over `window` seconds (10 ms frames, Hann), so signal and side stay uncorrelated, and left and
    right equally loud, at every moment; the side is scaled to SIDE_DB under the signal over the whole
    recording. Returns (n, 2): signal + side, signal - side."""
    x = np.asarray(x, dtype=np.float64)
    m, o = x[:, ch], x[:, 1 - ch]
    hop = 480
    nf = max(1, len(m) // hop)
    w = np.hanning(2 * max(1, int(window * SR / hop / 2)) + 3)[1:-1]
    w /= w.sum()

    def frames(v):
        return np.convolve(np.pad(v[: nf * hop].reshape(nf, hop).sum(axis=1), len(w) // 2, mode="edge"), w, mode="valid")
    a = frames(m * o) / (frames(m * m) + 1e-30)
    s = o - np.interp(np.arange(len(m)), (np.arange(nf) + 0.5) * hop, a) * m
    s = s - (float(np.dot(m, s)) / (float(np.dot(m, m)) + 1e-30)) * m      # and exactly over the whole recording
    s = s * (10 ** (SIDE_DB / 20) * np.sqrt((float(np.dot(m, m)) + 1e-30) / (float(np.dot(s, s)) + 1e-30)))
    return np.stack([m + s, m - s], axis=1)


# ------------------------------------------------------------------------------------------ sustained takes
def flatten_gain(m: np.ndarray, t_att: float, accent_db: float, max_db: float) -> tuple[np.ndarray, float]:
    """Gain curve (dB per sample) that holds the slow level of mono m at its steady median from t_att on, and
    the steady level (dB, K-weighted mean square). Before t_att only a bump above steady + accent_db is taken
    down. Level = K-weighted power in 10 ms frames; "slow" = 1 s mean, "fast" = 70 ms mean."""
    hop = 480
    p = frames_power(_kweight(m), hop)
    fast = 10 * np.log10(uniform_filter1d(p, 7, mode="nearest"))
    slow = 10 * np.log10(uniform_filter1d(p, 101, mode="nearest"))
    tf = (np.arange(len(p)) + 0.5) * hop / SR
    sel = tf >= t_att + 0.3
    ref = float(np.median(slow[sel])) if sel.any() else float(np.median(slow))
    blend = smoothstep((tf - t_att) / 0.6)                # the fast envelope in the attack, the slow one after
    env = fast * (1 - blend) + slow * blend
    w = smoothstep(tf / max(1e-3, t_att))
    g = w * np.clip(ref - env, -max_db, max_db)
    g = np.minimum(g, np.maximum(ref + accent_db - fast, -max_db))
    g = uniform_filter1d(g, 5, mode="nearest")
    return np.interp(np.arange(len(m)) / SR, tf, g), ref


def colour_gain(low: np.ndarray, high: np.ndarray, t_att: float) -> np.ndarray:
    """Gain curve (dB per sample) for the upper band that holds its slow level against the lower band
    (0.4 s mean of 10 ms frames: two vibrato swings, so the colour's movement inside a swing stays) at the
    take's median, from t_att on."""
    hop = 480
    ph = uniform_filter1d(frames_power(high.mean(axis=1), hop), 41, mode="nearest")
    pl = uniform_filter1d(frames_power(low.mean(axis=1), hop), 41, mode="nearest")
    r = 10 * np.log10(ph / pl)
    tf = (np.arange(len(r)) + 0.5) * hop / SR
    sel = tf >= t_att + 0.3
    ref = float(np.median(r[sel])) if sel.any() else float(np.median(r))
    g = smoothstep(tf / max(1e-3, t_att)) * np.clip(ref - r, -COLOUR_MAX_DB, COLOUR_MAX_DB)
    g = uniform_filter1d(g, 9, mode="nearest")
    return np.interp(np.arange(len(low)) / SR, tf, g)


def prepare_sustained(x: np.ndarray, ch: int, onset: float, end: float, t_att: float, accent_db: float,
                      max_db: float, key: float) -> np.ndarray:
    a = max(0, int((onset - PRE_ROLL) * SR))
    b = min(len(x), int(end * SR))
    y = matrix(x[a:b], ch)
    y = signal.sosfiltfilt(_hpf(int(key)), y, axis=0)
    low, high = split_hi(y, key)
    y = low + high * (10 ** (colour_gain(low, high, t_att) / 20))[:, None]
    g, _ = flatten_gain(0.5 * (y[:, 0] + y[:, 1]), t_att, accent_db, max_db)
    y *= (10 ** (g / 20))[:, None]
    k = min(len(y), 48)
    y[:k] *= np.linspace(0, 1, k)[:, None]
    k = min(len(y), 480)
    y[-k:] *= np.linspace(1, 0, k)[:, None]
    return y


# ------------------------------------------------------------------------------------------ one-shots
def oneshot_window(m: np.ndarray) -> tuple[float, float, float]:
    """(start s, end s, peak time s) of a one-shot in mono m: start = ONESHOT_LEAD before the 5 ms envelope
    first comes within ONESHOT_START_DB of its peak; end = where the 50 ms envelope has fallen 50 dB, or, after
    15 dB of decay, where it rises again by 3 dB (file-tail noise, a second bounce): the minimum before."""
    hop = 240
    e = 10 * np.log10(uniform_filter1d(frames_power(m, hop), 2, mode="nearest"))
    lim = max(1, min(len(e), int(0.3 * SR / hop)))
    k_pk = int(np.argmax(e[:lim]))
    k_s = int(np.nonzero(e[: k_pk + 1] >= e[k_pk] - ONESHOT_START_DB)[0][0])
    start = max(0.0, k_s * hop / SR - ONESHOT_LEAD)
    hop2 = 480
    e2 = 10 * np.log10(uniform_filter1d(frames_power(m, hop2), 5, mode="nearest"))
    i_pk = int(np.argmax(e2[: max(1, int(0.3 * SR / hop2))]))
    pk, run, end = e2[i_pk], e2[i_pk], len(m) / SR
    for i in range(i_pk, len(e2)):
        run = min(run, e2[i])
        if e2[i] < pk - 50.0:
            end = (i + 1) * hop2 / SR
            break
        if run < pk - 15.0 and e2[i] > run + 3.0:
            end = (int(np.argmin(e2[i_pk:i + 1])) + i_pk + 1) * hop2 / SR
            break
    return start, end, k_pk * hop / SR


def prepare_oneshot(x: np.ndarray, ch: int, start: float, end: float, key: int) -> np.ndarray:
    a = int(start * SR)
    b = min(len(x), int(end * SR))
    y = matrix(x[a:b], ch, 0.15)
    y = signal.sosfilt(_hpf(int(key)), y, axis=0)
    k = min(len(y), int(0.005 * SR))
    y[:k] *= (0.5 - 0.5 * np.cos(np.pi * (np.arange(k) + 0.5) / k))[:, None]
    k = min(len(y), int(0.06 * SR))
    y[-k:] *= (0.5 + 0.5 * np.cos(np.pi * (np.arange(k) + 0.5) / k))[:, None]
    return y


# ------------------------------------------------------------------------------------------ calibrated access
@lru_cache(maxsize=1)
def calibration() -> dict:
    return json.loads(CAL_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def by_file() -> dict:
    return {s["file"]: s for s in calibration()["samples"]}


@lru_cache(maxsize=256)
def take(file: str) -> np.ndarray:
    """The prepared recording (calibration.json holds its channel, onset and end), read-only float32."""
    s = by_file()[file]
    x = raw(file)
    if s["art"] in SUSTAINED:
        t_att, acc, mx = FLATTEN[(s["art"], s["layer"])]
        y = prepare_sustained(x, s["ch"], s["onset_s"], s["end_s"], t_att, acc, mx, s["key"])
    else:
        y = prepare_oneshot(x, s["ch"], s["start_s"], s["end_s"], s["key"])
    y = y.astype(np.float32)
    y.flags.writeable = False
    return y


def curve(points: list, rate: float, n: int, scale: float = 0.1) -> np.ndarray:
    """A stored curve (integers, `rate` points per second, value x scale) at the control rate SR / CTRL for
    n control blocks, cubic between the points and held flat past the last one."""
    from scipy.interpolate import CubicSpline
    from solo_violin_engine import CTRL
    y = np.asarray(points, dtype=float) * scale
    if len(y) < 4:
        return np.full(n, float(y.mean()) if len(y) else 0.0)
    t = np.arange(len(y)) / rate
    tq = np.minimum(np.arange(n) * CTRL / SR, t[-1])
    return CubicSpline(t, y)(tq)
