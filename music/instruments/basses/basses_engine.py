"""Sample engine for the contrabass section (music/instruments/basses): zones, prepared recordings,
resampler, sustain extension, tremolo modulation. The note logic (desks, legato, levelling) is in
instrument.py.

  zones      every sample file, measured by basses_calib.py (calibration.json). `prepared(zone)` = the file
             trimmed at its onset and resampled ONCE to exact equal temperament - for bowed sustains
             following the player's slow intonation track, so every part of a long note is in tune - with
             natural clicks repaired, its image centred and its third-octave timbre pulled towards its
             neighbours' (zone_eq_table). Cached as .npy in _work/cache. Layers of one key can then be mixed
             before the pitch shift: one variable-rate sinc pass per desk.
  extension  notes longer than a recording are extended by chaining 1.5-3 s segments of its most
             level-stable part, each splice aligned by cross-correlation (+-1.2 periods) and crossfaded with
             correlation-compensated gains (constant power whatever the correlation), level-matched, with the
             recording's slow level wander flattened (flat_gain): no periodic loop, no pulse.
  tremolo    tremolo_am() extracts the bow-stroke modulation of a real tremolo take so it can drive a clean
             sustain recording (the hybrid tremolo in instrument.py).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from numba import njit
from scipy import signal

from core import SR
from core.dsp import raised_cosine
from core.paths import library
from core.resample import _RES, _TABLE, _ZC, resample
from core.samples import load_sample

HERE = Path(__file__).resolve().parent
CAL_PATH = HERE / "calibration.json"
CACHE = HERE / "_work" / "cache"
PREP_VERSION = 6
CTRL = 64


# ------------------------------------------------------------------------------------------ zones
@dataclass(frozen=True)
class Zone:
    file: str
    family: str
    root: int
    vl: int
    rr: int
    onset: float
    tune: float            # cents the recording is sharp (removed in `prepared`)
    lufs: float            # momentary-max loudness of a 2 s note / the whole short file, raw
    steady: tuple | None   # (start, end) seconds in the PREPARED timeline
    release: float | None
    fund_rel_db: float
    hf_ratio_db: float
    loop: tuple | None = None      # most level-stable part of the steady region (PREPARED timeline)
    attack: float = 0.0            # s until the bow attack has reached the steady level
    clicks: tuple = ()             # natural clicks to repair (PREPARED timeline)
    drift_t0: float = 0.0          # RAW file time of the first intonation frame
    drift: tuple = ()              # slow intonation (sustained) / glide (short notes), cents every drift_step s
    drift_step: float = 0.1
    fvu_db: float = 0.0            # fundamental vs. partials 2..6, dB (calibration)
    ltas: tuple = ()               # third-octave long-term spectrum 100 Hz..10 kHz, dB re. total

    @property
    def path(self) -> Path:
        return library("vsco2ce") / "Strings" / "Solo Contrabass" / self.file


def _fvu(partials_db: list) -> float:
    P = 10 ** (np.asarray(partials_db, dtype=float) / 10.0)
    return float(10 * np.log10(P[0] / max(P[1:6].sum(), 1e-30)))


UNSTABLE_CENTS = 12.0


@lru_cache(maxsize=1)
def load_zones() -> tuple[Zone, ...]:
    """All usable takes. A short take whose measured pitch moves by more than UNSTABLE_CENTS across the
    transpositions it serves (split fundamental near a body resonance, strong glide) is left out when
    the same key and layer has another, stable take."""
    data = json.loads(CAL_PATH.read_text(encoding="utf-8"))
    rows = data["zones"]
    stable = {}
    for r in rows:
        k = (r["family"], r["vl"], r["root"])
        ok = (r.get("closed_loop_spread") or 0.0) <= UNSTABLE_CENTS
        stable[k] = stable.get(k, False) or ok
    out = []
    for r in rows:
        if (r.get("closed_loop_spread") or 0.0) > UNSTABLE_CENTS and stable[(r["family"], r["vl"], r["root"])]:
            continue
        step = 2.0 ** (-r["tune_cents"] / 1200.0)       # read speed that removes the tuning error
        on = r["onset_s"]
        st = tuple((t - on) / step for t in r["steady_s"]) if r.get("steady_s") else None
        rel = (r["release_s"] - on) / step if r.get("release_s") else None
        lp = tuple((t - on) / step for t in r["loop_s"]) if r.get("loop_s") else None
        ck = tuple((t - on) / step for t in r.get("clicks_s", []))
        out.append(Zone(r["file"], r["family"], r["root"], r["vl"], r["rr"], on, r["tune_cents"], r["lufs"],
                        st, rel, r["fund_rel_db"], r["hf_ratio_db"], lp, float(r.get("attack_s", 0.0)), ck,
                        float(r.get("drift_t0_s", 0.0)), tuple(r.get("drift_cents", ())),
                        float(r.get("drift_step_s", 0.1)), _fvu(r["partials_db"]), tuple(r.get("ltas_db", ()))))
    return tuple(out)


def zones_of(family: str) -> list[Zone]:
    return [z for z in load_zones() if z.family == family]


LTAS_BANDS = np.array([100.0 * 2 ** (k / 3) for k in range(21)])
EQ_STRENGTH, EQ_SIGMA, EQ_MAX = 0.7, 4.0, 8.0


@lru_cache(maxsize=1)
def zone_eq_table() -> dict:
    """Timbre smoothing across the keyboard. One instrument's upper spectrum jumps from key to key (body
    resonances, string changes, the recording position): adjacent keys differed by up to 14 dB (sustain)
    and 30 dB (spiccato) in a third-octave band. A section averages its instruments, so every recording is
    pulled 70 % of the way towards the Gaussian-weighted (sigma 4 semitones) mean third-octave spectrum of
    its family and dynamic layer. Only the SHAPE is corrected (mean change 0 dB over the bands it touches,
    level stays with the loudness calibration), only from 2.5 f0 up (the fundamental and 2nd partial are
    the fundamental levelling's job), at most +-8 dB, smoothed over neighbouring bands."""
    zs = [z for z in load_zones() if len(z.ltas) == len(LTAS_BANDS)]
    out = {}
    for z in zs:
        grp = [g for g in zs if g.family == z.family and g.vl == z.vl]
        L = np.array([g.ltas for g in grp])
        w = np.exp(-0.5 * ((np.array([g.root for g in grp]) - z.root) / EQ_SIGMA) ** 2)
        target = (L * w[:, None]).sum(axis=0) / w.sum()
        f0 = 440.0 * 2 ** ((z.root - 69) / 12)
        valid = np.clip((LTAS_BANDS / f0 - 2.0) / 1.0, 0.0, 1.0)       # ramps in from 2 f0 to 3 f0
        diff = target - np.array(z.ltas)
        if valid.sum() < 1e-6:
            out[z.file] = tuple(np.zeros(len(LTAS_BANDS)))
            continue
        diff = diff - (diff * valid).sum() / valid.sum()
        c = np.clip(EQ_STRENGTH * diff, -EQ_MAX, EQ_MAX) * valid
        c = np.convolve(np.pad(c, 1, mode="edge"), [0.25, 0.5, 0.25], mode="valid")
        out[z.file] = tuple(round(float(v), 2) for v in c)
    return out


def apply_zone_eq(y: np.ndarray, curve_db) -> np.ndarray:
    """Zero-phase FFT filter with a smooth third-octave curve (interpolated in log frequency, 0 dB below the
    first band, held above the last): the impulse response is a few ms, no audible pre-echo."""
    c = np.asarray(curve_db, dtype=float)
    if not np.any(np.abs(c) > 0.05):
        return y
    n = len(y)
    nfft = 1 << int(np.ceil(np.log2(n + 4096)))
    f = np.fft.rfftfreq(nfft, 1 / SR)
    lf = np.log2(np.maximum(f, 1.0))
    g_db = np.interp(lf, np.log2(LTAS_BANDS), c, left=0.0, right=c[-1])
    g_db[f < LTAS_BANDS[0] * 2 ** (-1 / 6)] = 0.0
    G = 10 ** (g_db / 20.0)
    Y = np.fft.rfft(y.astype(np.float64), nfft, axis=0) * G[:, None]
    return np.fft.irfft(Y, nfft, axis=0)[:n].astype(np.float32)


@lru_cache(maxsize=256)
def prepared(z: Zone) -> np.ndarray:
    """(n, 2) float32: the file from its onset, resampled once so it sounds exactly at MIDI `root`."""
    CACHE.mkdir(parents=True, exist_ok=True)
    eq = zone_eq_table().get(z.file, ())
    key = hashlib.sha1(f"{z.file}|{z.tune:.3f}|{z.onset:.4f}|{z.clicks}|{z.drift}|{eq}|{PREP_VERSION}".encode()).hexdigest()[:16]
    cp = CACHE / f"{key}.npy"
    if cp.exists():
        try:
            a = np.load(cp)
            a.flags.writeable = False
            return a
        except Exception:
            pass
    x = load_sample(z.path)
    if len(z.drift) >= 3:
        # sustained recordings: follow the player's slow intonation (0.5 s smoothed track) so every part of
        # the note, not only its average, sits at the key (vibrato is kept: it averages out in the track)
        st0 = 2.0 ** (-max(z.drift) / 1200.0)
        n_out = int((len(x) - z.onset * SR) / max(st0, 2.0 ** (-min(z.drift) / 1200.0))) - 64
        t_src = z.onset + np.arange(n_out) / SR
        cents = np.interp(t_src, z.drift_t0 + z.drift_step * np.arange(len(z.drift)), np.asarray(z.drift))
        step = 2.0 ** (-cents / 1200.0)
        pos = z.onset * SR + np.concatenate([[0.0], np.cumsum(step[:-1])])
        keep = pos < len(x) - 40
        y = vr_resample(x, pos[keep], float(step.max()))
    else:
        step = 2.0 ** (-z.tune / 1200.0)
        y = resample(x, step, start=z.onset * SR)
    # 3 ms fade-in so a trimmed onset can never click
    k = int(0.003 * SR)
    y[:k] *= raised_cosine(k, True)[:, None].astype(np.float32)
    y = np.ascontiguousarray(y, dtype=np.float32)
    # repair natural clicks (bow knocks, chair): every isolated HF spike inside the steady part of a bowed
    # sustain (found again here with no level floor: a quiet take is normalised up by 20+ dB later) is
    # replaced, +-12 ms, by its 1 kHz low-passed version with 3 ms crossfades
    if z.family in ("susvib", "susnv") and z.steady is not None:
        from core.analysis import find_clicks
        times = set(round(t, 3) for t in z.clicks)
        times |= {round(t, 3) for t, v in find_clicks(y, threshold_db=12.0, floor_db=-140.0)
                  if z.steady[0] - 0.2 < t < z.steady[1] + 0.2}
        lp_sos = signal.butter(4, 1000.0, fs=SR, output="sos")
        for t in sorted(times):
            c = int(t * SR)
            a, b = max(0, c - int(0.012 * SR)), min(len(y), c + int(0.012 * SR))
            a0, b0 = max(0, a - 4800), min(len(y), b + 4800)
            lp = signal.sosfiltfilt(lp_sos, y[a0:b0].astype(np.float64), axis=0)[a - a0:a - a0 + (b - a)]
            w = np.ones(b - a)
            f = int(0.003 * SR)
            w[:f] = raised_cosine(f, True)
            w[-f:] = raised_cosine(f, False)
            y[a:b] = (y[a:b] * (1 - w)[:, None] + lp * w[:, None]).astype(np.float32)
    if eq:
        y = apply_zone_eq(y, eq)
    # centre the image: one player recorded off-axis is 2-8 dB louder in one channel, and which one changes
    # from key to key (the image would wander note by note); equal channel power, total power kept
    pw = (y.astype(np.float64) ** 2).mean(axis=0) + 1e-20
    y = (y * np.sqrt(pw.mean() / pw)[None, :]).astype(np.float32)
    tmp = cp.with_suffix(".tmp.npy")
    np.save(tmp, y)
    try:
        tmp.replace(cp)
    except OSError:
        pass
    y.flags.writeable = False
    return y


FLAT_HOP = 0.05


@lru_cache(maxsize=512)
def flat_gain(z: Zone, amount: float = 0.9) -> np.ndarray:
    """Gain curve (one value per 50 ms of the prepared file) that removes `amount` of the recording's slow
    level wander (0.4 s RMS) inside its steady part: one player's bow changes and swells, which a section
    averages out. 1 during the attack, ramped in over 0.3 s, held after the steady part."""
    x = prepared(z)
    xm = x.mean(axis=1).astype(np.float64)
    hop, win = int(FLAT_HOP * SR), int(0.4 * SR)
    sq = np.concatenate([[0.0], np.cumsum(xm ** 2)])
    cs = np.arange(0, len(xm) + hop, hop)
    lo_i, hi_i = np.clip(cs - win // 2, 0, len(xm)), np.clip(cs + win // 2, 0, len(xm))
    lev = np.sqrt((sq[hi_i] - sq[lo_i]) / np.maximum(hi_i - lo_i, 1) + 1e-20)
    if z.steady is None or z.loop is None:
        return np.ones(len(cs))
    t = cs / SR
    target = float(np.median(lev[(t >= z.loop[0]) & (t < z.loop[1])]))
    g = np.clip((target / lev) ** amount, 0.5, 2.0)
    t_in = z.attack + 0.1
    ramp = np.clip((t - t_in) / 0.3, 0.0, 1.0)
    g = 1.0 + (g - 1.0) * ramp
    i_end = int(np.searchsorted(t, z.steady[1]))
    if i_end < len(g):
        g[i_end:] = g[max(0, i_end - 1)]
    return g


def apply_flat(x: np.ndarray, g: np.ndarray, start: int = 0) -> np.ndarray:
    idx = np.arange(start, start + len(x)) / (FLAT_HOP * SR)
    return (x * np.interp(idx, np.arange(len(g)), g)[:, None]).astype(np.float32)


# ------------------------------------------------------------------------------------------ resampler
@njit(cache=True, fastmath=True)
def _vr_core(x, pos, table, zc, res, cutoff):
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


def vr_resample(x: np.ndarray, pos: np.ndarray, max_step: float) -> np.ndarray:
    """Read stereo x at fractional positions `pos` (one per output sample): a time-varying pitch shift with
    the same windowed-sinc kernel as core.resample (copied here because the core one takes a constant step).
    The kernel is widened for steps > 1 so pitching up never aliases."""
    xx = np.ascontiguousarray(x, dtype=np.float32)
    cutoff = min(1.0, 1.0 / max(max_step, 1e-6))
    return _vr_core(xx, np.ascontiguousarray(pos, dtype=np.float64), _TABLE, _ZC, _RES, float(cutoff))


# ------------------------------------------------------------------------------------------ extension
def extend_chain(x: np.ndarray, need: int, loop: tuple, f0: float, rng: np.random.Generator,
                 gain: np.ndarray | None = None, xf_s: float = 0.30) -> np.ndarray:
    """Make x at least `need` samples long: play it up to the end of its loop region, then chain random
    1.5..3 s segments of the loop region [a, b] (s, the most level-stable part of the steady sustain).
    Each splice: search +-1.2 periods for the best-correlated start, crossfade with gains (1-p, p) / k(p),
    k = sqrt((1-p)^2 + p^2 + 2 rho p (1-p)) (constant power for any correlation rho), match the RMS of the
    incoming segment to the outgoing one. `gain` (flat_gain) is applied to everything taken from x, so the
    result is level-flattened like a short note's source: no periodic loop, no pulse."""
    if len(x) >= need:
        return x if gain is None else apply_flat(x[:need], gain)
    a, b = int(loop[0] * SR), int(min(loop[1] * SR, len(x)))
    if b - a < int(0.8 * SR):
        y = x if gain is None else apply_flat(x, gain)
        return np.concatenate([y, np.zeros((need - len(x), 2), dtype=np.float32)])
    xf = min(int(xf_s * SR), (b - a) // 4)
    P = int(1.2 * SR / f0)
    src = (x[:b] if gain is None else apply_flat(x[:b], gain)).astype(np.float64)
    xm = src.mean(axis=1)
    out = np.zeros((need + int(4.0 * SR), 2), dtype=np.float64)
    out[:b] = src
    c = b
    p = (np.arange(xf) + 0.5) / xf
    while c < need:
        seg_len = int(rng.uniform(1.5, 3.0) * SR)
        seg_len = max(2 * xf, min(seg_len, b - a - 2 * P - 1))
        s0 = int(rng.uniform(a + P, max(a + P + 1, b - seg_len - P)))
        tail = out[c - xf:c].mean(axis=1)
        cand = xm[s0 - P:s0 + P + xf]
        num = signal.correlate(cand, tail, mode="valid", method="fft")          # len 2P+1
        e = np.concatenate([[0.0], np.cumsum(cand ** 2)])
        en = e[xf:xf + len(num)] - e[:len(num)]
        rho_all = num / (np.sqrt(en * np.dot(tail, tail)) + 1e-20)
        j = int(np.argmax(rho_all))
        rho = float(np.clip(rho_all[j], 0.0, 1.0))
        s = s0 - P + j
        seg = src[s:s + seg_len]
        r_out = np.sqrt(np.mean(out[c - xf:c] ** 2) + 1e-20)
        r_in = np.sqrt(np.mean(seg[:xf] ** 2) + 1e-20)
        gm = float(np.clip(r_out / r_in, 0.7, 1.4))
        seg = seg * np.linspace(gm, 1.0, len(seg))[:, None]
        k = np.sqrt((1 - p) ** 2 + p ** 2 + 2 * rho * p * (1 - p))
        out[c - xf:c] = out[c - xf:c] * ((1 - p) / k)[:, None] + seg[:xf] * (p / k)[:, None]
        n_new = len(seg) - xf
        out[c:c + n_new] = seg[xf:]
        c += n_new
    return out[:need].astype(np.float32)


def partial_levels(y: np.ndarray, f0: float, t0: float, t1: float, n: int = 8) -> np.ndarray:
    """Level (dB re. the strongest) of partials 1..n of a note between t0 and t1 (s): power within +-35 cents
    of k f0 (band power, so vibrato smear does not hide a partial)."""
    m = y[int(t0 * SR):int(t1 * SR)]
    m = m.mean(axis=1) if m.ndim == 2 else m
    if len(m) < 1024:
        return np.zeros(n)
    m = m - m.mean()
    nfft = 1 << int(np.ceil(np.log2(max(len(m) * 2, SR // 2))))
    P = np.abs(np.fft.rfft(m * np.hanning(len(m)), nfft)) ** 2
    df = SR / nfft
    lv = []
    for k in range(1, n + 1):
        lo, hi = k * f0 * 2 ** (-35 / 1200), k * f0 * 2 ** (35 / 1200)
        lv.append(P[int(lo / df):int(np.ceil(hi / df)) + 1].sum())
    lv = 10 * np.log10(np.asarray(lv) + 1e-30)
    return lv - lv.max()


# ------------------------------------------------------------------------------------------ tremolo
def tremolo_am(y_trem: np.ndarray, beta: float = 1.5) -> tuple[np.ndarray, np.ndarray]:
    """The bow-stroke amplitude modulation of a real tremolo recording, as gain curves around 1:
    envelope of the 300 Hz - 4 kHz band (|analytic signal|, 40 Hz smoothing) divided by its own 2 Hz trend.
    Returns (r ** beta renormalised to a local RMS of 1, r): the low partials of the real recordings modulate deeper
    than the upper band (about 11 vs 7 dB p5-p95), hence beta ~ 1.5 for the body; r itself is used to take
    the strokes out of the recording when the bow stops."""
    m = y_trem.mean(axis=1) if y_trem.ndim == 2 else y_trem
    dec = 16                                            # envelope work at 3 kHz
    sos = signal.butter(4, [300.0, 4000.0], "band", fs=SR, output="sos")
    b = signal.sosfiltfilt(sos, m)
    env = np.abs(signal.hilbert(b))[::dec]
    fs2 = SR / dec
    lp2 = signal.butter(2, 2.0, fs=fs2, output="sos")
    fast = signal.sosfiltfilt(signal.butter(2, 40.0, fs=fs2, output="sos"), env)
    slow = signal.sosfiltfilt(lp2, env)
    r = np.clip(fast / np.maximum(slow, 1e-9 + 1e-3 * slow.max()), 0.15, 2.5)
    r = r / np.maximum(signal.sosfiltfilt(lp2, r), 1e-6)
    rb = r ** beta
    # normalise the local RMS (not the mean) to 1: the body's level must not follow the stroke depth
    rb = np.clip(rb / np.sqrt(np.maximum(signal.sosfiltfilt(lp2, rb ** 2), 1e-9)), 0.05, 2.2)
    t = np.arange(len(m))
    ti = np.arange(len(r)) * dec
    return np.interp(t, ti, rb), np.interp(t, ti, np.clip(r, 0.1, 3.0))


# ------------------------------------------------------------------------------------------ helpers
def lr4(fc: float, kind: str) -> np.ndarray:
    s = signal.butter(2, fc, kind, fs=SR, output="sos")
    return np.concatenate([s, s])


def smoothstep(t: np.ndarray) -> np.ndarray:
    t = np.clip(t, 0.0, 1.0)
    return t * t * (3 - 2 * t)


def layer_weights(d: np.ndarray, pos: list[float]) -> list[np.ndarray]:
    """Equal-power crossfade weights between layers sitting at dynamic positions `pos` (sorted)."""
    k = len(pos)
    if k == 1:
        return [np.ones_like(d)]
    lv = np.asarray(pos)
    dc = np.clip(d, lv[0], lv[-1])
    idx = np.clip(np.searchsorted(lv, dc, side="right") - 1, 0, k - 2)
    frac = (dc - lv[idx]) / (lv[idx + 1] - lv[idx])
    return [np.where(idx == j, np.cos(frac * np.pi / 2), 0.0) + np.where(idx + 1 == j, np.sin(frac * np.pi / 2), 0.0)
            for j in range(k)]
