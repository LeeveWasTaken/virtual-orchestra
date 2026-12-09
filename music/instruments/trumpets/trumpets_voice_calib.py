"""Measurement and model fitting for the one-player brass voices (trumpets_voice.py).

Nothing here knows which instrument it measures: the instrument modules (trumpets_solo.py) name the recordings and
call these functions, then write the result as JSON.

  measure_take(path, key)        one sustained recording: onset, held part, bloom (how long the attack takes to
                                 reach the held level), tuning and a pitch curve, loudness, noise, stereo balance
                                 and correlation, and the level of every partial with a flag for those lost in the
                                 floor
  open_model(takes, ...)         the dynamic model of an OPEN instrument recorded at several dynamics on every
                                 semitone (TinySOL: pp, mf, ff): the partials' levels per dynamic layer and pitch,
                                 smoothed over neighbouring semitones
  OpenModel(model).levels(s, p)  O(s, pitch): the partials' levels (dB re their sum) at effort s, interpolated in dB
  fit_mute(takes, model, ...)    a mute as a LINEAR filter on that model: one transfer curve M(f) for all its
                                 recordings and one effort s per recording, so that
                                     levels(take)[k] = O(s_take, pitch)[k] + M(k f0) + offset_take + residual
                                 Fitted on the partials and, weakly, on the recorded loudness.
  direct_comparison(muted, open) no model: every muted recording against the same player's open recording of the
                                 same note at the nearest loudness, band by band
  level_timbre_coupling(colour)  how much a swell INSIDE a recording changes its timbre, against what the model
                                 would say: the strength of the player's timbre leveller
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from scipy import signal
from scipy.ndimage import median_filter, uniform_filter1d

from core import SR
from core.analysis import _kweight, pitch_track_yin
from core.samples import load_sample
from core.theory import midi_to_hz

K_MAX = 64                 # harmonics measured per recording
F_TOP = 15000.0            # ... and none above this frequency


def kweight_db(f: np.ndarray) -> np.ndarray:
    """BS.1770 K-weighting magnitude (dB) at frequencies f."""
    from core.dsp import biquad
    sos = np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0), biquad("highpass", 38.0, 0.5, 0.0)])
    _, h = signal.sosfreqz(sos, worN=np.maximum(np.asarray(f, dtype=float), 1.0), fs=SR)
    return 20 * np.log10(np.abs(h) + 1e-12)


def _frames_db(m: np.ndarray, w: int, hop: int | None = None) -> np.ndarray:
    hop = hop or w
    c = np.concatenate([[0.0], np.cumsum(m ** 2)])
    s = np.arange(0, max(1, len(m) - w + 1), hop)
    return 10 * np.log10((c[s + w] - c[s]) / w + 1e-20)


def harmonic_levels(x: np.ndarray, f0: float, win: float = 0.25) -> tuple[np.ndarray, np.ndarray]:
    """Mean power of every harmonic (dB, absolute) and of the noise beside it, over Hann windows of `win` seconds
    hopping by half; channels are measured apart and their POWERS averaged (two microphones out of phase would
    make a mono sum read several dB low). The peak is searched within +-45 cents of k*f0; the noise is the median
    of the bins between this harmonic and its neighbours. Returns (levels, noise), each K_MAX long (-200 where the
    harmonic lies above F_TOP)."""
    w = int(win * SR)
    nfft = 1 << int(np.ceil(np.log2(w * 4)))
    fr = np.fft.rfftfreq(nfft, 1 / SR)
    hw = np.hanning(w)
    K = int(min(K_MAX, F_TOP // f0))
    acc = np.zeros(K)
    nz = np.zeros(K)
    cnt = 0
    for a in range(0, len(x) - w + 1, w // 2):
        for c in range(x.shape[1]):
            seg = x[a:a + w, c]
            S = (np.abs(np.fft.rfft((seg - seg.mean()) * hw, nfft)) / (hw.sum() / 2)) ** 2
            for k in range(1, K + 1):
                f = k * f0
                i0, i1 = np.searchsorted(fr, f * 2 ** (-45 / 1200)), np.searchsorted(fr, f * 2 ** (45 / 1200)) + 1
                acc[k - 1] += S[i0:i1].max()
                j0, j1 = np.searchsorted(fr, f - 0.6 * f0), np.searchsorted(fr, f - 0.4 * f0) + 1
                j2, j3 = np.searchsorted(fr, f + 0.4 * f0), np.searchsorted(fr, f + 0.6 * f0) + 1
                nz[k - 1] += np.median(np.concatenate([S[j0:j1], S[j2:j3]]))
            cnt += 1
    lev = np.full(K_MAX, -200.0)
    noi = np.full(K_MAX, -200.0)
    lev[:K] = 10 * np.log10(acc / max(cnt, 1) + 1e-20)
    # the noise reading is a per-bin median of a Hann-windowed spectrum; a harmonic peak of the same spectrum is
    # read on the same scale, so "level - noise" is how far the partial stands out of the floor around it
    noi[:K] = 10 * np.log10(nz / max(cnt, 1) + 1e-20)
    return lev, noi


def measure_take(path: Path, key: int, max_body: float = 2.6) -> dict:
    """Everything the player needs to know about one sustained recording (times in seconds from the file start)."""
    x = load_sample(path).astype(np.float64)
    m = x.mean(axis=1)
    f_nom = midi_to_hz(key)
    L = len(m) / SR
    # ---- onset: first 1 ms frame within 30 dB of the loudest frame of the first 1.5 s
    k1 = SR // 1000
    e1 = _frames_db(m, k1)
    on = float(np.argmax(e1 > e1[:1500].max() - 30)) / 1000.0
    # ---- held part: 50 ms frames within 8 dB of the median level
    e50 = _frames_db(m, int(0.05 * SR))
    t50 = (np.arange(len(e50)) + 0.5) * 0.05
    sel = (t50 > on + 0.4) & (t50 < L - 0.3)
    med = float(np.median(e50[sel])) if sel.any() else float(e50.max())
    ok = np.nonzero((e50 > med - 8) & (t50 > on + 0.3))[0]
    hold_end = float(t50[ok[-1]]) if len(ok) else L - 0.3
    # ---- level envelope: 20 ms RMS every 5 ms from the onset; the held level is its median over the body
    w20, h5 = int(0.02 * SR), int(0.005 * SR)
    a0 = int(on * SR)
    env = _frames_db(m[a0:], w20, h5)                       # env[i] covers on + i*5 ms .. + 20 ms
    te = np.arange(len(env)) * 0.005 + 0.010                # window centres, s after the onset
    body = (te > 0.4) & (te < hold_end - on - 0.2)
    steady = float(np.median(env[body])) if body.sum() > 8 else float(np.median(env))
    sm = uniform_filter1d(env, 5, mode="nearest")
    reach = np.nonzero(sm >= steady - 2.0)[0]
    bloom = float(np.clip(te[reach[0]] if len(reach) else 0.05, 0.01, 0.45))
    # ---- pitch: YIN every 10 ms over the whole note; unreliable frames are bridged; 50 ms median, 70 ms mean
    fs, ap = pitch_track_yin(x, f_nom, on, min(L - 0.05, hold_end + 0.1), 150.0, hop=0.01)
    c = 1200 * np.log2(np.maximum(fs, 1.0) / f_nom)
    tc = on + np.arange(len(c)) * 0.01 + 0.5 * max(2 * (SR / (f_nom * 2 ** (-150 / 1200))) / SR, 0.025)
    good = ap < 0.3
    if good.sum() >= 5:
        c = np.interp(np.arange(len(c)), np.nonzero(good)[0], c[good])
    cs = uniform_filter1d(median_filter(c, 5, mode="nearest"), 7, mode="nearest")
    bsel = (tc > on + max(0.3, bloom + 0.05)) & (tc < hold_end - 0.1)
    cents = float(np.median(cs[bsel])) if bsel.sum() > 5 else float(np.median(cs))
    step = 2                                                 # a point every 20 ms
    curve = [[round(float(t), 3), round(float(v), 1)] for t, v in zip(tc[::step], cs[::step])]
    # ---- the body used for spectra and loudness
    b0 = on + max(0.35, bloom + 0.10)
    b1 = max(b0 + 0.5, min(hold_end - 0.15, b0 + max_body))
    seg = x[int(b0 * SR):int(b1 * SR)]
    kw = _kweight(seg)
    lk = float(-0.691 + 10 * np.log10(np.mean((kw ** 2).sum(axis=1)) + 1e-20))
    f0 = f_nom * 2 ** (cents / 1200)
    lev, noi = harmonic_levels(seg, f0)
    # a partial is trusted when it stands 9 dB out of the floor beside it (the spectra are averaged over ~40
    # windows, so a noise peak rarely does). No "everything above the first lost partial" rule: a mute can
    # push partials 4..6 into the floor and let 8..20 through
    valid = (lev > noi + 9.0) & (lev > lev.max() - 75.0)
    lr = float(np.corrcoef(seg[:, 0], seg[:, 1])[0, 1]) if seg[:, 0].std() > 0 and not np.allclose(seg[:, 0], seg[:, 1]) else 1.0
    bal = float(10 * np.log10((np.mean(seg[:, 1] ** 2) + 1e-20) / (np.mean(seg[:, 0] ** 2) + 1e-20)))
    # ---- how much the attack overshoots the held level (soft takes played as an accent)
    over = float(np.max(sm[te < 0.35]) - steady) if (te < 0.35).any() else 0.0
    # ---- noise: energy between the partials over energy at them, 0.6 f0 .. 10 kHz (per channel, powers averaged)
    fw, pw = signal.welch(seg, SR, nperseg=16384, axis=0)
    pw = pw.mean(axis=1)
    kk = np.maximum(1, np.round(fw / f0))
    near = np.abs(1200 * np.log2(np.maximum(fw, 1) / (kk * f0))) < 60
    band = (fw > 0.6 * f0) & (fw < 10000)
    inh = float(10 * np.log10((pw[band & ~near].sum() + 1e-30) / (pw[band & near].sum() + 1e-30)))
    return {"onset": round(on, 4), "hold_end": round(hold_end, 3), "length": round(L, 3), "bloom": round(bloom, 3),
            "overshoot_db": round(over, 1), "cents": round(cents, 2), "pitch_curve": curve,
            "pitch_p5_p95": [round(float(np.percentile(cs[bsel], 5) - cents), 1), round(float(np.percentile(cs[bsel], 95) - cents), 1)]
            if bsel.sum() > 5 else [0.0, 0.0],
            "steady_db": round(steady, 2), "lk": round(lk, 2), "peak_db": round(float(20 * np.log10(np.abs(x).max() + 1e-12)), 1),
            "noise_db": round(inh, 1), "lr_corr": round(lr, 3), "balance_db": round(bal, 2),
            "body": [round(b0, 3), round(b1, 3)],
            "harm": [round(float(v), 1) for v in lev], "valid": "".join("1" if v else "0" for v in valid),
            "centroid_h": round(float(_centroid_h(lev, valid)), 2)}


def _centroid_h(lev: np.ndarray, valid: np.ndarray) -> float:
    p = np.where(valid, 10 ** (lev / 10), 0.0)
    return float((np.arange(1, len(p) + 1) * p).sum() / (p.sum() + 1e-30))


def rel_levels(take: dict) -> tuple[np.ndarray, np.ndarray]:
    """Harmonic levels of a recording in dB re the power sum of its valid harmonics, and the validity mask."""
    lev = np.asarray(take["harm"], dtype=float)
    valid = np.array([ch == "1" for ch in take["valid"]], dtype=bool)
    tot = 10 * np.log10(np.sum(10 ** (lev[valid] / 10)) + 1e-30)
    return lev - tot, valid


# ------------------------------------------------------------------------------------------------ open model
def _fill_tail(row: np.ndarray, ok: np.ndarray, k_top: int) -> np.ndarray:
    """Continue a harmonic row beyond its last trusted partial: the slope of the last five trusted partials, at
    least 1.2 dB per harmonic down, so the tail keeps falling."""
    out = row.copy()
    idx = np.nonzero(ok)[0]
    if len(idx) == 0:
        return np.full_like(row, -90.0)
    last = idx[-1]
    k5 = idx[-5:] if len(idx) >= 5 else idx
    slope = np.polyfit(k5, row[k5], 1)[0] if len(k5) >= 2 else -3.0
    slope = min(slope, -1.2)
    for k in range(last + 1, len(row)):
        out[k] = out[last] + slope * (k - last)
    # holes inside the trusted part
    holes = np.nonzero(~ok[: last + 1])[0]
    if len(holes):
        out[holes] = np.interp(holes, idx, row[idx])
    out[k_top:] = -120.0
    return np.maximum(out, -120.0)


def open_model(takes: list[dict], layers: dict[str, float], lo: int, hi: int, span: int = 2) -> dict:
    """takes: [{"key", "layer" (name), **measure_take}], one or more per (layer, key). Returns the model:
    {"layers": [s...], "names": [...], "lo", "hi", "tab": [layer][pitch - lo][k] in dB re the harmonic sum,
     "lk": [layer][pitch - lo] recorded loudness (smoothed), "k_top": [pitch - lo] harmonics below F_TOP}.
    Smoothing: each pitch is the weighted mean (in dB) of the recordings within +-span semitones (weights
    span+1-|distance|), partial by partial in HARMONIC NUMBER; a partial lost in the floor does not vote."""
    names = sorted(layers, key=layers.get)
    P = hi - lo + 1
    tab = np.zeros((len(names), P, K_MAX))
    lk = np.zeros((len(names), P))
    k_top = [int(min(K_MAX, F_TOP // midi_to_hz(p))) for p in range(lo, hi + 1)]
    for li, name in enumerate(names):
        rows = {}
        for t in takes:
            if t["layer"] == name:
                rows.setdefault(t["key"], []).append(t)
        for pi, p in enumerate(range(lo, hi + 1)):
            acc = np.zeros(K_MAX)
            wsum = np.zeros(K_MAX)
            la, lw = 0.0, 0.0
            reach = span
            while not any(abs(q - p) <= reach for q in rows):      # no recording near: look further
                reach += 1
            for q, ts in rows.items():
                d = abs(q - p)
                if d > reach:
                    continue
                w = reach + 1 - d
                for t in ts:
                    rel, valid = rel_levels(t)
                    acc += np.where(valid, w * rel, 0.0)
                    wsum += np.where(valid, w, 0.0)
                    la += w * t["lk"]
                    lw += w
            ok = wsum > 0
            row = np.where(ok, acc / np.maximum(wsum, 1e-9), -200.0)
            tab[li, pi] = _fill_tail(row, ok, k_top[pi])
            lk[li, pi] = la / lw
    return {"layers": [float(layers[n]) for n in names], "names": names, "lo": lo, "hi": hi,
            "tab": np.round(tab, 2).tolist(), "lk": np.round(lk, 2).tolist(), "k_top": k_top}


class OpenModel:
    """O(s, pitch): harmonic levels of the open instrument at effort s (dB re the harmonic sum, K_MAX long).
    Between the recorded dynamics the levels are interpolated in dB; below the softest and above the loudest
    they continue the neighbouring slope (EXT_LO, EXT_HI of it), no further than the limits."""
    EXT_LO, EXT_HI = 1.0, 0.6
    S_MIN, S_MAX = 0.0, 1.0

    def __init__(self, d: dict):
        self.s = np.asarray(d["layers"], dtype=float)
        self.lo, self.hi = int(d["lo"]), int(d["hi"])
        self.tab = np.asarray(d["tab"], dtype=float)
        self.lk = np.asarray(d["lk"], dtype=float)
        self.k_top = np.asarray(d["k_top"], dtype=int)

    def _row(self, li: int, pitch: float) -> np.ndarray:
        x = float(np.clip(pitch, self.lo, self.hi)) - self.lo
        i = int(min(np.floor(x), self.tab.shape[1] - 2)) if self.tab.shape[1] > 1 else 0
        f = x - i
        if self.tab.shape[1] == 1:
            return self.tab[li, 0]
        return self.tab[li, i] * (1 - f) + self.tab[li, i + 1] * f

    def levels(self, s: float, pitch: float) -> np.ndarray:
        s = float(np.clip(s, self.S_MIN, self.S_MAX))
        S = self.s
        if s <= S[0]:
            a, b = self._row(0, pitch), self._row(1, pitch)
            out = a + self.EXT_LO * (s - S[0]) / (S[1] - S[0]) * (b - a)
        elif s >= S[-1]:
            a, b = self._row(len(S) - 2, pitch), self._row(len(S) - 1, pitch)
            out = b + self.EXT_HI * (s - S[-1]) / (S[-1] - S[-2]) * (b - a)
        else:
            i = int(np.searchsorted(S, s, side="right") - 1)
            f = (s - S[i]) / (S[i + 1] - S[i])
            out = self._row(i, pitch) * (1 - f) + self._row(i + 1, pitch) * f
        out = np.maximum(out, -120.0)
        # re-normalise: dB re the sum of the harmonics
        return out - 10 * np.log10(np.sum(10 ** (out / 10)))

    def loudness(self, s: float, pitch: float) -> float:
        """Recorded loudness (LUFS-like, K-weighted) of the open instrument at effort s: how loud a player is."""
        x = float(np.clip(pitch, self.lo, self.hi)) - self.lo
        i = int(min(np.floor(x), self.lk.shape[1] - 2))
        f = x - i
        col = self.lk[:, i] * (1 - f) + self.lk[:, i + 1] * f
        S = self.s
        if s <= S[0]:
            return float(col[0] + (s - S[0]) * (col[1] - col[0]) / (S[1] - S[0]))
        if s >= S[-1]:
            return float(col[-1] + (s - S[-1]) * (col[-1] - col[-2]) / (S[-1] - S[-2]))
        return float(np.interp(s, S, col))


# ------------------------------------------------------------------------------------------------ mute fit
def mute_grid(f_lo: float = 80.0, f_hi: float = F_TOP, per_octave: int = 6) -> np.ndarray:
    n = int(np.ceil(np.log2(f_hi / f_lo) * per_octave)) + 1
    return f_lo * 2 ** (np.arange(n) / per_octave)


def fit_mute(takes: list[dict], model: OpenModel, grid: np.ndarray | None = None, smooth: float = 2.0,
             level_weight: float = 0.15, s_range: tuple = (0.02, 1.0), prior_s: dict | None = None,
             prior_weight: float = 0.0, iters: int = 30) -> dict:
    """Fit levels(take)[k] = O(s_take, key)[k] + M(k f0) + c_take, and loudness(take) = Oloud(s_take, key) + C + dM
    (dM = the loudness change the transfer makes at that effort, computed from M), by alternating least squares:
    M on a log-frequency grid (piecewise linear, second differences penalised by `smooth`), c per take, s per take
    by a grid search. `prior_s` {layer name: s} with `prior_weight` pulls each layer's MEAN effort to a value
    where the data cannot decide (a shift of every s trades against a tilt of M). Returns the fit and its residuals."""
    grid = mute_grid() if grid is None else grid
    lg = np.log2(grid)
    rows = []
    for t in takes:
        rel, valid = rel_levels(t)
        f0 = midi_to_hz(t["key"]) * 2 ** (t["cents"] / 1200)
        k = np.arange(1, K_MAX + 1)
        use = valid & (rel > rel[valid].max() - 55.0) & (k * f0 < grid[-1]) & (k * f0 > grid[0])
        rows.append({"rel": rel, "use": use, "f": k * f0, "key": t["key"], "lk": t["lk"], "layer": t["layer"]})
    n_t = len(rows)
    s = np.array([prior_s.get(r["layer"], 0.5) if prior_s else 0.5 for r in rows], dtype=float)
    s_grid = np.arange(s_range[0], s_range[1] + 1e-9, 0.01)
    # interpolation matrix rows for M at the harmonic frequencies
    def interp_w(f):
        x = np.clip((np.log2(f) - lg[0]) / (lg[1] - lg[0]), 0, len(grid) - 1 - 1e-9)
        i = np.floor(x).astype(int)
        fr = x - i
        return i, fr

    D2 = np.diff(np.eye(len(grid)), 2, axis=0) * smooth
    M = np.zeros(len(grid))
    C = 0.0
    kw_cache = [kweight_db(r["f"]) for r in rows]

    def loud_shift(r, kw, srow, Mk):
        """Loudness change (dB) of the model tone at this effort when the transfer is applied."""
        o = model.levels(srow, r["key"])
        a = 10 ** ((o + kw) / 10)
        b = 10 ** ((o + kw + Mk) / 10)
        return 10 * np.log10(b.sum() / a.sum())

    for it in range(iters):
        # ---- M and c given s
        A_rows, y = [], []
        for ti, r in enumerate(rows):
            o = model.levels(s[ti], r["key"])
            idx = np.nonzero(r["use"])[0]
            i, fr = interp_w(r["f"][idx])
            for j, k in enumerate(idx):
                row = np.zeros(len(grid) + n_t)
                row[i[j]] += 1 - fr[j]
                row[i[j] + 1] += fr[j]
                row[len(grid) + ti] = 1.0
                w = 1.0 if r["rel"][k] > r["rel"][r["use"]].max() - 35 else 0.5
                A_rows.append(row * w)
                y.append((r["rel"][k] - o[k]) * w)
        A = np.vstack(A_rows + [np.hstack([D2, np.zeros((D2.shape[0], n_t))])])
        # gauge: the mean of M over the grid is 0 (its level goes to c)
        A = np.vstack([A, np.hstack([np.ones((1, len(grid))) * 0.3, np.zeros((1, n_t))])])
        yy = np.concatenate([y, np.zeros(D2.shape[0] + 1)])
        sol = np.linalg.lstsq(A, yy, rcond=None)[0]
        M = sol[: len(grid)]          # (the rest of the solution is each recording's free offset)
        # ---- the loudness constant C given s and M
        res_l = []
        for ti, r in enumerate(rows):
            i, fr = interp_w(np.clip(r["f"], grid[0], grid[-1]))
            Mk = M[i] * (1 - fr) + M[i + 1] * fr
            res_l.append(r["lk"] - model.loudness(s[ti], r["key"]) - loud_shift(r, kw_cache[ti], s[ti], Mk))
        C = float(np.median(res_l))
        # ---- s per take given M, c, C (grid search)
        new_s = s.copy()
        for ti, r in enumerate(rows):
            idx = np.nonzero(r["use"])[0]
            i, fr = interp_w(r["f"][idx])
            Mi = M[i] * (1 - fr) + M[i + 1] * fr
            i2, fr2 = interp_w(np.clip(r["f"], grid[0], grid[-1]))
            Mk = M[i2] * (1 - fr2) + M[i2 + 1] * fr2
            best, bs = 1e18, s[ti]
            for sg in s_grid:
                o = model.levels(sg, r["key"])
                e = r["rel"][idx] - o[idx] - Mi
                e = e - e.mean()                      # the offset c is free
                cost = float(np.mean(e ** 2))
                dl = r["lk"] - model.loudness(sg, r["key"]) - loud_shift(r, kw_cache[ti], sg, Mk) - C
                cost += level_weight * dl ** 2
                if prior_s and prior_weight:
                    cost += prior_weight * (sg - prior_s[r["layer"]]) ** 2 * 100.0
                if cost < best:
                    best, bs = cost, sg
            new_s[ti] = bs
        if np.max(np.abs(new_s - s)) < 0.005:
            s = new_s
            break
        s = 0.5 * s + 0.5 * new_s          # damped
    out_takes = []
    for ti, r in enumerate(rows):
        o = model.levels(s[ti], r["key"])
        idx = np.nonzero(r["use"])[0]
        i, fr = interp_w(r["f"][idx])
        Mi = M[i] * (1 - fr) + M[i + 1] * fr
        e = r["rel"][idx] - o[idx] - Mi
        e = e - e.mean()
        i2, fr2 = interp_w(np.clip(r["f"], grid[0], grid[-1]))
        Mk = M[i2] * (1 - fr2) + M[i2 + 1] * fr2
        dl = r["lk"] - model.loudness(s[ti], r["key"]) - loud_shift(r, kw_cache[ti], s[ti], Mk) - C
        out_takes.append({"s": round(float(s[ti]), 3), "rms_db": round(float(np.sqrt(np.mean(e ** 2))), 2),
                          "n": int(len(idx)), "level_residual_db": round(float(dl), 1)})
    return {"grid_hz": [round(float(v), 1) for v in grid], "transfer_db": [round(float(v), 2) for v in M],
            "level_const_db": round(C, 2), "takes": out_takes, "iterations": it + 1}


def transfer_at(fit: dict, f: np.ndarray) -> np.ndarray:
    g = np.asarray(fit["grid_hz"], dtype=float)
    return np.interp(np.log2(np.clip(f, g[0], g[-1])), np.log2(g), np.asarray(fit["transfer_db"], dtype=float))


# ------------------------------------------------------------------------------------------------ direct comparison
BANDS_HZ = [0.0, 500.0, 1000.0, 2000.0, 4000.0, 8000.0, F_TOP]


def band_shares(take: dict) -> list[float]:
    """Share of the trusted partials' power in each band of BANDS_HZ (dB re their sum)."""
    rel, valid = rel_levels(take)
    f = np.arange(1, K_MAX + 1) * midi_to_hz(take["key"]) * 2 ** (take["cents"] / 1200)
    p = np.where(valid, 10 ** (rel / 10), 0.0)
    return [round(float(10 * np.log10(p[(f >= a) & (f < b)].sum() + 1e-12)), 1) for a, b in zip(BANDS_HZ[:-1], BANDS_HZ[1:])]


