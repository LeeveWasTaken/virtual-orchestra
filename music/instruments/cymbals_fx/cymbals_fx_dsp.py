"""DSP helpers for the cymbals_fx folder (our own code).

  load_tuned(lib, rel, shift)   library sample at 48 kHz, pitch-shifted by `shift` semitones (disk-cached, mmap)
  prepared(lib, rel, shift, hp) load_tuned + optional high-pass (memory-cached)
  rms_env(m, win, hop)          sliding RMS envelope (window centres, linear RMS)
  peak_time_50ms(x)             centre time of the loudest 50 ms RMS window (the swell-timing measure)
  shelf_sos(cut_db)             the velocity "darkening" high shelf
  kweight_loss_db(bands, sos)   loudness change of a zone when the shelf is applied (from its K-weighted spectrum)
  swell_shape(y, d_n, ...)      crescendo shaping that pins the 50 ms RMS peak to sample d_n
  svf(x, fc, q, mode)           time-varying TPT state-variable filter (numba)
  limit(x, ceiling)             look-ahead peak limiter that guarantees |y| <= ceiling
  tail_fit(y, n_avail)          fade a voice so it ends inside the space the render buffer gives it
"""
from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path

import numpy as np
from numba import njit
from scipy import signal
from scipy.ndimage import minimum_filter1d, uniform_filter1d

from core import SR
from core.dsp import biquad, raised_cosine, to_mono
from core.paths import cache_dir, library
from core.resample import resample
from core.samples import load_sample

SHELF_HZ = 2500.0
BAND_EDGES = np.geomspace(30.0, 20000.0, 25)          # 24 log bands for the K-weighted spectrum
BAND_CENTRES = np.sqrt(BAND_EDGES[:-1] * BAND_EDGES[1:])


# ------------------------------------------------------------------------------------------ samples
def lib_path(lib: str, rel: str) -> Path:
    return library(lib) / rel


_MEM: dict = {}
DROPOUTS: dict = {}            # (lib, rel) -> list of repaired gaps (s, ms), filled by load_tuned


def find_dropouts(m: np.ndarray, depth_db: float = 20.0, max_ms: int = 30, min_ms: int = 5) -> list[tuple[int, int]]:
    """Recorder dropouts: runs of 1 ms frames whose energy sits > depth_db under BOTH sides (median of the
    frames 15..40 ms away) while the surroundings are audible. Natural decays never come back up, so they
    are not flagged; runs shorter than min_ms are waveform zero crossings of low partials, not dropouts.
    Returns [(start, end) samples]."""
    w = SR // 1000
    nf = len(m) // w
    if nf < 100:
        return []
    e = 10 * np.log10((np.asarray(m[: nf * w], dtype=np.float64).reshape(nf, w) ** 2).mean(axis=1) + 1e-20)
    pad = np.concatenate([np.full(40, -200.0), e, np.full(40, -200.0)])
    idx = np.arange(nf)[:, None]
    lw = np.clip(idx + np.arange(-40, -15)[None, :] + 40, 0, len(pad) - 1)
    rw = np.clip(idx + np.arange(16, 41)[None, :] + 40, 0, len(pad) - 1)
    lmed = np.median(pad[lw], axis=1)
    rmed = np.median(pad[rw], axis=1)
    ref = np.minimum(lmed, rmed)
    bad = (e < ref - depth_db) & (ref > -85.0)
    out = []
    i = 0
    while i < nf:
        if bad[i]:
            j = i
            while j + 1 < nf and bad[j + 1]:
                j += 1
            if min_ms <= j - i + 1 <= max_ms:
                out.append((max(0, (i - 1) * w), min(len(m), (j + 2) * w)))
            i = j + 1
        else:
            i += 1
    return out


