"""Violins: DSP helpers (sample conditioning, variable-rate resampling, sustain extension, dynamic tilt).

Copied/adapted from core (core is read-only; see README "Changes to core functions"):
  vresample   = core.resample._core with a per-output-sample read position (so the pitch can glide during
                legato transitions and the anti-alias cutoff follows the local step). Same Kaiser-windowed sinc
                table (core.resample._TABLE), 32 zero crossings.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np
from numba import njit
from scipy import signal
from scipy.ndimage import uniform_filter1d

from core import SR
from core.analysis import _kweight
from core.paths import library
from core.resample import _RES, _TABLE, _ZC
from core.samples import load_sample

CTRL = 64          # control-rate block (samples) for dynamics and pitch curves


# ------------------------------------------------------------------------------------------ resampling
@njit(cache=True, fastmath=True)
def _vcore(x, pos, table, zc, res):
    n, ch = x.shape
    m = len(pos)
    out = np.zeros((m, 2), dtype=np.float32)
    for i in range(m):
        p = pos[i]
        if i + 1 < m:
            step = pos[i + 1] - p
        elif i > 0:
            step = p - pos[i - 1]
        else:
            step = 1.0
        cutoff = 1.0
        if step > 1.0:
            cutoff = 1.0 / step
        half = zc / cutoff
        ip = int(np.floor(p))
        frac = p - ip
        lo = int(np.ceil(frac - half))
        hi = int(np.floor(frac + half))
        acc0 = 0.0
        acc1 = 0.0
        for k in range(lo, hi + 1):
            j = ip + k
            if j < 0 or j >= n:
                continue
            d = abs((k - frac) * cutoff)
            if d >= zc:
                continue
            fi = d * res
            i0 = int(fi)
            fr = fi - i0
            w = table[i0] + (table[i0 + 1] - table[i0]) * fr
            acc0 += w * x[j, 0]
            acc1 += w * x[j, 1 if ch > 1 else 0]
        out[i, 0] = acc0 * cutoff
        out[i, 1] = acc1 * cutoff
    return out


def vresample(x: np.ndarray, pos: np.ndarray) -> np.ndarray:
    """Read stereo x at fractional input positions `pos` (one per output sample). Band-limited."""
    return _vcore(np.ascontiguousarray(x, dtype=np.float32), np.ascontiguousarray(pos, dtype=np.float64),
                  _TABLE, _ZC, _RES)


def positions(step: np.ndarray, start: float) -> np.ndarray:
    """Read positions from a per-sample step curve: pos[0] = start, pos[i] = start + sum(step[:i])."""
    pos = np.empty(len(step))
    pos[0] = 0.0
    np.cumsum(step[:-1], out=pos[1:])
    return pos + start


# ------------------------------------------------------------------------------------------ shapes
def smoothstep(u: np.ndarray) -> np.ndarray:
    u = np.clip(u, 0.0, 1.0)
    return u * u * (3 - 2 * u)


def raised(u: np.ndarray) -> np.ndarray:
    """0 -> 1 raised cosine on u in [0, 1] (clipped)."""
    return 0.5 - 0.5 * np.cos(np.pi * np.clip(u, 0.0, 1.0))


def release_shape(n: int, curve: float = 5.0) -> np.ndarray:
    if n <= 0:
        return np.zeros(0)
    t = (np.arange(n) + 0.5) / n
    return (np.exp(-curve * t) - np.exp(-curve)) / (1 - np.exp(-curve))


# ------------------------------------------------------------------------------------------ conditioning
def _frames_power(m: np.ndarray, hop: int) -> np.ndarray:
    nf = len(m) // hop
    return (m[: nf * hop].reshape(nf, hop) ** 2).mean(axis=1) + 1e-14


@lru_cache(maxsize=256)
def conditioned(file: str, onset_s: float, end_s: float | None, t_attack: float, keep_s: float = 0.0,
                sustained: bool = True, hi_db: float = 0.0, max_boost_db: float = 12.0,
                accent_db: float = 3.0, shape: str | None = None) -> np.ndarray:
    """A library sample prepared for playback (read-only float32 (n, 2) at SR):
      * the leading silence before the onset is cut (2 ms of pre-roll stay),
      * brightness calibration: the band above 1.8 kHz is scaled by hi_db (static, per sample; it evens
        out the take-to-take timbre jumps of the library, see violins_calib.brightness_fit),
      * sustained samples are cut before their recorded release (end_s) and their slow level envelope is
        flattened: after `t_attack` the 1 s smoothed level is held at the steady median (corrections up to
        +-max_boost_db, ramped in from keep_s to t_attack with a smoothstep), so recorded swells (the soft
        VSCO layer blooms by 8-14 dB over 2-3 s) do not pump inside long notes and sustain extension
        cannot pulse. Faster bow/vibrato fluctuations (< ~1 s) are untouched. The level is K-weighted
        (BS.1770 pre-filter), like the loudness meter. A recorded attack bump (the loud tremolo's accent)
        is held to at most accent_db above the steady level,
      * one-shots are cut at end_s (where their decay ends or the file's tail noise / a stray re-rise
        begins) with a 60 ms fade that lands on zero, and (shape = "spic" / "pizz") get a crisp envelope,
        see shape_oneshot."""
    x = load_sample(library("vsco2ce") / file)
    a = int(onset_s * SR)
    b = len(x) if end_s is None else min(len(x), int(end_s * SR))
    y = np.array(x[a:b], dtype=np.float64)
    y = signal.sosfilt(_HPF, y, axis=0)                 # nothing a violin plays lives below 70 Hz (G3 = 196 Hz)
    if abs(hi_db) > 0.01:
        y = tilt(y, np.full(len(y), hi_db))
    if sustained and end_s is not None:
        hop = 480                                       # 10 ms frames
        m = _kweight(y.mean(axis=1))                    # K-weighted: level what the loudness meter (and ear) sees
        p = _frames_power(m, hop)
        fast = 10 * np.log10(uniform_filter1d(p, 7, mode="nearest"))
        slow = 10 * np.log10(uniform_filter1d(p, 101, mode="nearest"))
        tf = (np.arange(len(p)) + 0.5) * hop / SR
        ref = float(np.median(slow[tf >= t_attack + 0.3])) if np.any(tf >= t_attack + 0.3) else float(np.median(slow))
        blend = smoothstep((tf - t_attack) / 0.6)       # fast envelope in the attack, slow one after
        env = fast * (1 - blend) + slow * blend
        w = smoothstep((tf - keep_s) / max(1e-3, t_attack - keep_s))
        g = w * np.clip(ref - env, -max_boost_db, max_boost_db)
        # accent ceiling: a recorded attack bump may stand at most `accent_db` above the steady level
        g = np.minimum(g, np.maximum(ref + accent_db - fast, -max_boost_db))
        g = uniform_filter1d(g, 5, mode="nearest")
        gs = np.interp(np.arange(len(y)) / SR, tf, g)
        y *= (10 ** (gs / 20))[:, None]
        # tiny fade at the cut end (it is never played to the end without a crossfade, but keep it clean)
        k = min(len(y), 480)
        y[-k:] *= np.linspace(1, 0, k)[:, None]
    elif end_s is not None:
        k = min(len(y), int(0.06 * SR))
        y[-k:] *= (0.5 + 0.5 * np.cos(np.pi * (np.arange(k) + 0.5) / k))[:, None]
        if shape:
            y = shape_oneshot(y, shape)
    # 1 ms fade-in from the cut point
    k = min(len(y), 48)
    y[:k] *= np.linspace(0, 1, k)[:, None]
    y = y.astype(np.float32)
    y.flags.writeable = False
    return y


# crisp one-shot envelopes: (dB below the peak where playback starts, ms to the peak, dB of decay target over
# the first `decay_ms` after the peak, slower slope after that dB/s, max boost dB, max cut dB)
SHAPES = {"spic": (20.0, 28.0, 18.0, 130.0, 50.0, 14.0, 24.0),
          "pizz": (24.0, 14.0, 12.0, 200.0, 30.0, 10.0, 18.0)}


def shape_oneshot(y: np.ndarray, kind: str) -> np.ndarray:
    """Transient shaping of an ensemble one-shot. The VSCO section spiccato builds up over 100-285 ms (the
    players' bounces are spread out) and the pizzicato peaks 15-140 ms after its first pluck: in 16th-note
    figures at 96 bpm (156 ms) the accent would land on the next note. This keeps every sample's texture
    (bow noise, ensemble beating, ring, room) and reshapes only its 15 ms envelope: playback starts where
    the build-up is `start_db` below the peak (5 ms earlier), the level reaches the peak after `peak_ms`
    (early part boosted, at most max_boost dB), and afterwards anything above a decay line (decay_db over
    decay_ms, then slope dB/s) is pulled down (at most max_cut dB; never boosted), so a late bulge of the
    ensemble cannot outweigh the attack."""
    start_db, peak_ms, decay_db, decay_ms, slope, max_boost, max_cut = SHAPES[kind]
    hop = 240                                                           # 5 ms frames
    m = y.mean(axis=1)
    p = _frames_power(m, hop)
    e = 10 * np.log10(uniform_filter1d(p, 3, mode="nearest"))
    lim = max(1, min(len(e), int(0.3 * SR / hop)))
    k_pk = int(np.argmax(e[:lim]))
    pk = e[k_pk]
    k_s = int(np.nonzero(e[: k_pk + 1] >= pk - start_db)[0][0])
    s0 = max(0, k_s * hop - int(0.005 * SR))
    y = y[s0:].copy()
    e = e[s0 // hop:]
    t = (np.arange(len(e)) + 0.5) * hop / SR
    tp = peak_ms / 1000.0
    td = decay_ms / 1000.0
    # the attack peak the boost can reach (the decay line hangs from it, so a late ensemble bulge is
    # always pulled under the attack)
    pa = min(pk, float(np.max(e[: max(1, int((tp + 0.01) * SR / hop))])) + max_boost)
    target = np.where(t < tp, pa - start_db + start_db * smoothstep(t / tp),
                      np.where(t < tp + td, pa - decay_db * (t - tp) / td, pa - decay_db - slope * (t - tp - td)))
    g = np.where(t < tp, np.clip(target - e, -3.0, max_boost), np.clip(target - e, -max_cut, 0.0))
    g = uniform_filter1d(g, 3, mode="nearest")
    gs = np.interp(np.arange(len(y)) / SR, t, g)
    y *= (10 ** (gs / 20))[:, None]
    k = min(len(y), int(0.003 * SR))
    y[:k] *= np.linspace(0, 1, k)[:, None]
    return y


def oneshot_end(m: np.ndarray, below_db: float = 50.0, rerise_db: float = 3.0) -> float:
    """Where a one-shot (spiccato, pizzicato) really ends, seconds from the start of m (onset-trimmed mono):
    the first point after the peak where the 50 ms envelope is `below_db` under the peak, or where, after a
    decay of at least 15 dB, it rises again by more than `rerise_db` (file-tail noise, a stray bounce, the
    next take bleeding in). Returns len(m)/SR if neither happens."""
    hop = 480
    p = _frames_power(m, hop)
    e = 10 * np.log10(uniform_filter1d(p, 5, mode="nearest"))
    i_pk = int(np.argmax(e[: max(1, int(0.25 * SR / hop))]))   # the pluck/bounce peak is early
    pk = e[i_pk]
    run = pk
    for i in range(i_pk, len(e)):
        run = min(run, e[i])
        if e[i] < pk - below_db:
            return (i + 1) * hop / SR
        if run < pk - 15.0 and e[i] > run + rerise_db:
            j = int(np.argmin(e[i_pk:i + 1])) + i_pk                # cut at the minimum before the re-rise
            return (j + 1) * hop / SR
    return len(m) / SR


def extend(xc: np.ndarray, need: int, loop_lo: float, rng: np.random.Generator,
           xfade: float = 1.2, seg_min: float = 3.0, seg_max: float = 6.0) -> np.ndarray:
    """Sustain extension: return >= need samples. The conditioned sample is played to its usable end, then
    continued with segments cut from its sustained part [loop_lo, end] at random (seeded) places, each
    joined with a long equal-power crossfade (the ensemble texture of two different moments is
    uncorrelated, so equal power keeps the level flat). A new segment never starts within 1.5 s of the
    material it fades against (no comb filtering from a signal crossfading with itself), and the varying
    segment lengths and positions leave no fixed loop period to hear."""
    n = len(xc)
    if n >= need:
        return xc
    xf = int(xfade * SR)
    lo = int(loop_lo * SR)
    avail = n - lo
    if avail < 2 * xf + int(1.0 * SR):     # too short to stitch: pad with silence (caller fades out anyway)
        return np.concatenate([xc, np.zeros((need - n, 2), dtype=np.float32)])
    fin = np.sin(0.5 * np.pi * (np.arange(xf) + 0.5) / xf)[:, None]
    fout = np.cos(0.5 * np.pi * (np.arange(xf) + 0.5) / xf)[:, None]
    pieces = [np.asarray(xc, dtype=np.float32)]
    total = n
    cur_src_end = n                      # source position (in xc) where the current material ends
    while total < need:
        seg_len = int(rng.uniform(seg_min, seg_max) * SR)
        seg_len = int(np.clip(seg_len, 2 * xf + SR // 2, avail))
        # candidate starts: anywhere in [lo, n - seg_len], away from the material being faded out
        hi = n - seg_len
        fade_src = cur_src_end - xf      # the outgoing material occupies [cur_src_end - xf, cur_src_end)
        for _ in range(12):
            s = int(rng.uniform(lo, max(lo + 1, hi)))
            if abs(s - fade_src) > int(1.5 * SR):
                break
        seg = xc[s: s + seg_len].astype(np.float32)
        prev = pieces[-1]
        tail = prev[-xf:] * fout + seg[:xf] * fin
        pieces[-1] = prev[:-xf]
        pieces.append(tail.astype(np.float32))
        pieces.append(seg[xf:])
        total += seg_len - xf
        cur_src_end = s + seg_len
    return np.concatenate(pieces)


# ------------------------------------------------------------------------------------------ dynamics -> timbre
_HPF = signal.butter(2, 70.0, "high", fs=SR, output="sos")
_SPLIT_HZ = 1800.0
_LP = signal.butter(1, _SPLIT_HZ, "low", fs=SR, output="sos")


@lru_cache(maxsize=512)
def _lp(fc: float, order: int) -> np.ndarray:
    return signal.butter(order, fc, "low", fs=SR, output="sos")


def tilt(buf: np.ndarray, hi_gain_db: np.ndarray, fc: float = _SPLIT_HZ, order: int = 1) -> np.ndarray:
    """Brightness: split at fc into low = Butterworth low-pass and high = input - low (complementary: low +
    high = input exactly, whatever the order) and scale the high band by a time-varying gain (per sample,
    dB). 0 dB = untouched. order 1 at 1.8 kHz is the gentle static per-sample calibration; order 2 at ~3 x f0
    is the dynamic (velocity / expression) brightness."""
    if np.max(np.abs(hi_gain_db)) < 0.05:
        return buf
    sos = _LP if (order == 1 and fc == _SPLIT_HZ) else _lp(round(float(fc), 1), int(order))
    low = signal.sosfilt(sos, buf, axis=0)
    high = buf - low
    return low + high * (10 ** (np.asarray(hi_gain_db) / 20))[:, None]
