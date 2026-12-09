"""organ_chamber: what is done to each recording before it is played (deterministic, in memory, no disk cache
of its own: one file takes about 60 ms and core.samples already caches the 48 kHz conversion).

  1. high-pass below the pipe's lowest partial (zero phase): room rumble and handling noise under the note
  2. the two microphones are brought into phase. These are near-pure tones recorded with a spaced pair in a small
     room: the phase between the channels is arbitrary from note to note (measured L/R correlation -0.87 .. +1.00),
     so some notes all but vanish in mono. The right channel is flipped if that helps and then shifted by at most
     a quarter period so the channels correlate as well as they can
  3. the level difference between the channels (up to 14 dB from the room's standing waves at one microphone)
     is reduced to a quarter, at most 1.5 dB

Nothing is denoised: what lies between the harmonics of these recordings is the pipe's own breath (narrow bands
of wind noise around each partial, measured in the README), not hiss.

The numbers per file (cut-off, lag, flip, balance) are measured by organ_extra_calibrate.py and stored in
calibration.json; `prepared(zone)` applies them.
"""
from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy import signal

HERE = Path(__file__).resolve().parent
if str(HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(HERE.parents[1]))

from core import SR  # noqa: E402
from core.paths import library  # noqa: E402
from core.resample import resample  # noqa: E402
from core.samples import load_sample  # noqa: E402

PREP_VERSION = 1              # bump when this file changes what `prepared` returns: calibration.json records it
LIB = "vcsl"
LIB_DIR = "Aerophones/Edge-blown Aerophones/Renaissance Organ"
HP_RATIO = 0.55               # high-pass corner = HP_RATIO x the lowest partial (>= HP_MIN Hz)
HP_MIN = 25.0
BAL_KEEP = 0.25               # share of the recorded L/R level difference that is kept
BAL_MAX_DB = 1.5


def zone_path(z: dict) -> Path:
    return library(LIB) / z["file"]


def highpass(x: np.ndarray, fc: float) -> np.ndarray:
    sos = signal.butter(2, fc, "high", fs=SR, output="sos")
    return signal.sosfiltfilt(sos, x, axis=0)


def channel_lag(x: np.ndarray, f_low: float, s0: int, s1: int) -> dict:
    """Best alignment of the right channel to the left on x[s0:s1]: polarity and a lag of at most a quarter period
    of the lowest partial (+2 samples). corr = max over lags of sign * sum L[n] R[n + lag], normalised."""
    L = x[s0:s1, 0].astype(np.float64)
    R = x[s0:s1, 1].astype(np.float64)
    L = L - L.mean()
    R = R - R.mean()
    quarter = SR / f_low / 4.0
    ml = int(np.ceil(quarter)) + 2
    n = len(L)
    nf = 1 << int(np.ceil(np.log2(2 * n)))
    c = np.fft.irfft(np.conj(np.fft.rfft(L, nf)) * np.fft.rfft(R, nf), nf)   # c[k] = sum L[n] R[n + k]
    lags = np.arange(-ml, ml + 1)
    cc = c[lags % nf] / (np.sqrt(np.dot(L, L) * np.dot(R, R)) + 1e-20)
    before = float(cc[ml])
    i = int(np.argmax(np.abs(cc)))
    flip = bool(cc[i] < 0)
    v = np.abs(cc)
    frac = 0.0
    if 0 < i < len(v) - 1:
        a, b, d = v[i - 1], v[i], v[i + 1]
        den = a - 2 * b + d
        frac = float(0.5 * (a - d) / den) if den != 0 else 0.0
    return {"lag": float(lags[i] + np.clip(frac, -0.5, 0.5)), "flip": flip, "corr_before": before,
            "corr_after": float(v[i])}


def apply_lag(x: np.ndarray, lag: float, flip: bool) -> np.ndarray:
    """Right channel advanced by `lag` samples (fractional, windowed sinc) and flipped if asked."""
    r = resample(np.ascontiguousarray(x[:, 1], dtype=np.float32), 1.0, out_len=len(x), start=float(lag))
    y = np.empty_like(x, dtype=np.float64)
    y[:, 0] = x[:, 0]
    y[:, 1] = -r if flip else r
    return y


def balance_gains(bal_db: float) -> tuple[float, float]:
    """Channel gains that turn a recorded L-R level difference of bal_db into BAL_KEEP of it (<= BAL_MAX_DB),
    with the summed power unchanged to first order."""
    target = float(np.clip(BAL_KEEP * bal_db, -BAL_MAX_DB, BAL_MAX_DB))
    d = (target - bal_db) / 2.0
    return 10 ** (d / 20), 10 ** (-d / 20)


def prepare(path: Path, z: dict) -> np.ndarray:
    x = load_sample(path).astype(np.float64)
    x = highpass(x, z["hp_hz"])
    x = apply_lag(x, z["lag"], z["flip"])
    gl, gr = balance_gains(z["bal_db"])
    x[:, 0] *= gl
    x[:, 1] *= gr
    return x


@lru_cache(maxsize=None)
def _prepared(file: str, hp: float, lag: float, flip: bool, bal: float) -> np.ndarray:
    z = {"file": file, "hp_hz": hp, "lag": lag, "flip": flip, "bal_db": bal}
    y = prepare(zone_path(z), z).astype(np.float32)
    y.flags.writeable = False
    return y


def prepared(z: dict) -> np.ndarray:
    """The zone's recording after the three steps above: (n, 2) float32 at 48 kHz, read-only."""
    return _prepared(z["file"], float(z["hp_hz"]), float(z["lag"]), bool(z["flip"]), float(z["bal_db"]))
