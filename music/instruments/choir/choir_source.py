"""Band-limited glottal source for the procedural choir.

The glottal flow derivative (which already includes lip radiation) follows the Liljencrants-Fant (LF)
model, parameterised by Fant's single shape parameter Rd (Fant 1995, "The LF-model revisited"):
Rd ~0.3-0.7 = firm / pressed (loud, flat spectrum), ~1.0 = modal, ~2.5 = soft / breathy (steep spectrum,
strong first harmonic). One period is computed analytically at high resolution, its Fourier series is
taken, and wavetables are built from the first K harmonics only, with K chosen per "mip level" so that no
harmonic can ever exceed F_LIM * sqrt(2) (< Nyquist): the source is band-limited by construction, no
aliasing at any pitch, vibrato or glide.

tables[d, j, :]  one period (TABLE_LEN points) for Rd level d (pp .. ff) and mip level j
                 (mip j is used for f0 in [MIP_BASE * 2^(j/2), MIP_BASE * 2^((j+1)/2)], cross-faded).
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np
from scipy.optimize import brentq

TABLE_LEN = 4096
MIP_BASE = 60.0              # Hz, f0 at mip level 0
MIP_PER_OCT = 2              # half-octave mip levels
N_MIP = 12                   # 60 Hz .. 60 * 2^5.5 = 2715 Hz
F_LIM = 13000.0              # top harmonic of a mip level at its base f0 (max ever: 18.4 kHz)
RD_LEVELS = (2.3, 1.5, 1.0, 0.6)    # pp (breathy) .. p .. mf .. ff (firm)


def lf_params(rd: float) -> tuple[float, float, float]:
    """Rd -> (tp, te, ta) in units of the period T0 (Fant 1995 regression)."""
    rap = (-1.0 + 4.8 * rd) / 100.0
    rkp = (22.4 + 11.8 * rd) / 100.0
    rgp = 0.25 * rkp / (0.11 * rd / (0.5 + 1.2 * rkp) - rap)
    tp = 1.0 / (2.0 * rgp)
    te = tp * (1.0 + rkp)
    return tp, te, rap


def lf_period(rd: float, m: int = 32768) -> np.ndarray:
    """One period of the LF glottal flow derivative, m samples, normalised so that Ee (the excitation
    peak, the negative spike at glottal closure) = 1."""
    tp, te, ta = lf_params(rd)
    tc = 1.0
    d = tc - te
    eps = 1.0 / ta
    for _ in range(200):                     # eps * ta = 1 - exp(-eps (tc - te)), non-trivial root
        eps = (1.0 - np.exp(-eps * d)) / ta
    wg = np.pi / tp

    def area(alpha):
        a_open = (np.exp(alpha * te) * (alpha * np.sin(wg * te) - wg * np.cos(wg * te)) + wg) / (alpha ** 2 + wg ** 2)
        ee = -np.exp(alpha * te) * np.sin(wg * te)
        a_ret = -(ee / (eps * ta)) * ((1.0 - np.exp(-eps * d)) / eps - d * np.exp(-eps * d))
        return a_open + a_ret

    grid = np.linspace(-20.0, 60.0, 801)
    vals = np.array([area(a) for a in grid])
    k = np.nonzero(np.sign(vals[:-1]) != np.sign(vals[1:]))[0]
    if not len(k):
        raise ValueError(f"LF: no zero-flow alpha for Rd={rd}")
    alpha = brentq(area, grid[k[0]], grid[k[0] + 1], xtol=1e-12)
    t = np.arange(m) / m
    ee = -np.exp(alpha * te) * np.sin(wg * te)
    e = np.where(t <= te, np.exp(alpha * t) * np.sin(wg * t),
                 -(ee / (eps * ta)) * (np.exp(-eps * (t - te)) - np.exp(-eps * d)))
    return e / ee


@lru_cache(maxsize=4)
def build_tables(table_len: int = TABLE_LEN) -> np.ndarray:
    """(len(RD_LEVELS), N_MIP, table_len) float64 band-limited one-period tables. Every Rd level is scaled
    to the same RMS (on mip 0) so that level and timbre are controlled separately."""
    kmax = int(F_LIM / MIP_BASE) + 2
    tabs = np.zeros((len(RD_LEVELS), N_MIP, table_len))
    # one common phase spectrum (the modal Rd = 1.0 pulse) for every Rd level: the dynamic cross-fade
    # between two levels then interpolates harmonic MAGNITUDES only. With each level's own LF phases,
    # harmonics of neighbouring levels partly cancel in the cross-fade (measured: holes of 5-10 dB that
    # made loudness jump non-monotonically with velocity).
    ref = np.fft.rfft(lf_period(1.0))[1:kmax + 1]
    phase = ref / np.maximum(np.abs(ref), 1e-30)
    for di, rd in enumerate(RD_LEVELS):
        e = lf_period(rd)
        c = np.abs(np.fft.rfft(e) / len(e))[1:kmax + 1] * phase
        for j in range(N_MIP):
            fj = MIP_BASE * 2.0 ** (j / MIP_PER_OCT)
            K = min(int(F_LIM / fj), table_len // 2 - 1, kmax)
            k = np.arange(1, K + 1)
            # gentle taper over the top third of the kept harmonics: harmonics fade in/out smoothly when the
            # mip cross-fade moves, instead of appearing as a brick wall
            taper = np.clip((K + 0.5 - k) / (K / 3.0), 0.0, 1.0)
            taper = 0.5 - 0.5 * np.cos(np.pi * taper)
            spec = np.zeros(table_len // 2 + 1, dtype=complex)
            spec[1:K + 1] = c[:K] * taper
            tabs[di, j] = np.fft.irfft(spec, table_len) * table_len
        tabs[di] /= np.sqrt(np.mean(tabs[di, 0] ** 2))
    return tabs


def noise_mod_table(n: int = 256) -> np.ndarray:
    """Pitch-synchronous modulation of the aspiration noise: turbulence is strongest while the glottis is
    open (around maximum flow, phase ~0.45 of the LF period) and weak while it is closed."""
    ph = (np.arange(n) + 0.5) / n
    bump = 0.5 + 0.5 * np.cos(2 * np.pi * (ph - 0.45))
    return 0.25 + 0.75 * bump ** 1.5


def source_spectrum_db(rd: float, kmax: int = 40) -> np.ndarray:
    """Harmonic levels (dB re harmonic 1) of the LF derivative, for analysis / README."""
    e = lf_period(rd)
    c = np.abs(np.fft.rfft(e))[1:kmax + 1]
    return 20 * np.log10(c / c[0])