def repair_dropouts(x: np.ndarray) -> tuple[np.ndarray, list[tuple[int, int]]]:
    """Conceal recorder dropouts (WSOLA-style): fill each gap with the stretch of signal just before it whose
    waveform best matches the gap's left edge (lag search 2..30 ms beyond the gap length), with a 1 ms
    crossfade in and a 3 ms crossfade into the resumed recording."""
    gaps = find_dropouts(to_mono(np.asarray(x, dtype=np.float64)))
    if not gaps:
        return x, []
    y = np.array(x, dtype=np.float64)
    m = to_mono(y)
    M = int(0.003 * SR)
    xi, xo = int(0.001 * SR), int(0.003 * SR)
    for a, b in gaps:
        L = b - a
        if a - L - int(0.03 * SR) - M < 0 or b + xo >= len(y):
            continue
        tpl = m[a - M: a]
        best, bt = -2.0, L + int(0.002 * SR)
        for T in range(L + int(0.002 * SR), L + int(0.03 * SR)):
            c = m[a - T - M: a - T]
            r = float(np.dot(tpl, c) / (np.linalg.norm(tpl) * np.linalg.norm(c) + 1e-12))
            if r > best:
                best, bt = r, T
        src = y[a - bt: a - bt + L + xo].copy()
        fill = src[:L]
        win = raised_cosine(xi, True)[:, None]
        fill[:xi] = y[a: a + xi] * (1 - win) + fill[:xi] * win
        y[a: b] = fill
        wo = raised_cosine(xo, True)[:, None]
        y[b: b + xo] = src[L: L + xo] * (1 - wo) + y[b: b + xo] * wo
    return y.astype(np.float32), gaps


_CODE_FP = hashlib.sha1(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:12]


def load_tuned(lib: str, rel: str, shift: float = 0.0) -> np.ndarray:
    """(n, 2) float32 at SR, recorder dropouts repaired, pitch-shifted by `shift` semitones (resampling:
    pitch and length change together, like a real smaller/larger instrument). Shifted versions are cached on
    disk (music/.cache/cymbals_fx) and memory-mapped."""
    key = (lib, rel, round(float(shift), 4))
    if key in _MEM:
        return _MEM[key]
    p = lib_path(lib, rel)
    if abs(shift) < 1e-4:
        x, gaps = repair_dropouts(load_sample(p))
        DROPOUTS[(lib, rel)] = [(round(a / SR, 3), round((b - a) / SR * 1000, 1)) for a, b in gaps]
    else:
        st = p.stat()
        # the key carries a fingerprint of THIS file's code, so a change to the repair or resampling invalidates
        # the cache by itself (a hand-written version tag once went stale and a clean machine rendered differently)
        h = hashlib.sha1(f"{p.resolve()}|{st.st_size}|{int(st.st_mtime)}|{shift:.4f}|{SR}|{_CODE_FP}".encode()).hexdigest()[:20]
        cp = cache_dir("cymbals_fx") / f"{h}.npy"
        if not cp.exists():
            src, gaps = repair_dropouts(load_sample(p))
            DROPOUTS[(lib, rel)] = [(round(a / SR, 3), round((b - a) / SR * 1000, 1)) for a, b in gaps]
            y = resample(np.ascontiguousarray(src, dtype=np.float32), 2.0 ** (shift / 12.0))
            tmp = cp.with_suffix(".tmp.npy")
            np.save(tmp, np.ascontiguousarray(y, dtype=np.float32))
            tmp.replace(cp)
        x = np.load(cp, mmap_mode="r")
    _MEM[key] = x
    return x


_PREP: dict = {}


def prepared(lib: str, rel: str, shift: float = 0.0, hp=None) -> np.ndarray:
    """load_tuned + an optional high-pass (hp = (Hz, order)): removes the room rumble under some cymbal
    recordings (VCSL Clash Cymbals 1 has a constant floor below 150 Hz that hides the ring)."""
    key = (lib, rel, round(float(shift), 4), tuple(hp) if hp else None)
    if key in _PREP:
        return _PREP[key]
    x = load_tuned(lib, rel, shift)
    if hp:
        from core.dsp import butter
        x = np.ascontiguousarray(butter(np.asarray(x, dtype=np.float64), "high", float(hp[0]), int(hp[1])), dtype=np.float32)
    _PREP[key] = x
    return x


# ------------------------------------------------------------------------------------------ envelopes
def rms_env(m: np.ndarray, win: float, hop: float = 0.001) -> tuple[np.ndarray, np.ndarray]:
    """Sliding RMS of a mono signal: (centre times s, rms linear)."""
    m = np.asarray(m, dtype=np.float64)
    w = max(1, int(round(win * SR)))
    h = max(1, int(round(hop * SR)))
    if len(m) < w:
        m = np.concatenate([m, np.zeros(w - len(m))])
    c = np.concatenate([[0.0], np.cumsum(m * m)])
    st = np.arange(0, len(m) - w + 1, h)
    e = (c[st + w] - c[st]) / w
    return (st + w / 2.0) / SR, np.sqrt(np.maximum(e, 0.0))


