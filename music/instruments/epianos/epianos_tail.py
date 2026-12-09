"""Tail continuation for recordings that stop while the note is still ringing (our own synthesis).

The Wurlitzer files and most of the CP80 files of Greg Sullivan's E-Pianos are cut 4..37 dB below their attack
(the original SoundFonts looped them; the FLAC conversion has no loops). A looped tail freezes the timbre. Here
the end of each recording is measured and continued by a model of the instrument:

reed (Wurlitzer): one steel reed swings at f1 and decays; the electrostatic pickup is a memoryless non-linearity,
  so the output is harmonics locked to k f1 whose levels are functions of the reed's amplitude (measured: at ff
  the fundamental RISES for two seconds while the reed decays, and single harmonics pass through nulls). Free
  damped partials are the wrong model. With a polynomial non-linearity and a reed swing u(t) = exp(-alpha t),
  harmonic k is sum_i w_ki u ** (k + 2 i): `fit_reed` finds alpha by a one-dimensional search and the w by least
  squares on the harmonics' measured tracks, pins every harmonic to its measured level and phase at the cut, and
  `synth_reed` evaluates the same formula after the cut. The lowest power wins as the reed dies away: the colour
  fades to a pure tone the way the instrument does it (harmonic k at k times the fundamental's rate).

strings (CP80): real strings, each partial a damped sinusoid, pairs of strings beat. `fit_modes`: spectral peaks
  of the last seconds, clustered into bands; per band heterodyne to 0 Hz, Blackman-Harris window (rejects the
  neighbours by > 90 dB); frequency from the slope of the baseband phase, level and phase from the last frames,
  the decay rate from the slope of the log magnitude, bounded around the overall rate. One damped sinusoid per
  band; a band that beats deeply and regularly becomes two (matrix pencil), so its beat goes on.

`extend` crossfades from the recording into the model; `holdout` cuts a recording early, continues it and
compares with what was really recorded: the evidence that a continued tail behaves like the instrument (README).
"""
from __future__ import annotations

import numpy as np
from scipy.signal import get_window

VERSION = "t13"            # bump when anything here changes what extend() returns (part of the cache key)
REED_TERMS = 3            # terms per harmonic of the reed model: u^k, u^(k+2), u^(k+4)
LN1000 = 6.907755278982137


# ------------------------------------------------------------------------------------------ shared pieces
def _bh(lw: int) -> np.ndarray:
    return get_window("blackmanharris", lw, fftbins=False)


def baseband(x: np.ndarray, sr: int, fc: float, lw: int, hop: int, n0: int, n1: int) -> tuple[np.ndarray, np.ndarray]:
    """z[m] = sum_n x[n] w[n - c_m] exp(-j 2 pi fc n / sr) / sum(w) for every window that lies inside [n0, n1).
    Returns (window centres in samples, z): |2 z| is the amplitude of a sinusoid at fc, arg z its phase at n = 0."""
    w = _bh(lw)
    starts = np.arange(n0, n1 - lw + 1, hop)
    if len(starts) == 0:
        return np.zeros(0), np.zeros(0, dtype=complex)
    idx = starts[:, None] + np.arange(lw)[None, :]
    ph = np.exp(-2j * np.pi * fc * idx / sr)
    z = (x[idx] * w[None, :] * ph).sum(axis=1) / w.sum()
    return starts + (lw - 1) / 2.0, z


