"""Shared building blocks of the rhythm_bass folder.

  calibration I/O            calibration.json of this folder (one take per line)
  rise, damper_gain          click-free ramps and the gain curve of a hand that stops a string
  safety_limiter             transparent look-ahead peak limiter (idle on single notes; catches fff double stops)
  morph_sos                  the timbre morph: octave-of-partials band gains -> a cascade of peaking filters
  loudness_mmax              momentary-max loudness of a mono signal as it will sound in both channels
  ring_extend                continue a decaying note past the end of its recording (decaying, phase-matched loop)
  loop_extend                hold a bowed note longer than its recording (phase-matched loop of the steady part)
  xcorr_lag                  the lag that lines one signal up with another (release samples, loop splices)

Everything here is our own code. damper_gain and safety_limiter are copied from
music/instruments/mallets/mallets_common.py (folders never import each other).
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import numpy as np
from numba import njit
from scipy import signal

from core import SR
from core.analysis import loudness_curve
from core.dsp import biquad

HERE = Path(__file__).resolve().parent
CALIBRATION = HERE / "calibration.json"
LN1000 = 6.907755278982137        # ln(1000): T60 -> decay rate (amplitude ~ exp(-LN1000 t / T60))


def rise(n: int) -> np.ndarray:
    if n <= 0:
        return np.zeros(0)
    return 0.5 - 0.5 * np.cos(np.pi * (np.arange(n) + 0.5) / n)


def damper_gain(n: int, gate: int, t60: float, onset: float = 0.012) -> np.ndarray:
    """Gain: 1 until `gate`, then an exponential decay with the given T60 whose rate fades in over `onset`
    seconds (a finger settling on the string: no step in the slope, so no click)."""
    g = np.ones(n)
    if gate >= n:
        return g
    gate = max(gate, 0)
    t = np.arange(n - gate) / SR
    on = max(onset, 1e-4)
    u = np.clip(t / on, 0.0, 1.0)
    ramp_int = np.where(t < on, on * (u ** 3 - 0.5 * u ** 4), on * 0.5 + (t - on))
    g[gate:] = np.exp(-(LN1000 / t60) * ramp_int)
    return g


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
    """Transparent look-ahead peak limiter (stereo-linked). Silent below threshold - knee. Returns
    (y, max gain reduction dB)."""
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


# ------------------------------------------------------------------------------------------ calibration
@lru_cache(maxsize=4)
def _calib_cached(mtime: float) -> dict:
    return json.loads(CALIBRATION.read_text(encoding="utf-8"))


def load_calibration() -> dict:
    if not CALIBRATION.exists():
        return {}
    return _calib_cached(CALIBRATION.stat().st_mtime)


def save_calibration_section(name: str, data) -> None:
    """Sections are dicts; every entry of a section is written on one line (2,300 takes stay readable in a diff)."""
    cur = json.loads(CALIBRATION.read_text(encoding="utf-8")) if CALIBRATION.exists() else {}
    cur[name] = data
    lines = ["{"]
    names = sorted(cur)
    for i, sec in enumerate(names):
        val = cur[sec]
        end = "," if i < len(names) - 1 else ""
        if isinstance(val, dict):
            lines.append(f' {json.dumps(sec)}: {{')
            ks = list(val)
            for j, k in enumerate(ks):
                lines.append(f'  {json.dumps(k)}: {json.dumps(val[k], separators=(",", ":"))}' + ("," if j < len(ks) - 1 else ""))
            lines.append(" }" + end)
        else:
            lines.append(f' {json.dumps(sec)}: {json.dumps(val)}{end}')
    lines.append("}")
    with open(CALIBRATION, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    _calib_cached.cache_clear()


# ------------------------------------------------------------------------------------------ timbre morph
@lru_cache(maxsize=512)
def _morph_design(f0_r: float, edges: tuple, top: float):
    """Centre frequencies, filter kinds and the inverse interaction matrix for a note."""
    cs, kinds = [], []
    for a, b in zip(edges[:-1], edges[1:]):
        lo = a * f0_r
        if lo >= top:
            break
        cs.append(min(np.sqrt(a * b) * f0_r, 0.40 * SR))
        kinds.append("peak")
    # the last used band becomes a shelf so everything above it follows
    kinds[-1] = "highshelf"
    cs[-1] = min(edges[len(cs) - 1] * f0_r * 1.25, 0.35 * SR)
    probe = np.array(cs)
    probe[-1] = min(cs[-1] * 1.8, 0.42 * SR)
    m = np.zeros((len(cs), len(cs)))
    for j, (c, k) in enumerate(zip(cs, kinds)):
        sos = biquad(k, c, 1.41 if k == "peak" else 0.707, 6.0)
        _, h = signal.sosfreqz(sos, worN=probe, fs=SR)
        m[:, j] = 20 * np.log10(np.abs(h) + 1e-12) / 6.0
    return cs, kinds, np.linalg.pinv(m, rcond=0.02)


def morph_sos(f0_hz: float, gains_db, edges: tuple, top: float, limit: float = 16.0):
    """SOS cascade whose response at the band centres is `gains_db` (octave-of-partials bands anchored at f0).
    The filters overlap, so their gains are solved for (interaction matrix) and corrected three times against
    the response the cascade really has. None when every gain is under 0.15 dB."""
    g = np.asarray(gains_db, dtype=float)
    if not np.any(np.abs(g) > 0.15):
        return None
    cs, kinds, minv = _morph_design(round(float(f0_hz), 2), tuple(edges), float(top))
    k = len(cs)
    tgt = g[:k]
    probe = np.array(cs)
    probe[-1] = min(cs[-1] * 1.8, 0.42 * SR)

    def build(sol):
        rows = [biquad(kind, c, 1.41 if kind == "peak" else 0.707, float(v)) for c, kind, v in zip(cs, kinds, sol) if abs(v) > 0.02]
        return np.concatenate(rows, axis=0) if rows else None

    sol = np.clip(minv @ tgt, -limit, limit)
    for _ in range(3):
        sos = build(sol)
        if sos is None:
            break
        _, h = signal.sosfreqz(sos, worN=probe, fs=SR)
        err = tgt - 20 * np.log10(np.abs(h) + 1e-12)
        if np.max(np.abs(err)) < 0.2:
            break
        sol = np.clip(sol + minv @ err, -limit, limit)
    return build(sol)


def loudness_mmax(x: np.ndarray, seconds: float | None = None) -> float:
    """Momentary-max loudness (LUFS) of mono x played in both channels (first `seconds` only if given)."""
    seg = np.asarray(x if seconds is None else x[: int(seconds * SR)], dtype=np.float64)
    st = np.stack([seg, seg], axis=1)
    return float(loudness_curve(st, 0.4, 0.05)[1].max())


# ------------------------------------------------------------------------------------------ extensions
def xcorr_lag(ref: np.ndarray, x: np.ndarray, max_lag: int) -> tuple[int, float]:
    """(lag, normalised correlation): x[lag: lag + len(ref)] is the stretch of x most like ref, 0 <= lag <= max_lag."""
    n = len(ref)
    max_lag = int(max(0, min(max_lag, len(x) - n)))
    if n < 8 or max_lag <= 0:
        return 0, 0.0
    r = np.asarray(ref, dtype=np.float64)
    seg = np.asarray(x[: n + max_lag], dtype=np.float64)
    cc = signal.correlate(seg, r, mode="valid")
    c2 = np.concatenate([[0.0], np.cumsum(seg ** 2)])
    en = np.sqrt((c2[n: n + len(cc)] - c2[: len(cc)]) * np.dot(r, r)) + 1e-20
    rho = cc / en
    i = int(np.argmax(rho))
    return i, float(rho[i])


def _loop_points(x: np.ndarray, a: int, b: int, period: float, xf: int) -> tuple[int, int, float]:
    """Refine a loop [a, b) so the stretch before a looks like the stretch before b (search +-0.6 period)."""
    span = int(max(2, 0.6 * period))
    ref = x[b - xf: b]
    lo = max(xf, a - span)
    lag, rho = xcorr_lag(ref, x[lo - xf: a + span], 2 * span)
    return lo + lag, b, rho


def ring_extend(x: np.ndarray, need: int, period: float, loop: float = 1.2, xfade: float = 0.12) -> np.ndarray:
    """A decaying (plucked) note continued to `need` samples: its last `loop` seconds are repeated, the splice
    put where the waveforms line up and crossfaded linearly, every pass lower by what the note loses in that
    time (a straight line through the level of its last 1.8 s, held between 0.8 and 8 dB per second)."""
    n = len(x)
    if need <= n:
        return x
    y = np.asarray(x, dtype=np.float64)
    xf = int(xfade * SR)
    b = n
    a = b - int(loop * SR)
    if a - xf - int(period) - 8 < 0:
        return np.concatenate([y, np.zeros(need - n)])
    a, b, _ = _loop_points(y, a, b, period, xf)
    w = int(0.1 * SR)
    m = min(n, int(1.8 * SR)) // w
    lv = [10 * np.log10(np.mean(y[n - (m - i) * w: n - (m - i - 1) * w] ** 2) + 1e-30) for i in range(m)]
    slope = float(np.clip(np.polyfit(np.arange(m) * 0.1, lv, 1)[0], -8.0, -0.8))
    step = 10 ** (slope * (b - a) / SR / 20.0)
    out = [y[:b - xf]]
    fin = np.linspace(0.0, 1.0, xf, endpoint=False)
    tail = y[b - xf: b]
    k = 1
    total = b - xf
    while total < need:
        seg = y[a - xf: b] * step ** k
        seg[:xf] = tail * (1.0 - fin) + seg[:xf] * fin
        tail = seg[len(seg) - xf:].copy()
        out.append(seg[: len(seg) - xf])
        total += len(seg) - xf
        k += 1
    out.append(tail * (1.0 - fin))
    return np.concatenate(out)[:need]


def loop_extend(x: np.ndarray, need: int, a: int, b: int, period: float, xfade: float = 0.2) -> np.ndarray:
    """A sustained (bowed) note held to `need` samples: [a, b) is repeated, the passes level-matched, the splice
    put where the waveforms line up, crossfaded with constant power weighted by their correlation."""
    n = len(x)
    if need <= n:
        return x
    y = np.asarray(x, dtype=np.float64)
    xf = int(min(xfade * SR, (b - a) // 3))
    if xf < 64 or a - xf - int(period) < 0 or b > n:
        return np.concatenate([y, np.zeros(need - n)])
    a, b, rho = _loop_points(y, a, b, period, xf)
    ra = np.sqrt(np.mean(y[a - xf: a + xf] ** 2) + 1e-30)
    rb = np.sqrt(np.mean(y[b - xf: b] ** 2) + 1e-30)
    lvl = float(np.clip(rb / ra, 0.5, 2.0))               # what the start of a pass must be scaled by to continue the end
    u = (np.arange(xf) + 0.5) / xf
    rho = float(np.clip(rho, 0.0, 1.0))
    fin, fout = u, 1.0 - u
    norm = 1.0 / np.sqrt(fin ** 2 + fout ** 2 + 2.0 * rho * fin * fout)
    out = [y[:b - xf]]
    tail = y[b - xf: b]
    total = b - xf
    ramp_len = b - a
    while total < need + xf:
        seg = y[a - xf: b].copy()
        # level: start at lvl (continuing the previous end), glide back to 1 over the pass
        gl = np.ones(len(seg))
        gl[: xf + ramp_len] = lvl + (1.0 - lvl) * np.clip((np.arange(xf + ramp_len) - xf) / max(1, ramp_len - xf), 0.0, 1.0)
        seg *= gl
        seg[:xf] = (tail * fout + seg[:xf] * fin) * norm
        tail = seg[len(seg) - xf:].copy()
        out.append(seg[: len(seg) - xf])
        total += len(seg) - xf
    return np.concatenate(out)[:need]