def peak_time_50ms(x: np.ndarray, t_from: float = 0.0, t_to: float | None = None) -> float:
    """Centre time (s) of the loudest 50 ms RMS window (1 ms hop) of x (mono or stereo, channels summed
    in power). This is the measure used for the swell timing (CONTRACT: `swell` peaks at the event END)."""
    x = np.asarray(x, dtype=np.float64)
    p = (x ** 2).sum(axis=1) if x.ndim == 2 else x ** 2
    t, e = rms_env(np.sqrt(p), 0.05, 0.001)
    k = (t >= t_from) & (t <= (t_to if t_to is not None else t[-1]))
    return float(t[k][np.argmax(e[k])])


def smooth_env(m: np.ndarray, win: float) -> np.ndarray:
    """Centred moving RMS of length win, same length as m (linear)."""
    w = max(1, int(win * SR))
    return np.sqrt(np.maximum(uniform_filter1d(np.asarray(m, dtype=np.float64) ** 2, w, mode="nearest"), 0.0))


# ------------------------------------------------------------------------------------------ brightness
@lru_cache(maxsize=1024)
def shelf_sos(cut_db: float, hz: float = SHELF_HZ) -> np.ndarray:
    """High shelf at `hz` cutting `cut_db` (>= 0) dB: the velocity darkening of a struck metal."""
    return biquad("highshelf", float(hz), 0.6, -float(cut_db))


def apply_shelf(y: np.ndarray, cut_db: float, hz: float = SHELF_HZ) -> np.ndarray:
    if cut_db < 0.05:
        return y
    return signal.sosfilt(shelf_sos(round(float(cut_db), 2), float(hz)), y, axis=0)


@lru_cache(maxsize=1)
def _kweight_band_gain() -> np.ndarray:
    sos = np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0), biquad("highpass", 38.0, 0.5, 0.0)])
    _, h = signal.sosfreqz(sos, worN=BAND_CENTRES, fs=SR)
    return np.abs(h) ** 2


def band_powers(m: np.ndarray) -> list[float]:
    """K-weighted power share of a mono signal in the 24 log bands (sums to 1)."""
    f, p = signal.welch(np.asarray(m, dtype=np.float64), SR, nperseg=4096)
    out = np.array([p[(f >= a) & (f < b)].sum() for a, b in zip(BAND_EDGES[:-1], BAND_EDGES[1:])])
    out = out * _kweight_band_gain()
    return (out / max(out.sum(), 1e-30)).tolist()


@lru_cache(maxsize=8192)
def _shelf_band_gain(cut_db: float, hz: float) -> np.ndarray:
    _, h = signal.sosfreqz(shelf_sos(cut_db, hz), worN=BAND_CENTRES, fs=SR)
    return np.abs(h) ** 2


def kweight_loss_db(bands, cut_db: float, hz: float = SHELF_HZ) -> float:
    """How many dB of (K-weighted) loudness the shelf removes from a sound with this band spectrum."""
    if cut_db < 0.05:
        return 0.0
    b = np.asarray(bands)
    return float(-10 * np.log10(max((b * _shelf_band_gain(round(float(cut_db), 2), float(hz))).sum(), 1e-12)))


def kweighted_power(y: np.ndarray) -> float:
    from core.analysis import _kweight
    return float(np.mean(_kweight(np.asarray(y, dtype=np.float64)) ** 2))


def centroid_hz(m: np.ndarray) -> float:
    f, p = signal.welch(np.asarray(m, dtype=np.float64), SR, nperseg=4096)
    return float((f * p).sum() / max(p.sum(), 1e-30))


CUT_STEPS = tuple(range(0, 26, 2))


def centroid_table(m: np.ndarray, hz: float) -> list[float]:
    """Spectral centroid of m after the shelf at `hz` for each cut in CUT_STEPS (dB)."""
    return [round(centroid_hz(apply_shelf(m, c, hz)), 1) for c in CUT_STEPS]


def hf_share_db(m: np.ndarray, hz: float = 3000.0) -> float:
    f, p = signal.welch(np.asarray(m, dtype=np.float64), SR, nperseg=4096)
    return float(10 * np.log10(p[f >= hz].sum() / max(p.sum(), 1e-30) + 1e-12))


