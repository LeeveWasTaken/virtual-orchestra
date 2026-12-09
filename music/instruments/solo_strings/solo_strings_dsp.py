"""Solo strings: DSP helpers. Everything here is mono (both sources are mono recordings).

Copied or adapted from core (core is read-only; README "Copies of core functions"):
  vresample    core.resample._core with one read position per output sample (vibrato, slides), same
               Kaiser-windowed sinc table, the anti-alias cutoff follows the local step.
  yin_track    core.analysis.pitch_track_yin, returning the frame times and energies too (the core function
               drops quiet frames, so its frames cannot be placed in time).
"""
from __future__ import annotations

import numpy as np
from numba import njit
from scipy import fft as sfft
from scipy import signal

from core import SR
from core.resample import _RES, _TABLE, _ZC

CTRL = 32          # control-rate block (samples): dynamics, vibrato and pitch curves


# ------------------------------------------------------------------------------------------ resampling
@njit(cache=True, fastmath=True)
def _vcore(x, pos, table, zc, res):
    n = len(x)
    m = len(pos)
    out = np.zeros(m, dtype=np.float64)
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
        acc = 0.0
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
            acc += (table[i0] + (table[i0 + 1] - table[i0]) * fr) * x[j]
        out[i] = acc * cutoff
    return out


def vresample(x: np.ndarray, pos: np.ndarray) -> np.ndarray:
    """Read mono x at fractional input positions `pos` (one per output sample). Band-limited. float64."""
    return _vcore(np.ascontiguousarray(x, dtype=np.float32), np.ascontiguousarray(pos, dtype=np.float64),
                  _TABLE, _ZC, _RES)


def positions(step: np.ndarray, start: float) -> np.ndarray:
    """Read positions from a per-sample step curve: pos[0] = start, pos[i] = start + sum(step[:i])."""
    pos = np.empty(len(step))
    pos[0] = 0.0
    np.cumsum(step[:-1], out=pos[1:])
    return pos + start


# ------------------------------------------------------------------------------------------ shapes
def smoothstep(u):
    u = np.clip(u, 0.0, 1.0)
    return u * u * (3 - 2 * u)


def raised(u):
    """0 -> 1 raised cosine on u in [0, 1] (clipped)."""
    return 0.5 - 0.5 * np.cos(np.pi * np.clip(u, 0.0, 1.0))


def release_shape(n: int, curve: float = 5.0) -> np.ndarray:
    """1 -> 0 over n samples, exponential, landing exactly on 0."""
    if n <= 0:
        return np.zeros(0)
    t = (np.arange(n) + 0.5) / n
    return (np.exp(-curve * t) - np.exp(-curve)) / (1 - np.exp(-curve))


def smooth_noise(n: int, rate_hz: float, fs: float, rng: np.random.Generator) -> np.ndarray:
    """Band-limited wander in about -1..1 (cosine-interpolated random points), at sample rate fs."""
    k = max(3, int(n * rate_hz / fs) + 3)
    pts = rng.uniform(-1, 1, k)
    x = np.arange(n) * rate_hz / fs
    i = np.minimum(x.astype(int), k - 2)
    f = x - i
    w = 0.5 - 0.5 * np.cos(np.pi * f)
    return pts[i] * (1 - w) + pts[i + 1] * w


def hz(pitch: float) -> float:
    return 440.0 * 2.0 ** ((pitch - 69.0) / 12.0)


# ------------------------------------------------------------------------------------------ loudness, envelopes
def _kweight_sos(fs: float = SR) -> np.ndarray:
    from core.dsp import biquad
    return np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0, fs), biquad("highpass", 38.0, 0.5, 0.0, fs)])


_KW = _kweight_sos()


def kweighted(x: np.ndarray) -> np.ndarray:
    return signal.sosfilt(_KW, x)


def env_db(x: np.ndarray, win: float, hop: float = 0.005, kw: bool = False) -> tuple[np.ndarray, np.ndarray]:
    """(window centres s, mean-square level dB) of mono x; kw: K-weighted first."""
    m = kweighted(x) if kw else np.asarray(x, dtype=np.float64)
    h, w = max(1, int(hop * SR)), max(2, int(win * SR))
    if len(m) <= w:
        return np.array([len(m) / 2 / SR]), np.array([10 * np.log10(np.mean(m ** 2) + 1e-14)])
    c = np.concatenate([[0.0], np.cumsum(m ** 2)])
    idx = np.arange(0, len(m) - w, h)
    return (idx + w / 2) / SR, 10 * np.log10((c[idx + w] - c[idx]) / w + 1e-14)