def _line(t: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    """Least-squares line y ~ a + b t: (a, b)."""
    if len(t) < 2:
        return float(y[-1]) if len(y) else 0.0, 0.0
    b, a = np.polyfit(t, y, 1)
    return float(a), float(b)


# ------------------------------------------------------------------------------------------ reed (Wurlitzer)
def reed_tracks(x: np.ndarray, sr: int, f1: float, K: int, t0: float, t1: float) -> tuple[np.ndarray, np.ndarray, int]:
    """Complex amplitudes of harmonics 1..K of f1 through [t0, t1]: (times s, Z (K, M), window length)."""
    lw = int(max(8.0 * sr / f1, 0.025 * sr))
    lw = min(lw, int(0.45 * (t1 - t0) * sr))
    hop = max(1, lw // 8)
    n0, n1 = int(t0 * sr), min(len(x), int(round(t1 * sr)))
    rows = []
    cen = np.zeros(0)
    for k in range(1, K + 1):
        cen, z = baseband(x, sr, k * f1, lw, hop, n0, n1)
        rows.append(z)
    return cen / sr, np.array(rows), lw


def fit_reed(x: np.ndarray, sr: int, f0: float, alpha_bounds: tuple[float, float] | None = None,
             span: float = 3.0, floor_db: float = 60.0) -> dict:
    """The reed model of the end of x. Returns {"f1", "alpha" (1/s), "k": harmonic numbers, "W": (K, J) complex
    coefficients: harmonic k at time t after the cut is sum_i W[k, i] u ** (k + 2 i), u = exp(-alpha t)}.

    alpha is found by a one-dimensional search (the fit is linear in W for a given alpha); alpha_bounds (1/s)
    keeps it near the keyboard's trend (calibration), because a loud note cut while its fundamental still rises
    says little about the reed's decay. Each harmonic is then pinned to its measured level and phase at the cut
    (the join is coherent), and a harmonic whose model would rise after the cut falls back to the plain power
    law u ** k from its measured value."""
    x = np.asarray(x, dtype=np.float64)
    T = len(x) / sr
    t0 = max(min(0.08, 0.3 * T), T - span)
    t, Z, lw = reed_tracks(x, sr, f0, 1, t0, T)
    n_late = max(4, int(np.sum(t >= T - max(0.15, 0.35 * (T - t0)))))
    f1 = f0 + _line(t[-n_late:], np.unwrap(np.angle(Z[0]))[-n_late:])[1] / (2 * np.pi)
    K = int(min(30, 0.45 * sr / f1))
    t, Z, lw = reed_tracks(x, sr, f1, K, t0, T)
    n_late = max(4, int(np.sum(t >= T - max(0.15, 0.35 * (T - t0)))))
    pw = (np.abs(Z) ** 2).sum(axis=1)
    keep = pw > pw.max() * 10 ** (-floor_db / 10)
    keep[0] = True
    ks = np.arange(1, K + 1)[keep]
    Z = Z[keep]
    tau = t - T                                   # <= 0 inside the recording
    lo, hi = alpha_bounds if alpha_bounds else (0.5 / 8.686, 45.0 / 8.686)
    # the fundamental never falls faster than the reed for long (for a small swing it IS the reed; driven hard it
    # lags behind): its late slope is a floor for alpha. (Without it a 0.66 s mp file was fitted with 13 dB/s
    # where its own level and its f and ff sisters say 25.)
    s1 = -_line(tau[-n_late:], np.log(np.abs(Z[0, -n_late:]) + 1e-15))[1]
    lo = float(min(max(lo, 0.9 * s1), hi))
    best = None
    for al in np.geomspace(lo, hi, 48):
        lu = -al * tau                            # log of the reed's swing, >= 0 going back in time
        E, W = 0.0, []
        for k, z in zip(ks, Z):
            # columns u ** (k + 2 i), each scaled by its largest value (log domain: no overflow far back in time)
            ex = lu[:, None] * (k + 2 * np.arange(REED_TERMS))[None, :]
            mx = ex.max(axis=0)
            B = np.exp(ex - mx)
            sc = np.sqrt((B ** 2).sum(axis=0))
            Bn = B / sc
            w = np.linalg.solve(Bn.T @ Bn + 1e-4 * np.eye(REED_TERMS), Bn.T @ z)
            E += float(np.sum(np.abs(z - Bn @ w) ** 2))
            W.append(w / sc * np.exp(-mx))
        if best is None or E < best[0]:
            best = (E, float(al), np.array(W))
    E, alpha, W = best
    fit_res = float(10 * np.log10(E / (np.sum(np.abs(Z) ** 2) + 1e-30) + 1e-30))
    # pin every harmonic to its measured value at the cut (late regression of log magnitude and phase)
    tl = tau[-n_late:]
    ug = np.exp(-alpha * np.linspace(0.0, 5.0 / alpha, 200))
    n_fallback = 0
    for j, k in enumerate(ks):
        a_log, _ = _line(tl, np.log(np.abs(Z[j, -n_late:]) + 1e-15))
        ph, _ = _line(tl, np.unwrap(np.angle(Z[j, -n_late:])))
        meas = np.exp(a_log + 1j * ph)
        model = W[j].sum()
        ok = abs(model) > 1e-12 and 0.5 < abs(meas) / abs(model) < 2.0
        if ok:
            Wj = W[j] * (meas / model)
            mag = np.abs(sum(Wj[i] * ug ** (k + 2 * i) for i in range(REED_TERMS)))
            ok = bool(mag.max() <= abs(meas) * 10 ** (1.5 / 20))
        if ok:
            W[j] = Wj
        else:
            W[j] = 0.0
            W[j, 0] = meas
            n_fallback += 1
    return {"kind": "reed", "f1": float(f1), "alpha": alpha, "k": ks, "W": W, "T": T, "fit_res_db": fit_res,
            "fallback": n_fallback}


def synth_reed(spec: dict, sr: int, n: int, start: int = 0) -> np.ndarray:
    """The reed model at samples start .. start + n - 1 after the cut (negative start: inside the recording)."""
    t = (start + np.arange(n)) / sr
    u = np.exp(-spec["alpha"] * t)
    y = np.zeros(n)
    for k, w in zip(spec["k"], spec["W"]):
        z = np.zeros(n, dtype=complex)
        for i in range(len(w)):
            if w[i] != 0:
                z += w[i] * u ** (k + 2 * i)
        y += 2 * np.real(z * np.exp(2j * np.pi * k * spec["f1"] * (t + spec["T"])))
    return y


def reed_tail_seconds(spec: dict, drop_db: float) -> float:
    return float(drop_db / 8.686 / max(spec["alpha"], 1e-3))


# ------------------------------------------------------------------------------------------ strings (CP80)
def _spectrum(x: np.ndarray, sr: int) -> tuple[np.ndarray, np.ndarray]:
    w = np.hanning(len(x))
    nfft = 1 << int(np.ceil(np.log2(len(x) * 4)))
    S = np.abs(np.fft.rfft((x - x.mean()) * w, nfft)) / (w.sum() / 2)
    return np.fft.rfftfreq(nfft, 1 / sr), 20 * np.log10(S + 1e-15)


def find_peaks(x: np.ndarray, sr: int, f0: float, floor_db: float = 65.0, fmax: float | None = None,
               kmax: int = 160) -> list[tuple[float, float]]:
    """(frequency, level dB) of the spectral peaks of x within floor_db of the strongest, above 0.6 f0."""
    f, S = _spectrum(x, sr)
    fmax = fmax or 0.45 * sr
    top = S.max()
    i = np.nonzero((S[1:-1] > S[:-2]) & (S[1:-1] >= S[2:]) & (S[1:-1] > top - floor_db))[0] + 1
    i = i[(f[i] > 0.6 * f0) & (f[i] < fmax)]
    # a peak must stand 10 dB above the median of its neighbourhood (+-0.4 f0): no noise humps, no window skirts
    half = max(3, int(0.4 * f0 / (f[1] - f[0])))
    out = []
    for j in i:
        loc = np.median(S[max(0, j - half): j + half])
        if S[j] < loc + 10.0:
            continue
        a, b, c = S[j - 1], S[j], S[j + 1]
        den = a - 2 * b + c
        p = 0.5 * (a - c) / den if den != 0 else 0.0
        out.append((float((j + p) * (f[1] - f[0])), float(b)))
    # strongest first; a peak 30 dB under a stronger one within half a fundamental is that one's skirt
    out.sort(key=lambda t: -t[1])
    kept: list[tuple[float, float]] = []
    for fq, lv in out:
        if not any(abs(fq - f2) < 0.5 * f0 and l2 > lv + 30.0 for f2, l2 in kept):
            kept.append((fq, lv))
    return sorted(kept[:kmax])


def cluster(peaks: list[tuple[float, float]], delta: float) -> list[float]:
    """Band centres: runs of peaks closer than delta, each band at most delta wide; a band is centred on its
    strongest peak."""
    bands = []
    cur: list[tuple[float, float]] = []
    for f, lv in peaks:
        if cur and (f - cur[-1][0] >= delta or f - cur[0][0] > delta):
            bands.append(max(cur, key=lambda t: t[1])[0])
            cur = []
        cur.append((f, lv))
    if cur:
        bands.append(max(cur, key=lambda t: t[1])[0])
    return bands


def pencil(z: np.ndarray, order: int) -> np.ndarray:
    """Matrix pencil: the `order` poles lambda (per sample of z) of z[m] ~ sum_j c_j lambda_j ** m."""
    M = len(z)
    L = max(order + 1, min(M // 3, 40))
    Y = np.lib.stride_tricks.sliding_window_view(z, L + 1)
    _, _, Vh = np.linalg.svd(Y, full_matrices=False)
    V = Vh[:order].T                             # (L + 1, order): spans the vectors [1, lambda, lambda^2, ...]
    return np.linalg.eigvals(np.linalg.pinv(V[:-1]) @ V[1:])


def beating_pair(z: np.ndarray, tz: np.ndarray, alpha_ref: float, half_band: float):
    """Two damped modes for a band that beats deeply and regularly (a pair of strings nearly alike), or None.
    z: the band's baseband signal at times tz. Tried only where the magnitude swings by more than 10 dB around
    the line through its decay (the decay itself, or a decay in two stages, is no beat); accepted only if two
    modes explain the band to -20 dB, both decay at a believable rate, lie inside the band and beat at least
    twice within the span. Returns [(decay 1/s, offset Hz, complex amplitude at tz[0]), ...]."""
    if len(z) < 48:
        return None
    lm = 20 * np.log10(np.abs(z) + 1e-15)
    a_l, b_l = _line(tz, lm)
    dev = lm - (a_l + b_l * tz)
    if np.percentile(dev, 95) - np.percentile(dev, 5) < 10.0:
        return None
    step = max(1, int(round((1.0 / 40.0) / (tz[1] - tz[0]))))          # about 40 values a second
    zd, td = z[::step], tz[::step]
    if len(zd) < 24:
        return None
    dt = td[1] - td[0]
    try:
        lam = pencil(zd, 2)
    except np.linalg.LinAlgError:
        return None
    if len(lam) < 2 or np.any(np.abs(lam) < 1e-6):
        return None
    B = lam[None, :] ** np.arange(len(zd))[:, None]
    c, *_ = np.linalg.lstsq(B, zd, rcond=None)
    res = float(np.sum(np.abs(zd - B @ c) ** 2) / (np.sum(np.abs(zd) ** 2) + 1e-30))
    al = -np.log(np.abs(lam)) / dt
    nu = np.angle(lam) / (2 * np.pi * dt)
    span = td[-1] - td[0]
    ok = (res < 10 ** (-20 / 10) and al.min() > 0.1 * alpha_ref and al.max() < 6.0 * alpha_ref
          and np.abs(nu).max() <= half_band and abs(nu[0] - nu[1]) >= 2.0 / span
          and np.abs(c).min() > 10 ** (-25 / 20) * np.abs(c).max())
    return [(float(a), float(n), complex(cj)) for a, n, cj in zip(al, nu, c)] if ok else None


def fit_modes(x: np.ndarray, sr: int, f0: float, t0: float, t1: float, floor_db: float = 65.0,
              alpha_bounds: tuple[float, float] | None = None) -> dict:
    """The partials still sounding at the end of x, each as one damped sinusoid: {"kind": "modes", "modes":
    (K, 4) array of [frequency Hz, decay rate 1/s, amplitude at t1, phase at t1], "alpha_ref": overall decay rate}.

    Per band (a spectral peak of the last seconds, or a cluster of close peaks): heterodyne to 0 Hz with a
    Blackman-Harris window (rejects the neighbouring partials by > 90 dB); the frequency is the slope of the
    baseband phase over the late frames, level and phase are those of the last frames, the decay rate is the
    slope of the log magnitude over [t0, t1], kept between 0.5 and 3 times the overall rate (alpha_ref, itself
    kept inside alpha_bounds when calibration passes the keyboard's trend).

    A pair of strings that beats is one band here. Where the beat is deep and regular (`beating_pair`: the
    middle C of this CP80 swings between -12 and -45 dB every 1.25 s, and its files end inside a null) the band
    becomes two modes and the beat goes on. Elsewhere the beat is NOT continued: the band goes on from a level
    half-way (in dB) between where the beat stood at the cut and the line through its decay. (Two free modes
    in EVERY band predicted held-out recordings worse than one: most beats here last longer than a fit near
    the cut can resolve. README, "Tails".)"""
    x = np.asarray(x, dtype=np.float64)
    n0, n1 = int(t0 * sr), min(len(x), int(round(t1 * sr)))
    seg = x[n0:n1]
    T = (n1 - n0) / sr
    late = seg[-int(min(max(0.25, 0.5 * T), 2.0, T) * sr):]     # what is still sounding near the cut
    peaks = find_peaks(late, sr, f0, floor_db=floor_db)
    delta = float(np.clip(0.33 * f0, 8.0, 60.0))
    lw = max(int(min(4.0 * sr / delta, 0.3 * (n1 - n0))), int(0.012 * sr))
    eff_delta = 4.0 * sr / lw                    # what the window really separates
    bands = cluster(peaks, max(delta, eff_delta))
    hop = max(1, lw // 8)
    dt = hop / sr
    # overall decay rate over the fit span (robust against beats: a line through the log envelope)
    e = np.sqrt(np.convolve(seg ** 2, np.ones(lw) / lw, mode="valid")[::hop] + 1e-30)
    alpha_ref = float(max(-_line(np.arange(len(e)) * dt, np.log(e))[1], 0.02)) if len(e) >= 4 else 0.3
    if alpha_bounds:
        alpha_ref = float(np.clip(alpha_ref, *alpha_bounds))
    t_ref = n1 / sr
    modes = []
    n_pairs = 0
    w = _bh(lw)
    kk = np.arange(lw) - (lw - 1) / 2.0
    for fc in bands:
        cen, z = baseband(x, sr, fc, lw, hop, n0, n1)
        if len(z) < 6:
            continue
        tz = cen / sr
        pair = beating_pair(z, tz, alpha_ref, 0.5 * eff_delta)
        if pair is not None:
            for al, nu, cj in pair:
                g = (w * np.exp((-al + 2j * np.pi * nu) * kk / sr)).sum() / w.sum()
                a_ref = 2 * (cj / g) * np.exp((-al + 2j * np.pi * nu) * (t_ref - tz[0])) * np.exp(2j * np.pi * fc * t_ref)
                modes.append([fc + nu, al, np.abs(a_ref), np.angle(a_ref)])
            n_pairs += 1
            continue
        n_late = int(np.clip(len(z) // 3, 4, 24))
        wgt = np.abs(z[-n_late:]) + 1e-15
        ph = np.unwrap(np.angle(z[-n_late:]))
        nu = float(np.polyfit(tz[-n_late:], ph, 1, w=wgt)[0] / (2 * np.pi))
        nu = float(np.clip(nu, -0.5 * eff_delta, 0.5 * eff_delta))
        alpha = float(np.clip(-_line(tz, np.log(np.abs(z) + 1e-15))[1], 0.5 * alpha_ref, 3.0 * alpha_ref))
        # level and phase at the last window centre (mean of the last three frames, rotated to that centre); a
        # band that beats may stand in a null there, or on a crest: its level is taken half-way (in dB) to the
        # line through its log magnitude, so a tail never stays down in a null for good
        last = z[-3:] * np.exp(2j * np.pi * nu * (tz[-1] - tz[-3:]))
        zl = last.mean()
        a_l, b_l = _line(tz, np.log(np.abs(z) + 1e-15))
        trend = np.exp(a_l + b_l * tz[-1])
        zl = zl * np.sqrt(np.clip(trend / (abs(zl) + 1e-15), 0.1, 10.0))
        # the window's response to a partial nu away from the band's centre (it would be read too low)
        zl = zl / max(float((w * np.cos(2 * np.pi * nu * kk / sr)).sum() / w.sum()), 0.05)
        a_ref = 2 * zl * np.exp(2j * np.pi * fc * tz[-1]) * np.exp((-alpha + 2j * np.pi * (fc + nu)) * (t_ref - tz[-1]))
        modes.append([fc + nu, alpha, np.abs(a_ref), np.angle(a_ref)])
    if not modes:
        return {"kind": "modes", "modes": np.zeros((0, 4)), "alpha_ref": alpha_ref, "bands": 0, "pairs": 0}
    m = np.array(modes)
    m = m[m[:, 2] > m[:, 2].max() * 10 ** (-70 / 20)]       # what matters at the cut
    return {"kind": "modes", "modes": m, "alpha_ref": alpha_ref, "bands": len(bands), "pairs": n_pairs}


def synth_modes(spec: dict, sr: int, n: int, start: int = 0) -> np.ndarray:
    t = (start + np.arange(n)) / sr
    y = np.zeros(n)
    for f, alpha, a, ph in spec["modes"]:
        if f < 0.49 * sr:
            y += a * np.exp(-alpha * t) * np.cos(2 * np.pi * f * t + ph)
    return y


def modes_tail_seconds(spec: dict, drop_db: float, cap: float = 40.0) -> float:
    m = spec["modes"]
    if len(m) == 0:
        return 0.0
    a0 = float(np.sqrt(np.sum(m[:, 2] ** 2)))
    for t in np.arange(0.1, cap, 0.1):
        if np.sqrt(np.sum((m[:, 2] * np.exp(-m[:, 1] * t)) ** 2)) < a0 * 10 ** (-drop_db / 20):
            return float(t)
    return cap


# ------------------------------------------------------------------------------------------ extend, hold-out
def extend(x: np.ndarray, sr: int, f0: float, max_len: float, kind: str,
           alpha_bounds: tuple[float, float] | None = None,
           fit_span: float = 4.0, xfade: float = 0.05, drop_db: float = 80.0) -> tuple[np.ndarray, dict]:
    """x (mono, cut while ringing) continued by its model ("reed" or "modes") up to max_len seconds, or until the
    tail is drop_db below the level at the cut. The last `xfade` seconds of the recording crossfade into the
    model; info["join_res_db"] says how well the model predicts those (dB relative to the recording there)."""
    x = np.asarray(x, dtype=np.float64)
    T = len(x) / sr
    if kind == "reed":
        spec = fit_reed(x, sr, f0, alpha_bounds=alpha_bounds)
        fn, extra = synth_reed, reed_tail_seconds(spec, drop_db)
        info = {"kind": kind, "cut_s": round(T, 3), "harmonics": int(len(spec["k"])), "fallback": spec["fallback"],
                "alpha_db_s": round(8.686 * spec["alpha"], 2), "fit_res_db": round(spec["fit_res_db"], 1),
                "f1_cents": round(float(1200 * np.log2(spec["f1"] / f0)), 2)}
    else:
        spec = fit_modes(x, sr, f0, max(min(0.1, 0.3 * T), T - fit_span), T, alpha_bounds=alpha_bounds)
        fn, extra = synth_modes, modes_tail_seconds(spec, drop_db)
        info = {"kind": kind, "cut_s": round(T, 3), "modes": int(len(spec["modes"])), "pairs": spec["pairs"],
                "alpha_db_s": round(8.686 * spec["alpha_ref"], 2)}
        if len(spec["modes"]) == 0:
            return x, info
        # the tail starts at the level the note had in its last second: the modes, run backwards over that
        # second, are scaled to the recording's level there (a second, so that a beat averages out; partials the
        # peak search missed would otherwise leave the tail several dB under the note)
        nb = int(min(1.0, 0.5 * T) * sr)
        back = synth_modes(spec, sr, nb, start=-nb)
        gain = float(np.clip(np.sqrt(np.mean(x[-nb:] ** 2) / (np.mean(back ** 2) + 1e-30)), 10 ** (-12 / 20), 10 ** (12 / 20)))
        spec["modes"][:, 2] *= gain
        info["level_match_db"] = round(20 * np.log10(gain), 1)
    n_extra = max(0, int(min(max_len - T, extra) * sr))
    if kind != "reed":
        xfade = 3.0 * xfade                       # strings: the model's level may differ, a slower hand-over
    nx = min(int(xfade * sr), len(x) // 4)
    model = fn(spec, sr, nx + n_extra, start=-nx)
    y = np.concatenate([x, np.zeros(n_extra)])
    r = 0.5 - 0.5 * np.cos(np.pi * (np.arange(nx) + 0.5) / nx)
    err = x[len(x) - nx:] - model[:nx]
    info["join_res_db"] = round(float(10 * np.log10(np.sum(err ** 2) / (np.sum(x[len(x) - nx:] ** 2) + 1e-30) + 1e-30)), 1)
    y[len(x) - nx: len(x)] = x[len(x) - nx:] * (1 - r) + model[:nx] * r
    y[len(x):] = model[nx:]
    info["tail_s"] = round(n_extra / sr, 2)
    return y, info


def _levels(x: np.ndarray, sr: int, t0: float, t1: float, win: float = 0.2) -> np.ndarray:
    n = int(win * sr)
    ts = np.arange(t0, t1 - win + 1e-9, win / 2)
    return np.array([10 * np.log10(np.mean(x[int(t * sr): int(t * sr) + n] ** 2) + 1e-30) for t in ts])


def holdout(x: np.ndarray, sr: int, f0: float, kind: str, share: float = 0.55, **kw) -> dict | None:
    """Cut x at `share` of its length, continue it, and compare the continuation with the real remainder:
    level error (dB, 200 ms windows) at the end and at its worst, the same for everything above 2.5 f0
    (the colour, while it is within 40 dB of the note), and the waveform error of the first 100 ms."""
    from scipy.signal import butter, sosfiltfilt
    x = np.asarray(x, dtype=np.float64)
    T = len(x) / sr
    tc = share * T
    if T - tc < 0.3 or tc < 0.25:
        return None
    nc = int(tc * sr)
    y, info = extend(x[:nc], sr, f0, max_len=T, kind=kind, drop_db=300.0, **kw)
    if len(y) < len(x):
        y = np.concatenate([y, np.zeros(len(x) - len(y))])
    y = y[:len(x)]
    a, b = _levels(x, sr, tc, T), _levels(y, sr, tc, T)
    out = {"cut_s": round(tc, 2), "ahead_s": round(T - tc, 2), "level_err_end_db": round(float(b[-1] - a[-1]), 2),
           "level_err_max_db": round(float(np.max(np.abs(b - a))), 2), "join_res_db": info.get("join_res_db"),
           "drop_true_db": round(float(a[0] - a[-1]), 1)}
    fh = 2.5 * f0
    if fh < 0.4 * sr:
        sos = butter(4, fh, "high", fs=sr, output="sos")
        a2, b2 = _levels(sosfiltfilt(sos, x), sr, tc, T), _levels(sosfiltfilt(sos, y), sr, tc, T)
        ok = a2 > a - 40.0
        if ok.any():
            out["colour_err_end_db"] = round(float((b2 - a2)[ok][-1]), 2)
            out["colour_err_max_db"] = round(float(np.max(np.abs(b2 - a2)[ok])), 2)
    n1 = int(0.1 * sr)
    e = x[nc: nc + n1] - y[nc: nc + n1]
    out["wave_err_100ms_db"] = round(float(10 * np.log10(np.sum(e ** 2) / (np.sum(x[nc: nc + n1] ** 2) + 1e-30) + 1e-30)), 1)
    return out