# ------------------------------------------------------------------------------------------ swells
def swell_curve_db(x: np.ndarray, range_db: float = 42.0, gamma: float = 1.7) -> np.ndarray:
    """Target crescendo in dB below the peak for x = t/D in 0..1: slow start, accelerating into the end."""
    x = np.clip(x, 0.0, 1.0)
    return -range_db * (1.0 - x ** gamma)


def swell_shape(y: np.ndarray, d_n: int, range_db: float = 42.0, gamma: float = 1.7, post_db: float = 1.5,
                fade_in: float = 0.04) -> np.ndarray:
    """Shape y (stereo) so its crescendo never exceeds the target curve before sample d_n (the event end)
    and the ring-out after d_n settles `post_db` lower: the 50 ms RMS peak is pinned to d_n. Only reduces
    level (g <= 1): the sample's own micro-structure (strokes, shimmer) is kept."""
    n = len(y)
    m = np.sqrt((np.asarray(y, dtype=np.float64) ** 2).sum(axis=1))
    es = smooth_env(m, 0.12) + 1e-9
    ref = es[min(max(d_n, 0), n - 1)]
    g = np.ones(n)
    k = min(d_n, n)
    if k > 0:
        x = np.arange(k) / max(d_n, 1)
        tgt = ref * 10 ** (swell_curve_db(x, range_db, gamma) / 20.0)
        g[:k] = np.minimum(1.0, tgt / es[:k])
    if d_n < n:
        tt = np.arange(n - d_n) / SR
        g[d_n:] = 10 ** (-post_db * (1 - np.exp(-tt / 0.06)) / 20.0)
    g = uniform_filter1d(g, int(0.01 * SR), mode="nearest")
    a = min(n, max(1, int(fade_in * SR)))
    g[:a] *= raised_cosine(a, True)
    return y * g[:, None]


def place_peak(arr: np.ndarray, p_n: int, d_n: int, n_out: int) -> np.ndarray:
    """Buffer of n_out samples where sample index p_n of arr lands on output index d_n."""
    out = np.zeros((n_out, 2), dtype=np.float64)
    off = p_n - d_n                       # where reading starts in arr
    if off >= 0:
        seg = arr[off: off + n_out]
        out[: len(seg)] = seg
    else:
        seg = arr[: n_out + off]
        out[-off: -off + len(seg)] = seg
    return out


def prepend_loop(arr: np.ndarray, extra: int, seg_start: int, seg_len: int, xf: int) -> tuple[np.ndarray, int]:
    """Extend arr at the front by `extra` samples by crossfade-looping arr[seg_start: seg_start+seg_len]
    (a quiet early part of a roll). Returns (new array, added samples)."""
    seg = np.asarray(arr[seg_start: seg_start + seg_len], dtype=np.float64)
    if extra <= 0 or len(seg) < 3 * xf:
        return np.asarray(arr, dtype=np.float64), 0
    fin = np.sqrt(raised_cosine(xf, True))[:, None]
    fout = np.sqrt(raised_cosine(xf, False))[:, None]
    body = np.asarray(arr[seg_start:], dtype=np.float64)
    pre = seg.copy()
    while len(pre) < extra + xf:
        j = pre[-xf:] * fout + seg[:xf] * fin
        pre = np.concatenate([pre[:-xf], j, seg[xf:]])
    # pre ends with the loop segment; crossfade its end into the body start
    pre = pre[-(extra + xf):]
    joint = pre[-xf:] * fout + body[:xf] * fin
    out = np.concatenate([pre[:-xf], joint, body[xf:]])
    return out, extra - seg_start


# ------------------------------------------------------------------------------------------ filters
@njit(cache=True, fastmath=True)
def _svf(x, fc, q, mode, sr):
    n = x.shape[0]
    y = np.zeros(n)
    ic1 = 0.0
    ic2 = 0.0
    for i in range(n):
        f = fc[i]
        if f > 0.45 * sr:
            f = 0.45 * sr
        g = np.tan(np.pi * f / sr)
        k = 1.0 / q[i]
        a1 = 1.0 / (1.0 + g * (g + k))
        a2 = g * a1
        a3 = g * a2
        v3 = x[i] - ic2
        v1 = a1 * ic1 + a2 * v3
        v2 = ic2 + a2 * ic1 + a3 * v3
        ic1 = 2.0 * v1 - ic1
        ic2 = 2.0 * v2 - ic2
        if mode == 0:
            y[i] = v2
        elif mode == 1:
            y[i] = v1 * k          # unity-peak band-pass
        else:
            y[i] = x[i] - k * v1 - v2
    return y


