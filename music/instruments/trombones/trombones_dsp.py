"""DSP pieces of the trombone section (our own code):

  extend_loop      sustain extension with a phase-coherent crossfade loop (loop points from calibration.json)
  tilt_shelf       time-varying first-order high shelf (dynamic-tracking brightness between and beyond layers)
  steepen          band-limited "nonlinear wave steepening" brightener for ff (brassiness / snarl)
  low_shelf        static RBJ low shelf (bass-trombone colour)
  phase_rotate     allpass dispersion (crest-factor control, magnitude untouched)
"""
from __future__ import annotations

import numpy as np
from scipy import signal

SR = 48000


def extend_loop(x: np.ndarray, need: int, a: int, b: int, xf: int, trend_db_s: float = 0.0) -> np.ndarray:
    """x (n, 2) -> at least `need` samples by repeating x[a:b]. The seam b -> a is a crossfade of
    x[b-xf:b] (fading out) with x[a-xf:a] (fading in): b was chosen by calibration so that these two
    windows are maximally correlated, so the crossfade adds coherently (equal-gain raised cosine).
    trend_db_s is the recording's level trend across the loop (calibration): every repeated copy is
    multiplied by the inverse ramp, so it plays at the level the recording had at b - flat instead of a
    sawtooth that jumps back up at every seam."""
    if len(x) >= need:
        return x
    a = int(a); b = int(min(b, len(x))); xf = int(max(32, min(xf, (b - a) // 3, a)))
    if b - a < 4 * xf:
        pad = np.zeros((need - len(x), x.shape[1]), dtype=np.float32)
        return np.concatenate([x, pad])
    pos = np.arange(a - xf, b) / SR
    g = 10.0 ** (trend_db_s * (b / SR - pos) / 20.0)          # 1 at b, compensates the trend before it
    xs = x[a - xf:b].astype(np.float64) * g[:, None]
    r = 0.5 - 0.5 * np.cos(np.pi * (np.arange(xf) + 0.5) / xf)
    seam = (x[b - xf:b] * (1.0 - r)[:, None] + xs[:xf] * r[:, None]).astype(np.float32)
    body = xs[xf:xf + (b - xf - a)].astype(np.float32)          # = corrected x[a:b-xf]
    parts = [x[:b - xf], seam]
    total = b
    while total < need:
        parts.append(body)
        parts.append(seam)
        total += len(body) + xf
    return np.concatenate(parts)


def one_pole_lp(x: np.ndarray, fc: float) -> np.ndarray:
    a = np.exp(-2 * np.pi * fc / SR)
    return signal.lfilter([1 - a], [1, -a], x, axis=0)


def tilt_shelf(x: np.ndarray, gain_db: np.ndarray, fc: float = 1100.0) -> np.ndarray:
    """y = LP(x) + g(t) * (x - LP(x)): a first-order high shelf whose gain g(t) (dB, per sample) may vary
    smoothly in time. LP is a one-pole low-pass at fc; the split is exact (LP + HP = x), so g = 0 dB is
    the identity."""
    if np.max(np.abs(gain_db)) < 0.01:
        return x
    lp = one_pole_lp(x, fc)
    g = 10.0 ** (np.asarray(gain_db) / 20.0)
    return lp + (x - lp) * g[:, None]


_SOS_DRIVE = signal.butter(2, 2000, "low", fs=SR, output="sos")
_SOS_FIZZ = np.concatenate([signal.butter(2, 9500, "low", fs=SR, output="sos"),
                            signal.butter(2, 40, "high", fs=SR, output="sos")])
OS = 4


def steepen(x: np.ndarray, kappa: np.ndarray, ref_amp: float, max_slope: float = 0.75) -> np.ndarray:
    """Nonlinear steepening of a brass wave travelling down the bore (explicit Burgers/Fubini form):

        y(t) = x(t + beta(t) * u(t)),   u = mono(x) / ref_amp (low-passed at 4 kHz),
        beta = kappa / (2 pi * 1 kHz)   (kappa = 1: a unit 1 kHz sine is at the shock point)

    High-pressure parts arrive early, so the compression fronts steepen and harmonics grow with level
    and with frequency - the brassy 'cuivre' of ff. Output values are input values at warped times, so the
    process is bounded (no run-away gain). The warp is capped at max_slope (shock formation), evaluated on
    a 4x oversampled copy and decimated (no aliasing), and the added part is low-passed at 9.5 kHz (no
    fizz) and high-passed at 40 Hz (a warp shifts the waveform's mean: no DC, no rumble). Both channels
    share one warp, so the stereo image is untouched."""
    if np.max(kappa) < 1e-4:
        return x
    n = len(x)
    u = signal.sosfilt(_SOS_DRIVE, x.mean(axis=1) / ref_amp)
    shift = np.asarray(kappa) * (SR / (2 * np.pi * 1000.0)) * u          # samples
    ds = -np.diff(shift, prepend=shift[0])
    worst = float(np.percentile(ds, 99.9)) if n > 1000 else float(ds.max())
    if worst > max_slope:
        shift *= max_slope / worst
    xo = signal.resample_poly(x, OS, 1, axis=0)
    m = np.arange(len(xo))
    pos = m + OS * np.interp(m / OS, np.arange(n), shift)
    pos = np.clip(pos, 0, len(xo) - 1.000001)
    i0 = pos.astype(np.int64)
    fr = (pos - i0)[:, None]
    yo = xo[i0] * (1.0 - fr) + xo[i0 + 1] * fr
    y = signal.resample_poly(yo, 1, OS, axis=0)[:n]
    if len(y) < n:
        y = np.concatenate([y, np.zeros((n - len(y), x.shape[1]))])
    return x + signal.sosfilt(_SOS_FIZZ, y - x, axis=0)


_SOS_B_LO = signal.butter(2, 2500, "low", fs=SR, output="sos")
_SOS_B_HI = signal.butter(2, 9000, "low", fs=SR, output="sos")


def harmonic_mask(x: np.ndarray, f0: float, floor: float = 0.2, nfft: int = 4096) -> np.ndarray:
    """Keep the harmonics k*f0 of x (STFT, 85 ms Hann, 75 % overlap) and attenuate everything between
    them to `floor`: the pass zone is +-max(22 Hz, 4 % of f0) around each harmonic (a Hann main lobe),
    raised-cosine down to the floor by +-max(45 Hz, 12 %). Linear, no pitch tracking needed: a note's
    pitch is known (pitch + detune) and the recordings are pitch-flattened."""
    n = len(x)
    f, t, Z = signal.stft(x, SR, window="hann", nperseg=nfft, noverlap=nfft * 3 // 4, axis=0, boundary="zeros",
                          padded=True)
    k = np.round(f / f0)
    dist = np.abs(f - np.maximum(k, 1) * f0)
    w0, w1 = max(22.0, 0.04 * f0), max(45.0, 0.12 * f0)
    m = np.where(dist <= w0, 1.0, np.where(dist >= w1, 0.0, 0.5 + 0.5 * np.cos(np.pi * (dist - w0) / (w1 - w0))))
    m = floor + (1.0 - floor) * m
    Z = Z * m[:, None, None]
    _, y = signal.istft(Z, SR, window="hann", nperseg=nfft, noverlap=nfft * 3 // 4, time_axis=-1, freq_axis=0)
    y = y.T                                   # (channels, time) -> (time, channels)
    if len(y) < n:
        y = np.concatenate([y, np.zeros((n - len(y), y.shape[1]))])
    return y[:n]


_SOS_B_LO = signal.butter(2, 2500, "low", fs=SR, output="sos")
_SOS_B_HI = signal.butter(2, 9000, "low", fs=SR, output="sos")


def brass_band(x: np.ndarray, gain_db: np.ndarray, f0: float | None = None) -> np.ndarray:
    """Time-varying gain on the HARMONICS of the 2.5..9 kHz 'brass' band (where the ff trombone's shock
    harmonics live): y = x + (g(t) - 1) * H(LP9k(x) - LP2.5k(x)), H = harmonic_mask at f0. The breath
    noise between the harmonics, and everything above 9 kHz, keep their recorded level (no fizz, no hiss
    lift); only the partials grow, as they do in a real ff."""
    if np.max(np.abs(gain_db)) < 0.01:
        return x
    band = signal.sosfilt(_SOS_B_HI, x, axis=0) - signal.sosfilt(_SOS_B_LO, x, axis=0)
    if f0 is not None:
        band = harmonic_mask(band, f0, floor=0.0)
    g = 10.0 ** (np.asarray(gain_db) / 20.0) - 1.0
    return x + band * g[:, None]


def _kw_sos() -> np.ndarray:
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from core.dsp import biquad
    return np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0, SR), biquad("highpass", 38.0, 0.5, 0.0, SR)])


_SOS_K = _kw_sos()


def loudness_match(y: np.ndarray, x: np.ndarray, blk: int = 2400) -> np.ndarray:
    """Scale y so that its K-weighted (BS.1770) power follows x block by block (50 ms blocks, smoothed):
    the timbre processing (tilt, steepening, brass band) changes colour, not loudness; the dynamic level
    curve alone decides how loud a note is."""
    n = len(x)
    nb = max(1, n // blk)
    kx = signal.sosfilt(_SOS_K, x[: nb * blk], axis=0)
    ky = signal.sosfilt(_SOS_K, y[: nb * blk], axis=0)
    px = (kx ** 2).sum(axis=1).reshape(nb, blk).mean(axis=1)
    py = (ky ** 2).sum(axis=1).reshape(nb, blk).mean(axis=1)
    eps = 1e-4 * max(px.max(), 1e-20)
    g = np.sqrt((px + eps) / (py + eps))
    g = np.clip(g, 0.2, 5.0)
    for _ in range(2):
        g = np.convolve(np.pad(g, 1, mode="edge"), [0.25, 0.5, 0.25], mode="valid")
    gs = np.interp(np.arange(n), (np.arange(nb) + 0.5) * blk, g)
    return y * gs[:, None]


_EQ_CACHE: dict = {}


def envelope_eq(f0: float, env_a, env_b, frac: float, noise_db: float = -60.0, lift_db: float = 12.0,
                cut_db: float = 24.0):
    """Minimum-phase FIR moving recording A's harmonic envelope the fraction `frac` toward recording B's
    (dB of harmonic k re total, k = 1..K): gain at k*f0 = frac * (B_k - A_k), lightly smoothed above the
    8th harmonic (where harmonics are dense and individually noisy), never lifting a harmonic that is only
    noise in either recording (< noise_db re total), limited to +lift_db / -cut_db (cutting a bright
    recording is safe, lifting a dark one lifts its noise too). Between harmonics the gain is interpolated
    in log-frequency, above the last one held. Designed as a linear-phase FIR of the squared magnitude
    (2049 taps), then made minimum-phase (no pre-ringing on attacks)."""
    frac = round(frac * 40) / 40                                  # 2.5 % steps: cache hits, inaudible
    key = (round(f0, 1), tuple(env_a), tuple(env_b), frac)
    if key in _EQ_CACHE:
        return _EQ_CACHE[key]
    K = min(len(env_a), len(env_b))
    a, b = np.asarray(env_a[:K]), np.asarray(env_b[:K])
    g = round(frac, 2) * (b - a)
    g = np.where(np.minimum(a, b) < noise_db, np.minimum(g, 0.0), g)
    if K > 10:
        gs = np.convolve(np.pad(g, 1, mode="edge"), [0.25, 0.5, 0.25], mode="valid")
        g = np.where(np.arange(K) >= 8, gs, g)
    g = np.clip(g, -cut_db, lift_db)
    if np.max(np.abs(g)) < 0.1:
        _EQ_CACHE[key] = None
        return None
    fk = f0 * np.arange(1, K + 1)
    keep = fk < SR / 2 - 200
    fk, g = fk[keep], g[keep]
    grid = np.concatenate([[0.0], np.geomspace(20.0, SR / 2 - 1, 600), [SR / 2]])
    gd = np.interp(np.log(np.maximum(grid, 1.0)), np.log(fk), g)            # held beyond first/last harmonic
    h_lin = signal.firwin2(2049, grid, 10.0 ** (2.0 * gd / 20.0), fs=SR)
    h = signal.minimum_phase(h_lin, method="homomorphic", n_fft=32768)   # 20x faster than the default, same response
    if len(_EQ_CACHE) > 4096:
        _EQ_CACHE.clear()
    _EQ_CACHE[key] = h
    return h


def apply_fir(x: np.ndarray, h) -> np.ndarray:
    if h is None:
        return x
    return signal.oaconvolve(x, h[:, None], mode="full", axes=0)[: len(x)]


def low_shelf(x: np.ndarray, f0: float, gain_db: float, q: float = 0.7) -> np.ndarray:
    A = 10 ** (gain_db / 40.0)
    w0 = 2 * np.pi * f0 / SR
    cw, sw = np.cos(w0), np.sin(w0)
    alpha = sw / (2 * q)
    sq = 2 * np.sqrt(A) * alpha
    b = [A * ((A + 1) - (A - 1) * cw + sq), 2 * A * ((A - 1) - (A + 1) * cw), A * ((A + 1) - (A - 1) * cw - sq)]
    a = [(A + 1) + (A - 1) * cw + sq, -2 * ((A - 1) + (A + 1) * cw), (A + 1) + (A - 1) * cw - sq]
    return signal.lfilter(np.array(b) / a[0], np.array(a) / a[0], x, axis=0)


def _ap2(fc: float, q: float) -> np.ndarray:
    w0 = 2 * np.pi * fc / SR
    al = np.sin(w0) / (2 * q)
    cw = np.cos(w0)
    b = np.array([1 - al, -2 * cw, 1 + al])
    a = np.array([1 + al, -2 * cw, 1 - al])
    return np.concatenate([b / a[0], a / a[0]])[None, :]


_SOS_ROT = np.concatenate([_ap2(f, 0.7) for f in (100.0, 200.0, 400.0, 800.0, 1600.0)])


def phase_rotate(x: np.ndarray) -> np.ndarray:
    """Cascade of five 2nd-order allpasses (100..1600 Hz, Q 0.7): flat magnitude, a few ms of low-frequency
    group delay. Disperses the phase-aligned harmonics of pulse-like brass tones (what a broadcast 'phase
    rotator' does to voices), lowering the crest factor of low ff notes by 5-7 dB."""
    return signal.sosfilt(_SOS_ROT, x, axis=0)


def smoothstep(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)
