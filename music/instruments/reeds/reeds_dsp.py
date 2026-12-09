"""DSP building blocks of the reeds folder (accordion, harmonica, bagpipe). Everything here is our own code.

  vresample(x, pos)            read a stereo take at fractional positions (vibrato, bends, glides)
  env_db(m), onset/steady      level curves of a recording
  best_match, find_loop        a long phase-matched loop in the steady part of a held note
  extend(x, loop, need)        the held sound, made as long as a note needs by repeating that loop
  tilt(x, fc, g_lo, g_hi)      a brightness shelf whose two gains move in time (pressure -> colour), click-free
  release_gain(...)            the reed coming to rest after the air stops: smooth onset, exponential decay
  smooth_ctrl, smooth_noise    control curves
  safety_limiter               transparent look-ahead limiter (idle on single notes)

vresample is a copy of core.resample's windowed-sinc kernel that takes a per-sample read position (core is not
edited; music/instruments/woodwinds carries the same copy). safety_limiter is copied from
music/instruments/mallets/mallets_common.py: folders never import each other.
"""
from __future__ import annotations

import numpy as np
from numba import njit
from scipy import signal

from core import SR

LN1000 = 6.907755278982137        # ln(1000): T60 -> decay rate

# ------------------------------------------------------------------------------------------- resampling
_ZC, _RES, _BETA = 32, 512, 9.0     # same kernel as core.resample


def _make_table():
    x = np.arange(_ZC * _RES + 2) / _RES
    win = np.kaiser(2 * len(x) - 1, _BETA)[len(x) - 1:]
    t = np.sinc(x) * win
    t[x >= _ZC] = 0.0
    return t.astype(np.float64)


_TABLE = _make_table()


@njit(cache=True, fastmath=True)
def _vres(x, pos, table, zc, res, cutoff):
    n, ch = x.shape
    m = len(pos)
    out = np.zeros((m, ch), dtype=np.float32)
    half = zc / cutoff
    for i in range(m):
        p = pos[i]
        ip = int(np.floor(p))
        frac = p - ip
        lo = int(np.ceil(frac - half))
        hi = int(np.floor(frac + half))
        a0 = 0.0
        a1 = 0.0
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
            a0 += w * x[j, 0]
            a1 += w * x[j, 1]
        out[i, 0] = a0 * cutoff
        out[i, 1] = a1 * cutoff
    return out


@njit(cache=True, fastmath=True)
def _vres1(x, pos, table, zc, res, cutoff):
    n = x.shape[0]
    m = len(pos)
    out = np.zeros(m, dtype=np.float64)
    half = zc / cutoff
    for i in range(m):
        p = pos[i]
        ip = int(np.floor(p))
        frac = p - ip
        lo = int(np.ceil(frac - half))
        hi = int(np.floor(frac + half))
        a0 = 0.0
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
            a0 += (table[i0] + (table[i0 + 1] - table[i0]) * fr) * x[j]
        out[i] = a0 * cutoff
    return out


def vresample(x: np.ndarray, pos: np.ndarray) -> np.ndarray:
    """Read x (mono (n,) or stereo (n, 2)) at fractional positions `pos` (input samples), band-limited for the
    fastest step. Mono in -> float64 mono out."""
    step = float(np.diff(pos).max()) if len(pos) > 1 else 1.0
    cutoff = min(1.0, 1.0 / max(step, 1e-6))
    pos = np.ascontiguousarray(pos, dtype=np.float64)
    if x.ndim == 1:
        return _vres1(np.ascontiguousarray(x, dtype=np.float32), pos, _TABLE, _ZC, _RES, float(cutoff))
    return _vres(np.ascontiguousarray(x, dtype=np.float32), pos, _TABLE, _ZC, _RES, float(cutoff))


