"""Sample preparation of the rhythm_bass folder: read one library file, convert it to 48 kHz mono, remove what
is below the note, put the onset at a fixed place, fade the ends. The result is cached on disk.

    x, info = prepared(path, f0_hz, kind)     # (n,) float32 at core.SR; info = {"pre": samples before the onset}

Both libraries are mono 24-bit 44.1 kHz. core.samples.load_sample would store every file as stereo float32
(2,744 files, 3.9 GB); this folder keeps its own mono cache in `<cache>/rhythm_bass/` (about 1.9 GB when every
take has been touched). The cache key is the file (path, size, mtime) plus the sha1 of THIS module's source, so
the cache follows the code: any edit here makes new entries (delete the folder to drop the old ones).

kind            high-pass (causal Butterworth, order 3)        onset placed at    notes
  "di"          0.5 x f0, clamped to 15..60 Hz                  20 ms              electric bass, pre-note finger noise kept
  "thump"       0.7 x f0, clamped to 25..80 Hz                  20 ms              ghost notes, staccato (their stop thump is subsonic)
  "rel"         0.7 x f0, clamped to 25..80 Hz                  0 (file start)     release samples: they begin at the stop
  "pizz"        0.5 x f0, clamped to 13..30 Hz                  3 ms               upright, plucked (the body's thump above 30 Hz stays)
  "arco"        0.5 x f0, clamped to 13..30 Hz                  10 ms              upright, bowed

Before anything else, flat tops at full scale are repaired (declip: four Meatbass pizzicato takes).
The high-pass is causal on purpose: a zero-phase filter would ring BEFORE the pluck. At f0 it costs less than
0.1 dB (order 3, corner at half the fundamental).
"""
from __future__ import annotations

import hashlib
import os
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy import signal

from core import SR
from core.paths import cache_dir
from core.resample import convert_rate

KINDS = {
    #          hp ratio, hp lo, hp hi, pre (s), onset threshold (x peak), fade in (s), fade out (s)
    "di":     (0.5, 15.0, 60.0, 0.020, 0.06, 0.003, 0.030),
    "thump":  (0.7, 25.0, 80.0, 0.020, 0.06, 0.003, 0.030),
    "rel":    (0.7, 25.0, 80.0, 0.000, 0.00, 0.0005, 0.030),
    "pizz":   (0.5, 13.0, 30.0, 0.003, 0.03, 0.001, 0.030),
    "arco":   (0.5, 13.0, 30.0, 0.010, 0.02, 0.004, 0.030),
}


@lru_cache(maxsize=1)
def code_hash() -> str:
    return hashlib.sha1(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:12]


def highpass_hz(f0_hz: float, kind: str) -> float:
    ratio, lo, hi = KINDS[kind][:3]
    return float(np.clip(ratio * f0_hz, lo, hi))


def declip(x: np.ndarray, thr: float = 0.9995) -> tuple[np.ndarray, int]:
    """Runs of three or more samples at full scale (a pluck recorded too hot: four Meatbass pizzicato takes, flat
    tops of 5-39 samples at the attack's peak) are replaced by the cubic through the samples on both sides and
    their slopes: a rounded peak instead of a flat top. Returns (x, repaired samples)."""
    a = np.abs(x) >= thr
    if int(a.sum()) < 3:
        return x, 0
    idx = np.nonzero(a)[0]
    fixed = 0
    x = x.copy()
    for r in np.split(idx, np.nonzero(np.diff(idx) > 1)[0] + 1):
        if len(r) < 3:
            continue
        i0, i1 = int(r[0]) - 1, int(r[-1]) + 1
        if i0 < 1 or i1 > len(x) - 2:
            continue
        n = i1 - i0
        m0, m1 = (x[i0] - x[i0 - 1]) * n, (x[i1 + 1] - x[i1]) * n
        u = np.arange(1, n) / n
        x[i0 + 1: i1] = ((2 * u ** 3 - 3 * u ** 2 + 1) * x[i0] + (u ** 3 - 2 * u ** 2 + u) * m0
                         + (-2 * u ** 3 + 3 * u ** 2) * x[i1] + (u ** 3 - u ** 2) * m1)
        fixed += n - 1
    return x, fixed


def _rise(n: int) -> np.ndarray:
    return 0.5 - 0.5 * np.cos(np.pi * (np.arange(n) + 0.5) / max(n, 1))


def _prepare(path: Path, f0_hz: float, kind: str) -> tuple[np.ndarray, int]:
    _, _, _, pre_s, thr, fin, fout = KINDS[kind]
    x, sr = sf.read(str(path), dtype="float64", always_2d=True)
    raw, _ = declip(x[:, 0])
    x = convert_rate(raw[:, None], sr, SR)[:, 0].astype(np.float64)
    x = x - x.mean()
    sos = signal.butter(3, highpass_hz(f0_hz, kind), "high", fs=SR, output="sos")
    x = signal.sosfilt(sos, x)
    pre = int(round(pre_s * SR))
    if thr > 0:
        a = np.abs(x)
        on = int(np.argmax(a > thr * a.max()))
        if on >= pre:
            x = x[on - pre:]
        else:
            x = np.concatenate([np.zeros(pre - on), x])
    n_in = max(8, int(fin * SR))
    x[:n_in] *= _rise(n_in)
    n_out = min(len(x), int(fout * SR))
    x[len(x) - n_out:] *= _rise(n_out)[::-1]
    return np.ascontiguousarray(x, dtype=np.float32), pre


_MEM: OrderedDict = OrderedDict()       # (path, f0, kind) -> array; least recently used dropped first
_MEM_BYTES = [0]
MEM_LIMIT = 768 << 20                   # bytes of prepared takes kept in memory per process


def prepared(path: str, f0_hz: float, kind: str) -> tuple[np.ndarray, dict]:
    """The prepared take (read-only array) and {"pre": samples before the onset}."""
    mk = (path, round(float(f0_hz), 4), kind)
    hit = _MEM.get(mk)
    if hit is not None:
        _MEM.move_to_end(mk)
        return hit, {"pre": int(round(KINDS[kind][3] * SR))}
    x, info = _prepared_disk(path, f0_hz, kind)
    _MEM[mk] = x
    _MEM_BYTES[0] += x.nbytes
    while _MEM_BYTES[0] > MEM_LIMIT and len(_MEM) > 1:
        _MEM_BYTES[0] -= _MEM.popitem(last=False)[1].nbytes
    return x, info


def _prepared_disk(path: str, f0_hz: float, kind: str) -> tuple[np.ndarray, dict]:
    p = Path(path)
    st = p.stat()
    key = hashlib.sha1(f"{p.resolve()}|{st.st_size}|{int(st.st_mtime)}|{f0_hz:.4f}|{kind}|{SR}|{code_hash()}".encode()).hexdigest()[:24]
    cpath = cache_dir("rhythm_bass") / (key + ".npy")
    pre = int(round(KINDS[kind][3] * SR))
    if cpath.exists():
        try:
            arr = np.load(cpath)
            arr.flags.writeable = False
            return arr, {"pre": pre}
        except Exception:
            pass
    x, pre = _prepare(p, f0_hz, kind)
    tmp = cpath.with_suffix(f".{os.getpid()}.tmp.npy")
    np.save(tmp, x)
    try:
        os.replace(tmp, cpath)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
    x.flags.writeable = False
    return x, {"pre": pre}