def direct_comparison(muted: list[dict], opened: list[dict]) -> list[dict]:
    """No model: every muted recording against the SAME player's open recording of the same note whose recorded
    loudness is nearest (same instrument, same room). Band shares of the partials, muted minus open, in dB. The two
    are not the same dynamic (the level difference is given), so this is the mute AND a difference of effort."""
    out = []
    for t in muted:
        same = [o for o in opened if o["key"] == t["key"]]
        if not same:
            continue
        o = min(same, key=lambda o: abs(o["lk"] - t["lk"]))
        a, b = band_shares(t), band_shares(o)
        out.append({"key": t["key"], "layer": t["layer"], "open_layer": o["layer"], "level_minus_open_db": round(t["lk"] - o["lk"], 1),
                    "bands_db": [round(x - y, 1) if min(x, y) > -60 else None for x, y in zip(a, b)]})
    return out


# ------------------------------------------------------------------------------------------------ level and timbre
def level_timbre_coupling(col, split_h: float = 3.5) -> dict:
    """Is a swell INSIDE a recording a change of timbre too? Along the held part of every raw recording (0.2 s
    windows): the regression slope of the level above the 3rd partial on the level of the whole tone (dB per dB;
    1 = the spectrum does not change). `col` is a trumpets_voice.Colour: its model says what the slope would be if the
    swell were a change of effort. Returns the medians and the share of the model's coupling that the recordings
    show, which is how strongly the player's timbre follows a recording's own level (dev_scale)."""
    data, model = [], []
    for t in col.takes:
        x = load_sample(t.path).astype(np.float64).mean(axis=1)
        f0 = midi_to_hz(t.key) * 2 ** (t.cents / 1200)
        a = int((t.onset + max(0.35, t.bloom + 0.1)) * SR)
        b = int((t.hold_end - 0.15) * SR)
        w = int(0.2 * SR)
        xh = signal.sosfiltfilt(signal.butter(6, split_h * f0, "high", fs=SR, output="sos"), x)
        L = np.array([10 * np.log10(np.mean(x[s:s + w] ** 2) + 1e-20) for s in range(a, b - w, w // 2)])
        H = np.array([10 * np.log10(np.mean(xh[s:s + w] ** 2) + 1e-20) for s in range(a, b - w, w // 2)])
        if len(L) < 6 or L.max() - L.min() < 1.5:
            continue
        k = np.arange(1, K_MAX + 1)
        hi = (k > split_h) & (k * f0 < F_TOP)
        d0, d1 = max(0.0, t.s - 0.05), min(1.0, t.s + 0.05)
        hf = [10 * np.log10(np.sum(10 ** (col.base(d, t.key)[hi] / 10))) for d in (d0, d1)]
        data.append(float(np.polyfit(L, H, 1)[0]))
        model.append(1.0 + (hf[1] - hf[0]) / (d1 - d0) / col.model.db_per_d(t.key))
    dm, mm = float(np.median(data)), float(np.median(model))
    return {"recordings": len(data), "slope_recordings": round(dm, 2), "slope_model": round(mm, 2),
            "dev_scale": round(float(np.clip((dm - 1.0) / max(mm - 1.0, 1e-6), 0.0, 1.0)), 2)}