def depitch(m: np.ndarray, curve) -> np.ndarray:
    """Remove a slow pitch curve from a mono recording: `curve` is [[t_seconds, cents], ...] of the recording's
    own time; where it is +c cents the recording is read 2^(c/1200) slower. Times shift by well under 1 %."""
    c = np.asarray(curve, dtype=float)
    n = len(m)
    cents = np.interp(np.arange(n) / SR, c[:, 0], c[:, 1])
    out_idx = np.concatenate([[0.0], np.cumsum(2.0 ** (cents[:-1] / 1200.0))])     # output index of each input sample
    pos = np.interp(np.arange(int(out_idx[-1])), out_idx, np.arange(n, dtype=np.float64))
    return vresample(np.asarray(m, dtype=np.float32), pos)


# ------------------------------------------------------------------------------------------- level curves
def env_db(m: np.ndarray, win: float = 0.02, hop: float = 0.005) -> tuple[np.ndarray, np.ndarray]:
    """(window start times s, RMS level dB) of a mono signal."""
    w, h = max(1, int(win * SR)), max(1, int(hop * SR))
    c = np.concatenate([[0.0], np.cumsum(np.asarray(m, dtype=np.float64) ** 2)])
    st = np.arange(0, max(1, len(m) - w), h)
    return st / SR, 10 * np.log10((c[st + w] - c[st]) / w + 1e-14)


def rise(n: int) -> np.ndarray:
    if n <= 0:
        return np.zeros(0)
    return 0.5 - 0.5 * np.cos(np.pi * (np.arange(n) + 0.5) / n)


def smooth_ctrl(x: np.ndarray, tau: float, fs: float) -> np.ndarray:
    """One-pole smoothing forwards and backwards (zero phase) of a control curve sampled at fs."""
    if tau <= 0 or len(x) < 8:
        return np.asarray(x, dtype=np.float64)
    a = np.exp(-1.0 / (tau * fs))
    b = [1.0 - a]
    aa = [1.0, -a]
    pad = int(min(len(x) - 1, 6 * tau * fs))
    return signal.filtfilt(b, aa, np.asarray(x, dtype=np.float64), padtype="odd", padlen=pad) if pad > 3 else np.asarray(x, dtype=np.float64)


def smooth_noise(n: int, rate_hz: float, fs: float, rng: np.random.Generator) -> np.ndarray:
    """Band-limited random wander, roughly -1..1, n points at fs (cubic through random knots)."""
    from scipy.interpolate import CubicSpline
    k = max(4, int(n * rate_hz / fs) + 4)
    pts = rng.uniform(-1, 1, k)
    return np.clip(CubicSpline(np.linspace(0, n, k), pts)(np.arange(n)), -1.5, 1.5) / 1.5


# ------------------------------------------------------------------------------------------- loops
def best_match(template: np.ndarray, x: np.ndarray, lo: int, hi: int) -> tuple[int, float]:
    """End index i in [lo, hi] whose window x[i - len(t): i] correlates best with `template` (mono). (i, rho)."""
    t = template.astype(np.float64)
    L = len(t)
    a0 = max(0, lo - L)
    seg = x[a0:hi].astype(np.float64)
    if len(seg) < L + 1:
        return hi, 0.0
    corr = signal.fftconvolve(seg, t[::-1], mode="valid")
    c = np.concatenate([[0.0], np.cumsum(seg * seg)])
    en = c[L:] - c[:-L]
    rho = corr / np.sqrt(en * float(t @ t) + 1e-30)
    ends = a0 + np.arange(len(rho)) + L
    ok = (ends >= lo) & (ends <= hi)
    rho = np.where(ok, rho, -2.0)
    j = int(np.argmax(rho))
    return int(ends[j]), float(rho[j])