def svf(x: np.ndarray, fc: np.ndarray, q, mode: str = "low") -> np.ndarray:
    """Time-varying TPT state-variable filter (Zavalishin). x mono; fc and q per sample (or scalars)."""
    x = np.ascontiguousarray(x, dtype=np.float64)
    fc = np.ascontiguousarray(np.broadcast_to(np.asarray(fc, dtype=np.float64), x.shape))
    q = np.ascontiguousarray(np.broadcast_to(np.asarray(q, dtype=np.float64), x.shape))
    return _svf(x, fc, q, {"low": 0, "band": 1, "high": 2}[mode], float(SR))


@njit(cache=True)
def _release(g, coef):
    out = np.empty_like(g)
    s = 1.0
    for i in range(g.shape[0]):
        v = g[i]
        if v < s:
            s = v
        else:
            s = s + (v - s) * coef
        out[i] = s
    return out


def limit(x: np.ndarray, ceiling_db: float, lookahead: float = 0.0015, release: float = 0.08) -> np.ndarray:
    """Peak limiter that guarantees max|y| <= ceiling (look-ahead min filter + centred average for a smooth
    attack, one-pole release). Does nothing when the input stays under the ceiling."""
    c = 10 ** (ceiling_db / 20.0)
    a = np.abs(x).max(axis=1) if x.ndim == 2 else np.abs(x)
    if a.max() <= c:
        return x
    req = np.minimum(1.0, c / np.maximum(a, 1e-12))
    L = max(2, int(lookahead * SR))
    g = minimum_filter1d(req, 2 * L + 1, mode="nearest")
    g = uniform_filter1d(g, L | 1, mode="nearest")
    g = _release(np.minimum(g, req), 1.0 - np.exp(-1.0 / (release * SR)))
    g = np.minimum(g, req)
    return x * (g[:, None] if x.ndim == 2 else g)


# ------------------------------------------------------------------------------------------ tails
def gate_tail(y: np.ndarray, floor_db: float = -110.0) -> np.ndarray:
    """Digital silence after the last 10 ms block that is above floor_db (far below 24-bit resolution's
    audible range): the end of a long fade is exact zeros, not -150 dBFS numerical dust."""
    w = int(0.01 * SR)
    nb = len(y) // w
    if nb == 0:
        return y
    a = np.abs(y[: nb * w]).reshape(nb, w, -1).max(axis=(1, 2))
    above = np.nonzero(a > 10 ** (floor_db / 20.0))[0]
    last = (above[-1] + 1) * w if len(above) else 0
    y[last:] = 0.0
    return y



def tail_fit(y: np.ndarray, n_avail: int, fade_frac: float = 0.4, max_fade: float = 6.0) -> np.ndarray:
    """Cut a voice to n_avail samples. If it would still sound there, fade it out over the last part of the
    space (raised cosine over up to max_fade s, beginning no earlier than (1-fade_frac) of the space), so the
    render buffer ends in silence without a truncated ring."""
    n = len(y)
    if n <= n_avail:
        return y
    y = np.array(y[:n_avail], dtype=np.float64)
    f = int(min(max_fade * SR, fade_frac * n_avail))
    f = max(f, min(n_avail, int(0.05 * SR)))
    r = raised_cosine(f, False) ** 2
    y[n_avail - f:] *= r[:, None]
    return y


def end_fade(y: np.ndarray, n_fade: int) -> np.ndarray:
    n_fade = min(len(y), max(1, n_fade))
    y = np.array(y, dtype=np.float64)
    y[-n_fade:] *= (raised_cosine(n_fade, False) ** 2)[:, None]
    return y


def level_db(v: float) -> float:
    """Velocity -> level in dB relative to velocity 96 (the -20 LUFS reference). 40*log10(v/96):
    v30 -20 dB, v64 -7 dB, v120 +3.9 dB, v127 +4.9 dB."""
    return 40.0 * np.log10(max(float(v), 1.0) / 96.0)


def mono(x):
    return to_mono(np.asarray(x, dtype=np.float64))
