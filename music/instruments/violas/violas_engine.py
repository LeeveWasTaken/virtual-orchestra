"""DSP helpers of the viola section that the shared core does not provide.

read_at(x, pos)          windowed-sinc read of x at arbitrary (per-output-sample) positions. A copy of the kernel in
                         core/resample.py (same Kaiser table, 32 zero crossings) generalised from a constant step to
                         a position track, so a legato note can glide (portamento) into its pitch. Band-limited with
                         the cutoff of the fastest step on the track (no aliasing while gliding up).
sustain_source(...)      a sustain/tremolo recording made as long as a note needs. Up to the measured end of the bow
                         it is the untouched recording. Beyond that it continues with randomly chosen 2.5-4.5 s
                         segments of the steady region, each level-flattened (slow envelope divided out, +-4 dB max)
                         and joined with 0.6 s equal-power crossfades. Segment starts and lengths are random
                         (deterministic per note), so there is no loop period to hear as a pulse, and the flattening
                         keeps every splice level-matched (the core Sampler.extend loops one fixed region with a
                         0.25 s crossfade: a 4-6 s periodic seam whenever the region has a swell).
"""
from __future__ import annotations

import numpy as np
from numba import njit

from core import SR
from core.resample import _RES, _TABLE, _ZC


@njit(cache=True, fastmath=True)
def _read_core(x, pos, table, zc, res, cutoff):
    n, ch = x.shape
    m = pos.shape[0]
    out = np.zeros((m, ch), dtype=np.float32)
    half = zc / cutoff
    for i in range(m):
        p = pos[i]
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
            if ch > 1:
                acc1 += w * x[j, 1]
        out[i, 0] = acc0 * cutoff
        if ch > 1:
            out[i, 1] = acc1 * cutoff
    return out


def read_at(x: np.ndarray, pos: np.ndarray, max_step: float) -> np.ndarray:
    """x (n, 2) float32 read at fractional positions `pos` (input samples). max_step = largest step on the track."""
    xx = np.ascontiguousarray(x, dtype=np.float32)
    cutoff = min(1.0, 1.0 / max(max_step, 1e-6))
    return _read_core(xx, np.ascontiguousarray(pos, dtype=np.float64), _TABLE, _ZC, _RES, float(cutoff))


def position_track(n_out: int, start: float, step: float, glide_semis: float = 0.0, glide_time: float = 0.0) -> tuple[np.ndarray, float]:
    """Read positions for n_out output samples: constant `step`, optionally starting `glide_semis` away from the
    target pitch and arriving after `glide_time` s along a raised-cosine curve (no overshoot)."""
    if glide_semis == 0.0 or glide_time <= 0.0:
        return start + np.arange(n_out, dtype=np.float64) * step, step
    g = min(n_out, max(1, int(glide_time * SR)))
    off = np.zeros(n_out)
    t = (np.arange(g) + 0.5) / g
    off[:g] = glide_semis * (0.5 + 0.5 * np.cos(np.pi * t))
    steps = step * 2.0 ** (off / 12.0)
    pos = start + np.concatenate([[0.0], np.cumsum(steps[:-1])])
    return pos, float(steps.max())