def find_loop(m: np.ndarray, t0: float, t1: float, xfade: float, min_len: float, tries: int = 12) -> dict:
    """Loop [ls, le) inside the steady part [t0, t1] (s) of a mono recording. The seam blends m[le - X: le] into
    m[ls - X: ls]: both windows should be the same wave. ls is tried at `tries` points in the first third of the
    steady part, le is searched in its last part (at least min_len after ls); the pair with the best correlation
    over the crossfade window, minus 0.05 per dB of level mismatch, wins. Times in seconds."""
    X = int(xfade * SR)
    a, b = int(t0 * SR), int(t1 * SR)
    span = b - a
    best = None
    ls_hi = a + max(X + 1, int(span * 0.40))
    for ls in np.linspace(a + X + 1, max(a + X + 2, ls_hi), tries).astype(int):
        le_lo = ls + int(min_len * SR)
        le_hi = b
        if le_hi - le_lo < 64:
            continue
        # prefer a late end: search the last 45 % of what is available
        le_lo = max(le_lo, le_hi - max(int(0.45 * (le_hi - ls)), 2048))
        tmpl = m[ls - X: ls]
        le, rho = best_match(tmpl, m, le_lo, le_hi)
        l1 = 10 * np.log10(np.mean(m[ls - X: ls] ** 2) + 1e-20)
        l2 = 10 * np.log10(np.mean(m[le - X: le] ** 2) + 1e-20)
        score = rho - 0.05 * abs(l1 - l2) + 0.02 * (le - ls) / max(span, 1)
        if best is None or score > best["score"]:
            best = {"ls": ls / SR, "le": le / SR, "rho": round(rho, 4), "level_diff_db": round(float(l2 - l1), 2),
                    "xfade": xfade, "score": score}
    if best is None:
        raise ValueError(f"no loop fits in [{t0:.2f}, {t1:.2f}] s")
    best.pop("score")
    return best


def xfade_gains(n: int, rho: float) -> tuple[np.ndarray, np.ndarray]:
    """Fade-out / fade-in gains for a seam whose two sides correlate by rho: linear (sum 1) for identical waves,
    equal power for unrelated ones, the power-preserving law in between."""
    t = (np.arange(n) + 0.5) / n
    a, b = 1.0 - t, t
    r = float(np.clip(rho, 0.0, 1.0))
    norm = np.sqrt(a * a + b * b + 2.0 * r * a * b)
    return a / norm, b / norm


def extend(x: np.ndarray, loop: dict, need: int) -> np.ndarray:
    """The take's held sound, at least `need` samples long: x up to the loop end, then the loop [ls, le) again and
    again, each seam a crossfade of loop["xfade"] seconds. The recording's own ending is never included."""
    ls, le, lx = int(loop["ls"] * SR), int(loop["le"] * SR), int(loop["xfade"] * SR)
    if need <= le - lx:
        return x[: max(need, 1)]
    a, b = xfade_gains(lx, loop["rho"])
    if x.ndim == 2:
        a, b = a[:, None], b[:, None]
    seam = (x[le - lx: le].astype(np.float64) * a + x[ls - lx: ls].astype(np.float64) * b).astype(np.float32)
    body = x[ls: le - lx]
    period = len(seam) + len(body)                     # = le - ls
    reps = int(np.ceil((need - (le - lx)) / period)) + 1
    parts = [x[: le - lx]] + [seam, body] * reps
    return np.concatenate(parts)[:need]


# ------------------------------------------------------------------------------------------- colour
@njit(cache=True, fastmath=True)
def _tilt(x, a, g_lo, g_hi):
    n = x.shape[0]
    out = np.empty_like(x)
    s = 0.0
    for i in range(n):
        v = x[i]
        s = a * s + (1.0 - a) * v            # low band (one pole); high band = v - s: they sum to v exactly
        out[i] = g_lo[i] * s + g_hi[i] * (v - s)
    return out


def tilt(x: np.ndarray, fc: float, g_lo: np.ndarray, g_hi: np.ndarray) -> np.ndarray:
    """A first-order shelf around fc on a mono signal whose low and high gains (linear, per sample) move in time.
    The split is a fixed filter and only the two gains move, so a fast swell cannot make the filter ring or
    click."""
    a = float(np.exp(-2.0 * np.pi * fc / SR))
    return _tilt(np.ascontiguousarray(x, dtype=np.float64), a, np.ascontiguousarray(g_lo, dtype=np.float64),
                 np.ascontiguousarray(g_hi, dtype=np.float64))