def lufs_like(x: np.ndarray) -> float:
    """BS.1770 level of a steady mono segment as it will read on the meter when played on both channels."""
    k = kweighted(x)[min(len(x) // 4, 4800):]
    return float(-0.691 + 10 * np.log10(2.0 * np.mean(k ** 2) + 1e-20))


def hann_smooth(v: np.ndarray, n: int) -> np.ndarray:
    """Moving average with a Hann window of n points, edges normalised."""
    n = int(max(1, n))
    if n < 3:
        return np.asarray(v, dtype=np.float64)
    w = np.hanning(n + 2)[1:-1]
    num = np.convolve(v, w, mode="same")
    den = np.convolve(np.ones(len(v)), w, mode="same")
    return num / den


# ------------------------------------------------------------------------------------------ filters
def highpass_zero(x: np.ndarray, fc: float, order: int = 3) -> np.ndarray:
    """Zero-phase Butterworth high-pass (forward-backward: 2 x order in magnitude)."""
    if len(x) < 64 or fc <= 0:
        return x
    sos = signal.butter(order, fc, "high", fs=SR, output="sos")
    return signal.sosfiltfilt(sos, x, padtype="constant")


def tilt(x: np.ndarray, gain_db, fc: float) -> np.ndarray:
    """Brightness shelf: low = one-pole low-pass at fc, high = x - low (they sum to x exactly), the high part
    scaled by gain_db (scalar or one value per sample). 0 dB = untouched."""
    g = np.asarray(gain_db, dtype=np.float64)
    if np.max(np.abs(g)) < 0.02:
        return x
    a = np.exp(-2 * np.pi * fc / SR)
    lp = signal.lfilter([1 - a], [1, -a], x)
    return lp + (x - lp) * 10 ** (g / 20)


def eq_kernel(f_pts: np.ndarray, db_pts: np.ndarray, n: int = 2047) -> np.ndarray:
    """Zero-phase FIR (odd length, centred) whose gain in dB is the line through (f_pts, db_pts), held flat
    outside them. Used for the colour morph between dynamic layers and for the formant corrections."""
    nf = 16384
    fq = np.fft.rfftfreq(nf, 1 / SR)
    db = np.interp(fq, f_pts, db_pts)
    h = np.roll(np.fft.irfft(10 ** (db / 20), nf), n // 2)[:n] * np.hanning(n)
    return h


def apply_kernel(x: np.ndarray, h: np.ndarray) -> np.ndarray:
    return signal.fftconvolve(x, h, mode="same")


# ------------------------------------------------------------------------------------------ pitch tracking
def yin_track(m: np.ndarray, expected_hz: float, t0: float, t1: float, search_cents: float = 150.0,
              hop: float = 0.005, sr: int = SR) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """YIN (as core.analysis.pitch_track_yin) for frames starting in [t0, t1]: (frame centre times s,
    frequency Hz, aperiodicity 0..1, frame energy). No frame is dropped."""
    m = np.asarray(m, dtype=np.float64)
    tau_lo = int(np.floor(sr / (expected_hz * 2 ** (search_cents / 1200))))
    tau_hi = int(np.ceil(sr / (expected_hz * 2 ** (-search_cents / 1200)))) + 1
    W = max(2 * tau_hi, int(0.025 * sr))
    starts = np.arange(int(t0 * sr), max(int(t0 * sr) + 1, int(t1 * sr) - W - tau_hi), int(hop * sr))
    n = 1 << int(np.ceil(np.log2(W + tau_hi + 1 + W)))
    taus = np.arange(tau_hi + 1)
    ts, fs, ap, en = [], [], [], []
    for s0 in starts:
        fr = m[s0: s0 + W + tau_hi + 1]
        if len(fr) < W + tau_hi + 1:
            break
        a = fr[:W]
        corr = np.fft.irfft(np.fft.rfft(fr, n) * np.conj(np.fft.rfft(a, n)), n)[: tau_hi + 1]
        e = np.concatenate([[0.0], np.cumsum(fr ** 2)])
        d = (e[W] - e[0]) + (e[taus + W] - e[taus]) - 2 * corr
        d[0] = 0.0
        cm = d[1:] * np.arange(1, tau_hi + 1) / np.maximum(np.cumsum(d[1:]), 1e-20)
        cmnd = np.concatenate([[1.0], cm])
        lo = max(2, tau_lo)
        i = lo + int(np.argmin(cmnd[lo:tau_hi]))
        if 1 <= i < tau_hi:
            y0, y1, y2 = cmnd[i - 1], cmnd[i], cmnd[i + 1]
            den = y0 - 2 * y1 + y2
            p = 0.5 * (y0 - y2) / den if den != 0 else 0.0
        else:
            p = 0.0
        ts.append((s0 + (W + i) / 2) / sr)
        fs.append(sr / (i + p))
        ap.append(float(cmnd[i]))
        en.append(float(np.mean(a ** 2)))
    return np.array(ts), np.array(fs), np.array(ap), np.array(en)


def gated_cents(x: np.ndarray, expected_hz: float, t0: float, t1: float, gate_db: float = 30.0) -> float:
    """Mean pitch (cents against expected_hz) over the periodic frames within gate_db of the loudest: for
    one-shots, whose window ends in a decay or in silence (energy-weighted mean in log frequency)."""
    ts, fs, ap, en = yin_track(x, expected_hz, t0, t1, 150.0)
    if len(fs) == 0:
        return float("nan")
    ok = (en > en.max() * 10 ** (-gate_db / 10)) & (ap < 0.35)
    if ok.sum() < 3:
        ok = en > en.max() * 10 ** (-gate_db / 10)
    c = 1200 * np.log2(fs[ok] / expected_hz)
    w = np.sqrt(en[ok])
    return float((c * w).sum() / w.sum())


def pitch_curve(x: np.ndarray, key_hz: float, t0: float, t1: float, smooth_hz: float = 14.0,
                hop: float = 0.005) -> tuple[np.ndarray, np.ndarray, float]:
    """The pitch of a sustained take over time, cents against key_hz: (times, cents, share of good frames).
    Unreliable frames (aperiodic, 40 dB under the loudest, or more than 70 cents from the take's median) take
    the nearest reliable value; the curve is median-filtered (5 frames) and low-passed (zero phase) at smooth_hz,
    which keeps a vibrato and the slower drift and drops the frame-to-frame scatter of the tracker."""
    ts, fs, ap, en = yin_track(x, key_hz, t0, t1, 150.0, hop)
    ok = np.isfinite(fs) & (fs > 0)
    c = 1200 * np.log2(np.where(ok, fs, key_hz) / key_hz)
    good = ok & (ap < 0.3) & (en > en.max() * 1e-4)
    if good.sum() >= 8:
        med = float(np.median(c[good]))
        good &= np.abs(c - med) < 70.0
    if good.sum() < 8:
        return ts, np.zeros_like(c), float(good.mean()) if len(good) else 0.0
    idx = np.arange(len(c))
    c = np.interp(idx, idx[good], c[good])
    c = signal.medfilt(c, 5)
    if len(c) > 30:
        sos = signal.butter(2, smooth_hz, "low", fs=1.0 / hop, output="sos")
        c = signal.sosfiltfilt(sos, c)
    return ts, c, float(good.mean())


def devibrato(x: np.ndarray, ts: np.ndarray, cents: np.ndarray, keep: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    """The take with its measured pitch movement removed: read along the inverse of its pitch curve (cents
    against the pitch the take is to have), so vibrato, drift and mistuning become a steady tone at that pitch.
    Variable-rate resampling only: the time axis moves by the integral of the deviation (under 1.5 %).
    Returns (audio, map): map[i] = output sample at which input sample i * 48 is read (to move time marks)."""
    n = len(x)
    blk = 48                                           # the read rate is set per millisecond
    nb = n // blk + 2
    tb = np.arange(nb) * blk / SR
    dev = np.interp(tb, ts, cents, left=cents[0], right=cents[-1])
    rate = 2.0 ** (-(1.0 - keep) * dev / 1200.0)       # input samples per output sample at file time tb
    # output time of each input block start: integral of 1 / rate
    out_at = np.concatenate([[0.0], np.cumsum(blk / rate[:-1])])
    n_out = int(np.floor(out_at[min(len(out_at) - 1, (n - 1) // blk)]))
    pos = np.interp(np.arange(n_out, dtype=np.float64), out_at, np.arange(nb, dtype=np.float64) * blk)
    pos = pos[pos <= n - 1]
    return vresample(x, pos), out_at


def harmonic_flatten(x: np.ndarray, f0: float, t_a: float, t_b: float, strength: float = 0.9,
                     max_db: float = 8.0, fmax: float = 9000.0, fast_hz: float = 40.0,
                     slow_s: float = 0.4) -> np.ndarray:
    """Removes the level movement of each harmonic at vibrato rates from a pitch-steady take (after devibrato).

    A recorded vibrato moves every harmonic across the body's resonances, so each one's level swings by 1-3 dB
    at the vibrato rate even when the pitch movement has been taken out. Here the take is split into bands
    around the harmonics (cos^2 windows that sum to one), each band's amplitude envelope is followed up to
    fast_hz and divided by its own slow_s average (share `strength`, at most +-max_db), between t_a and t_b
    (faded in over 0.15 s, out over 0.1 s): the attack and the release keep their shape, slower changes too."""
    n = len(x)
    N = sfft.next_fast_len(n + SR // 4, real=True)
    X = sfft.rfft(x, N)
    df = SR / N
    Y = X.copy()
    K = int(min(fmax, SR / 2 - 2 * f0) / f0)
    for k in range(1, K + 1):
        i0 = int(np.ceil((k - 1) * f0 / df))
        i1 = int(np.floor((k + 1) * f0 / df)) + 1
        M = i1 - i0
        if M < 16:
            continue
        fb = (i0 + np.arange(M)) * df
        w = np.cos(0.5 * np.pi * np.clip(np.abs(fb - k * f0) / f0, 0.0, 1.0)) ** 2
        band = X[i0:i1] * w
        a = sfft.ifft(band)                                   # baseband analytic signal, M samples over N / SR s
        fs_b = M * df
        tt = np.arange(M) / fs_b
        p = np.abs(a) ** 2
        fast = hann_smooth(p, int(round(2 * fs_b / fast_hz)))
        slow = hann_smooth(fast, int(round(2 * slow_s * fs_b)))
        g_db = strength * 10 * np.log10((slow + 1e-30) / (fast + 1e-30))
        g_db = np.clip(g_db, -max_db, max_db)
        g_db *= smoothstep((tt - t_a) / 0.15) * (1.0 - smoothstep((tt - t_b) / 0.1))
        Y[i0:i1] += sfft.fft(a * 10 ** (g_db / 20)) - band
    return sfft.irfft(Y, N)[:n]


def harmonic_comb(x: np.ndarray, f0: float, cut_db: float, upto: float = 16.0) -> np.ndarray:
    """A pitch-steady take with what lies BETWEEN its harmonics turned down by cut_db, up to harmonic `upto`
    (faded out over the next four): full level within 0.1 f0 of a harmonic, cos^2 flanks 0.1 f0 wide. For a take
    with a wolf note: the growl is a set of partials and sidebands beside the harmonics."""
    n = len(x)
    N = sfft.next_fast_len(n + SR // 4, real=True)
    X = sfft.rfft(x, N)
    fq = np.arange(len(X)) * SR / N
    dist = np.abs(fq / f0 - np.round(fq / f0))                      # distance to the nearest harmonic, in f0
    keep = np.cos(0.5 * np.pi * np.clip((dist - 0.1) / 0.1, 0.0, 1.0)) ** 2
    depth = cut_db * (1.0 - smoothstep((fq / f0 - upto) / 4.0)) * smoothstep((fq / f0 - 0.3) / 0.2)
    return sfft.irfft(X * 10 ** (-(1.0 - keep) * depth / 20), N)[:n]


def level_flatten(x: np.ndarray, t_a: float, t_b: float, share: float = 0.8, max_db: float = 6.0,
                  win: float = 0.3) -> np.ndarray:
    """The take with its slow level drift mostly removed between t_a and t_b (the player's swell or sag over
    seconds): K-weighted `win` s envelope against its median there, `share` of the difference, at most
    +-max_db, faded in over 0.2 s after t_a and held after t_b. Dynamics belong to velocity and expr."""
    tc, e = env_db(x, win, 0.05, kw=True)
    sel = (tc >= t_a) & (tc <= t_b)
    if sel.sum() < 4:
        return x
    ref = float(np.median(e[sel]))
    g = np.clip((ref - e) * share, -max_db, max_db)
    g = np.where(tc > t_b, g[sel][-1], g) * smoothstep((tc - t_a) / 0.2)
    return x * 10 ** (np.interp(np.arange(len(x)) / SR, tc, g) / 20)


def harmonic_levels(x: np.ndarray, f0: float, k: int = 32) -> np.ndarray:
    """Level (dB) of harmonics 1..k of a steady segment (Hann, the peak within +-2.5 % of k f0); -140 above
    0.45 x the sample rate."""
    n = sfft.next_fast_len(len(x), real=True)
    S = np.abs(sfft.rfft(x * np.hanning(len(x)), n)) / (len(x) / 4)
    fq = np.fft.rfftfreq(n, 1 / SR)
    out = np.full(k, -140.0)
    for j in range(1, k + 1):
        if j * f0 * 1.03 > 0.45 * SR:
            break
        a, b = np.searchsorted(fq, [j * f0 * 0.975, j * f0 * 1.025])
        if b > a:
            out[j - 1] = 20 * np.log10(S[a:b].max() + 1e-9)
    return out


# ------------------------------------------------------------------------------------------ joining
def best_shift(ref: np.ndarray, x: np.ndarray, at: int, period: float) -> int:
    """Shift s (samples, within half a period either way) for which x[at + s : at + s + len(ref)] correlates
    best with ref: where a steady tone can be joined to another one of the same pitch without a notch."""
    L = len(ref)
    half = int(np.ceil(period / 2))
    rn = np.linalg.norm(ref) + 1e-12
    best, bs = -2.0, 0
    for s in range(-half, half + 1):
        a = at + s
        if a < 0 or a + L > len(x):
            continue
        seg = x[a: a + L]
        c = float(np.dot(seg, ref) / (np.linalg.norm(seg) * rn + 1e-12))
        if c > best:
            best, bs = c, s
    return bs


def extend_coherent(x: np.ndarray, need: int, lo: int, hi: int, period: float, rng: np.random.Generator,
                    xfade: float = 0.14, seg_min: float = 1.1, seg_max: float = 2.4) -> np.ndarray:
    """At least `need` samples of a pitch-steady, level-flattened take: x up to `hi`, then slices of its steady
    part [lo, hi) from seeded random places, each joined in phase (best_shift) with a linear crossfade. The
    slices differ in length and place, so no loop period repeats; a slice never starts within 0.3 s of the
    material it is joined to."""
    out = [np.asarray(x[:hi], dtype=np.float64)]
    total = hi
    if total >= need:
        return out[0]
    span = hi - lo
    xf = int(min(xfade * SR, span / 4))
    L = int(max(3 * period, 0.02 * SR))
    if span < 4 * xf + L or xf < 64:                       # too short to slice: hold the last period
        reps = int(np.ceil((need - total) / max(1.0, period))) + 1
        per = int(round(period))
        return np.concatenate([out[0]] + [out[0][-per:]] * reps)
    fin = (np.arange(xf) + 0.5) / xf
    cur_end = hi
    while total < need:
        seg_len = int(np.clip(rng.uniform(seg_min, seg_max) * SR, 2 * xf + L, span - int(period) - 2))
        for _ in range(12):
            s = int(rng.integers(lo + int(period), max(lo + int(period) + 1, hi - seg_len - int(period))))
            if abs(s - (cur_end - xf)) > int(0.3 * SR):
                break
        ref = out[-1][-xf: -xf + L]
        s += best_shift(ref, x, s, period)
        s = int(np.clip(s, 0, len(x) - seg_len))
        seg = np.asarray(x[s: s + seg_len], dtype=np.float64)
        out[-1] = np.concatenate([out[-1][:-xf], out[-1][-xf:] * (1 - fin) + seg[:xf] * fin])
        out.append(seg[xf:])
        total += seg_len - xf
        cur_end = s + seg_len
    return np.concatenate(out)