def _flatten(seg: np.ndarray, smooth: float = 0.8, limit_db: float = 4.0) -> np.ndarray:
    """Divide out the slow loudness envelope of a steady segment (vibrato and bow noise stay)."""
    m = seg.astype(np.float64).mean(axis=1)
    hop = int(0.02 * SR)
    nf = max(1, len(m) // hop)
    p = (m[: nf * hop].reshape(nf, hop) ** 2).mean(axis=1)
    k = max(1, int(smooth / 0.02))
    pad = np.pad(p, (k, k), mode="reflect")
    ps = np.convolve(pad, np.ones(k) / k, mode="same")[k:-k]
    med = np.median(ps)
    gdb = np.clip(10 * np.log10(med / np.maximum(ps, 1e-20)), -limit_db, limit_db)
    tc = (np.arange(nf) + 0.5) * hop
    g = 10 ** (np.interp(np.arange(len(m)), tc, gdb) / 20.0)
    return (seg.astype(np.float64) * g[:, None]).astype(np.float32)


def _smooth_db(p: np.ndarray, k: int) -> np.ndarray:
    if k <= 1:
        return 10 * np.log10(p + 1e-20)
    pad = np.pad(p, (k, k), mode="edge")
    return 10 * np.log10(np.convolve(pad, np.ones(k) / k, mode="same")[k:-k] + 1e-20)


def level_source(x: np.ndarray, steady_t: float, sus_end: float, accent_max_db: float, lim_db: float = 3.0,
                 speak_t: float | None = None, attack_tau: float | None = None, max_lift_db: float = 8.0) -> np.ndarray:
    """Even out one sustained recording without touching its texture:
      head  (until steady_t + 0.3 s): the onset accent is clamped to at most `accent_max_db` above the steady
            level (never boosted: slow soft attacks stay slow);
      body  the slow loudness trend (1 s window) is pulled toward the steady level by at most +-lim_db, so a
            take that swells or sags by itself does not unbalance a chord (dynamics are the score's job: expr);
      end   the gain is frozen from the end of the bow on (the recorded fade is not undone).
      rise  (soft takes only, attack_tau given) from speak_t on, the slow swell-in of a soft take is lifted (at most
            max_lift_db) onto steady - 9 dB * exp(-(t - speak_t) / attack_tau): the take still starts softly but
            speaks within ~2 tau instead of 0.5-1.2 s, the same on every note.
    Gains are computed on a 10 ms grid and smoothed over 30 ms (no zipper, no click)."""
    m = x.astype(np.float64).mean(axis=1)
    hop = int(0.01 * SR)
    nf = len(m) // hop
    p = (m[: nf * hop].reshape(nf, hop) ** 2).mean(axis=1)
    t = (np.arange(nf) + 0.5) * 0.01
    e_fast = _smooth_db(p, 5)
    e_slow = _smooth_db(p, 100)
    body = (t > max(1.0, steady_t + 0.3)) & (t < sus_end - 1.0)
    steady = float(np.median(e_slow[body])) if body.sum() > 10 else float(np.median(e_slow))
    g_head = np.minimum(0.0, steady + accent_max_db - e_fast)
    if attack_tau and speak_t is not None:
        rise = t >= speak_t
        target = steady - 9.0 * np.exp(-np.maximum(t - speak_t, 0.0) / attack_tau)
        g_head = g_head + np.where(rise, np.clip(target - e_fast, 0.0, max_lift_db), 0.0)
    g_body = np.clip(steady - e_slow, -lim_db, lim_db)
    i_end = min(nf - 1, int((sus_end - 0.5) / 0.01))
    g_body[i_end:] = g_body[i_end]
    w = np.clip((t - (steady_t + 0.3)) / 0.5, 0.0, 1.0)
    g = (1 - w) * g_head + w * g_body
    g = np.convolve(np.pad(g, (3, 3), mode="edge"), np.ones(3) / 3, mode="same")[3:-3]
    gs = 10 ** (np.interp(np.arange(len(m)), t * SR, g) / 20.0)
    return (x.astype(np.float64) * gs[:, None]).astype(np.float32)


_FLAT_CACHE: dict = {}


def sustain_source(x: np.ndarray, key, loop_a: float, loop_b: float, need: int, rng_seed: int,
                   xfade: float = 0.6, seg_min: float = 2.5, seg_max: float = 4.5) -> np.ndarray:
    """Return x itself if `need` samples fit before loop_b (the bow end), else x[:loop_b] continued by spliced,
    level-flattened segments of x[loop_a:loop_b] until it is `need` samples long."""
    b = int(loop_b * SR)
    if need <= b:
        return x
    a = int(loop_a * SR)
    if key not in _FLAT_CACHE:
        _FLAT_CACHE[key] = _flatten(x[a:b])
    region = _FLAT_CACHE[key]
    rl = len(region)
    xf = min(int(xfade * SR), rl // 4)
    t = (np.arange(xf) + 0.5) / xf
    fin = np.sin(0.5 * np.pi * t)[:, None]
    fout = np.cos(0.5 * np.pi * t)[:, None]
    rng = np.random.default_rng(rng_seed)
    parts = [x[:b].astype(np.float32)]
    total = b
    prev_s = -10 * SR
    while total < need + xf:
        L = int(rng.uniform(seg_min, seg_max) * SR)
        L = min(max(L, 2 * xf + 1), rl)
        for _ in range(8):  # avoid replaying (almost) the same audio twice in a row
            s = int(rng.integers(0, rl - L + 1))
            if abs(s - prev_s) > SR:
                break
        prev_s = s
        seg = region[s:s + L]
        last = parts[-1]
        joint = (last[-xf:] * fout + seg[:xf] * fin).astype(np.float32)
        parts[-1] = last[:-xf]
        parts.append(joint)
        parts.append(seg[xf:])
        total += L - xf
    return np.concatenate(parts)