def eq_kernel(f_pts: np.ndarray, c_db: np.ndarray, n: int = 4095) -> np.ndarray:
    """Linear-phase FIR (n taps, odd) whose gain follows the points (Hz, dB): linear in dB over log frequency,
    held flat outside them. Applied with a centred convolution it is zero phase."""
    fr = np.fft.rfftfreq(n + 1, 1.0 / SR)
    lf = np.log2(np.maximum(fr, 1.0))
    g = np.interp(lf, np.log2(np.asarray(f_pts, dtype=float)), np.asarray(c_db, dtype=float))
    h = np.fft.irfft(10 ** (g / 20.0), n + 1)
    h = np.roll(h, n // 2)[:n]
    return h * np.hanning(n + 2)[1:-1]


def apply_fir(x: np.ndarray, h: np.ndarray) -> np.ndarray:
    """Centred (zero-phase) convolution of a mono signal with an odd-length kernel."""
    return signal.fftconvolve(x, h, mode="full")[len(h) // 2: len(h) // 2 + len(x)]


def upsample_ctrl(c: np.ndarray, n: int, block: int) -> np.ndarray:
    """Control curve (one value per `block` samples, value i at sample i * block) -> n samples, linear."""
    return np.interp(np.arange(n), np.arange(len(c)) * block, c)


# ------------------------------------------------------------------------------------------- release
def release_gain(n: int, gate: int, t60: float, onset: float = 0.012) -> np.ndarray:
    """Gain: 1 until `gate`, then an exponential decay with the given T60 whose rate fades in over `onset`
    seconds (the valve closing: no step in the slope, so no click), and a last fade to exact zero."""
    g = np.ones(n)
    if gate >= n:
        return g
    t = np.arange(n - gate) / SR
    on = max(onset, 1e-4)
    u = np.clip(t / on, 0.0, 1.0)
    ramp_int = np.where(t < on, on * (u ** 3 - 0.5 * u ** 4), on * 0.5 + (t - on))
    g[gate:] = np.exp(-(LN1000 / t60) * ramp_int)
    return g


def fade_to_zero(y: np.ndarray, end: int, sec: float = 0.03) -> np.ndarray:
    """Raised-cosine fade that reaches exact zero at sample `end` (and zero after it)."""
    k = int(min(sec * SR, end))
    if end < len(y):
        y[end:] = 0.0
    if k > 0:
        r = rise(k)[::-1]
        y[end - k: end] *= r[:, None] if y.ndim == 2 else r
    return y


# ------------------------------------------------------------------------------------------- limiter
@njit(cache=True)
def _release_smooth(g, coef):
    out = np.empty_like(g)
    cur = 1.0
    for i in range(g.shape[0]):
        v = g[i]
        if v < cur:
            cur = v
        else:
            cur = coef * cur + (1.0 - coef) * v
        out[i] = cur
    return out


def safety_limiter(x: np.ndarray, threshold_db: float = -1.5, knee_db: float = 1.0, lookahead: float = 0.004,
                   release: float = 0.12) -> tuple[np.ndarray, float]:
    """Transparent look-ahead peak limiter (stereo-linked). Silent below threshold - knee; it only catches the
    loudest chords. Returns (y, max gain reduction dB)."""
    from scipy.ndimage import minimum_filter1d, uniform_filter1d
    pk = np.abs(x).max(axis=1) if x.ndim == 2 else np.abs(x)
    lo = 10 ** ((threshold_db - knee_db) / 20.0)
    if len(pk) == 0 or pk.max() <= lo:
        return x, 0.0
    thr = 10 ** (threshold_db / 20.0)
    lvl = 20 * np.log10(np.maximum(pk, 1e-12))
    over = lvl - threshold_db
    gr = np.where(over <= -knee_db, 0.0, np.where(over >= knee_db, over, (over + knee_db) ** 2 / (4 * knee_db)))
    g = 10 ** (-gr / 20.0)
    g = np.minimum(g, np.where(pk > thr, thr / np.maximum(pk, 1e-12), 1.0))
    la = max(2, int(lookahead * SR))
    g = minimum_filter1d(g, size=2 * la + 1, mode="nearest")
    g = _release_smooth(g, float(np.exp(-1.0 / (release * SR))))
    g = uniform_filter1d(g, size=la, mode="nearest")
    g = np.minimum(g, 1.0)
    y = x * (g[:, None] if x.ndim == 2 else g)
    return y, float(-20 * np.log10(max(g.min(), 1e-12)))
