"""synth_dsp.py - sample-level DSP of the GRAVELUCK synth layer (procedural, our own code).

Everything that runs per sample is compiled with numba (cache=True: compiled once, then loaded from
__pycache__). Design rule for the whole folder: NO stage may create a partial above Nyquist.

  * Oscillators are mip-mapped band-limited wavetables. A table is built per (shape, semitone bucket) from
    its Fourier series by inverse FFT, keeping only partials below F_LIMIT (19.5 kHz, well under the 24 kHz
    Nyquist) with a raised-cosine taper from F_TAPER. Each note picks the table for the highest frequency it
    will reach (pitch + detune + drift + bend), so no partial of any note can fold back. Table reads use
    linear interpolation on 8192 points: the interpolation images sit > 100 dB below the fundamental.
  * The sub and the arp "shimmer" are additive sines at integer multiples of the note frequency, each
    dropped if it would pass F_LIMIT.
  * Filters are linear zero-delay-feedback state-variable filters (TPT/Simper form). A linear filter,
    even modulated, cannot create aliasing; there is no saturation anywhere, so nothing needs oversampling.
  * The safety limiter is a slowly varying gain (lookahead, >= 6 ms smoothed transitions), i.e. gentle
    amplitude modulation, not waveshaping.
"""
from __future__ import annotations

import math
from functools import lru_cache

import numpy as np
from numba import njit

SR = 48000
TABLE_N = 8192
F_LIMIT = 19500.0          # no oscillator partial at or above this frequency
F_TAPER = 14000.0          # partials above this fade out (raised cosine) toward F_LIMIT
_MIDI0_HZ = 8.175798915643707


# ------------------------------------------------------------------------------------- wavetables
def bucket_hz(f_max: float) -> float:
    """Smallest semitone-grid frequency >= f_max (so a table built for it is safe for f_max)."""
    b = math.ceil(12.0 * math.log2(max(float(f_max), 1.0) / _MIDI0_HZ) - 1e-9)
    return _MIDI0_HZ * 2.0 ** (b / 12.0)


@lru_cache(maxsize=1024)
def _table(shape: str, f_bucket: float) -> np.ndarray:
    K = int(F_LIMIT // f_bucket)
    K = max(1, min(K, TABLE_N // 2 - 1))
    k = np.arange(1, K + 1, dtype=np.float64)
    fk = k * f_bucket
    if shape == "saw":
        a = 2.0 / (np.pi * k)
    elif shape == "square":
        a = np.where(k % 2 == 1, 4.0 / (np.pi * k), 0.0)
    elif shape == "tri":
        a = np.where(k % 2 == 1, 8.0 / (np.pi ** 2 * k ** 2) * (-1.0) ** ((k - 1) // 2), 0.0)
    else:
        raise ValueError(shape)
    x = np.clip((fk - F_TAPER) / (F_LIMIT - F_TAPER), 0.0, 1.0)
    a = a * (0.5 + 0.5 * np.cos(np.pi * x))
    a[fk >= F_LIMIT] = 0.0
    X = np.zeros(TABLE_N // 2 + 1, dtype=np.complex128)
    X[1:K + 1] = -1j * a * (TABLE_N / 2.0)
    tab = np.fft.irfft(X, TABLE_N)
    return np.ascontiguousarray(np.concatenate([tab, tab[:1]]))


def table_for(shape: str, f_max: float) -> np.ndarray:
    """Band-limited single-cycle table (TABLE_N + 1 guard point) safe for frequencies up to f_max."""
    return _table(shape, bucket_hz(f_max))


def table_partials(shape: str, f_max: float) -> int:
    return int(F_LIMIT // bucket_hz(f_max))


# ------------------------------------------------------------------------------------- oscillators
@njit(cache=True, fastmath=True)
def osc_table(table, freq, phase0, sr):
    """Read a single-cycle table at per-sample frequency `freq` (Hz), starting at phase0 (cycles)."""
    N = table.shape[0] - 1
    n = freq.shape[0]
    out = np.empty(n)
    ph = phase0 - math.floor(phase0)
    inv = 1.0 / sr
    for i in range(n):
        x = ph * N
        j = int(x)
        fr = x - j
        if j >= N:
            j = N - 1
            fr = 1.0
        out[i] = table[j] + (table[j + 1] - table[j]) * fr
        ph += freq[i] * inv
        if ph >= 1.0:
            ph -= 1.0
    return out


@njit(cache=True, fastmath=True)
def osc_sub(freq, h2, h3, phase0, sr):
    """Sine + controlled 2nd and 3rd harmonic (amplitudes per sample), phase-locked to one accumulator."""
    n = freq.shape[0]
    out = np.empty(n)
    ph = phase0 - math.floor(phase0)
    tp = 2.0 * math.pi
    inv = 1.0 / sr
    for i in range(n):
        th = tp * ph
        out[i] = math.sin(th) + h2[i] * math.sin(2.0 * th) + h3[i] * math.sin(3.0 * th)
        ph += freq[i] * inv
        if ph >= 1.0:
            ph -= 1.0
    return out


@njit(cache=True, fastmath=True)
def shimmer(freq, ratios, amps, taus, phases, side_w, sr):
    """Additive harmonic partials (integer `ratios` of the note frequency), each decaying exponentially
    with its own time constant. Returns (mid, side): side is the quadrature (90 deg) copy scaled by side_w,
    so L = mid + side, R = mid - side widens the image while L + R = 2 mid exactly (mono-safe)."""
    n = freq.shape[0]
    m = ratios.shape[0]
    mid = np.zeros(n)
    side = np.zeros(n)
    cur = amps.copy()
    dec = np.empty(m)
    for j in range(m):
        dec[j] = math.exp(-1.0 / (taus[j] * sr))
    ph = 0.0
    tp = 2.0 * math.pi
    inv = 1.0 / sr
    for i in range(n):
        accm = 0.0
        accs = 0.0
        for j in range(m):
            th = tp * (ratios[j] * ph + phases[j])
            accm += cur[j] * math.sin(th)
            accs += cur[j] * math.cos(th)
            cur[j] *= dec[j]
        mid[i] = accm
        side[i] = accs * side_w
        ph += freq[i] * inv
        if ph >= 1.0:
            ph -= 1.0
    return mid, side


# ------------------------------------------------------------------------------------- filters
@njit(cache=True, fastmath=True)
def svf_lp4_stereo(xl, xr, fc, q1, q2, sr):
    """Two cascaded zero-delay-feedback state-variable low-passes (24 dB/oct) on L and R with shared,
    per-sample cutoff `fc` (Hz). Stage 1 is resonant (q1), stage 2 is not (q2 ~ 0.7). Linear."""
    n = xl.shape[0]
    yl = np.empty(n)
    yr = np.empty(n)
    k1 = 1.0 / q1
    k2 = 1.0 / q2
    s1l = 0.0; s2l = 0.0; s3l = 0.0; s4l = 0.0
    s1r = 0.0; s2r = 0.0; s3r = 0.0; s4r = 0.0
    fmax = 0.40 * sr
    for i in range(n):
        f = fc[i]
        if f > fmax:
            f = fmax
        if f < 5.0:
            f = 5.0
        g = math.tan(math.pi * f / sr)
        a1 = 1.0 / (1.0 + g * (g + k1)); a2 = g * a1; a3 = g * a2
        b1 = 1.0 / (1.0 + g * (g + k2)); b2 = g * b1; b3 = g * b2
        # left
        v3 = xl[i] - s2l
        v1 = a1 * s1l + a2 * v3
        v2 = s2l + a2 * s1l + a3 * v3
        s1l = 2.0 * v1 - s1l
        s2l = 2.0 * v2 - s2l
        w3 = v2 - s4l
        w1 = b1 * s3l + b2 * w3
        w2 = s4l + b2 * s3l + b3 * w3
        s3l = 2.0 * w1 - s3l
        s4l = 2.0 * w2 - s4l
        yl[i] = w2
        # right
        v3 = xr[i] - s2r
        v1 = a1 * s1r + a2 * v3
        v2 = s2r + a2 * s1r + a3 * v3
        s1r = 2.0 * v1 - s1r
        s2r = 2.0 * v2 - s2r
        w3 = v2 - s4r
        w1 = b1 * s3r + b2 * w3
        w2 = s4r + b2 * s3r + b3 * w3
        s3r = 2.0 * w1 - s3r
        s4r = 2.0 * w2 - s4r
        yr[i] = w2
    return yl, yr


@njit(cache=True, fastmath=True)
def pad_voice(tab, freqs_c, amps, wl, phases, sq, morph_c, pairw_c, fc_c, gain_c, q1, q2, hop, n, sr):
    """One pad voice in a single pass. Control-rate inputs (one value every `hop` samples, linearly
    interpolated per sample): freqs_c (k, nc) oscillator frequencies, morph_c (nc) 0..1 crossfade of
    oscillator 0 from saw to a half-level square (same odd harmonics, no even ones: "hollow"; the
    fundamental and every odd partial keep their level), pairw_c (nc) extra gain of oscillators 1..k-1
    (the detuned ones), fc_c (nc) cutoff, gain_c (nc) amplitude.
    amps/wl/phases: per-oscillator level, share in the LEFT channel, start phase. Two-stage SVF low-pass
    per channel. Returns (left, right)."""
    k = freqs_c.shape[0]
    N = tab.shape[0] - 1
    yl = np.empty(n)
    yr = np.empty(n)
    ph = np.empty(k)
    for j in range(k):
        ph[j] = phases[j] - math.floor(phases[j])
    phs = ph[0]
    k1 = 1.0 / q1
    k2 = 1.0 / q2
    s1l = 0.0; s2l = 0.0; s3l = 0.0; s4l = 0.0
    s1r = 0.0; s2r = 0.0; s3r = 0.0; s4r = 0.0
    inv = 1.0 / sr
    fmax = 0.40 * sr
    for i in range(n):
        ci = i // hop
        fr = (i - ci * hop) / hop
        xl = 0.0
        xr = 0.0
        mo = morph_c[ci] + (morph_c[ci + 1] - morph_c[ci]) * fr
        pw = pairw_c[ci] + (pairw_c[ci + 1] - pairw_c[ci]) * fr
        for j in range(k):
            x = ph[j] * N
            jj = int(x)
            fx = x - jj
            if jj >= N:
                jj = N - 1
                fx = 1.0
            v = (tab[jj] + (tab[jj + 1] - tab[jj]) * fx) * amps[j]
            if j == 0:
                v *= 1.0 - mo
            else:
                v *= pw
            xl += 2.0 * wl[j] * v
            xr += 2.0 * (1.0 - wl[j]) * v
            f = freqs_c[j, ci] + (freqs_c[j, ci + 1] - freqs_c[j, ci]) * fr
            ph[j] += f * inv
            if ph[j] >= 1.0:
                ph[j] -= 1.0
        # hollow square, centred
        x = phs * N
        jj = int(x)
        fx = x - jj
        if jj >= N:
            jj = N - 1
            fx = 1.0
        v = (sq[jj] + (sq[jj + 1] - sq[jj]) * fx) * (0.5 * amps[0] * mo)
        xl += v
        xr += v
        f = freqs_c[0, ci] + (freqs_c[0, ci + 1] - freqs_c[0, ci]) * fr
        phs += f * inv
        if phs >= 1.0:
            phs -= 1.0
        # filter
        fc = fc_c[ci] + (fc_c[ci + 1] - fc_c[ci]) * fr
        if fc > fmax:
            fc = fmax
        if fc < 5.0:
            fc = 5.0
        g = math.tan(math.pi * fc * inv)
        a1 = 1.0 / (1.0 + g * (g + k1)); a2 = g * a1; a3 = g * a2
        b1 = 1.0 / (1.0 + g * (g + k2)); b2 = g * b1; b3 = g * b2
        v3 = xl - s2l
        v1 = a1 * s1l + a2 * v3
        v2 = s2l + a2 * s1l + a3 * v3
        s1l = 2.0 * v1 - s1l
        s2l = 2.0 * v2 - s2l
        w3 = v2 - s4l
        w1 = b1 * s3l + b2 * w3
        w2 = s4l + b2 * s3l + b3 * w3
        s3l = 2.0 * w1 - s3l
        s4l = 2.0 * w2 - s4l
        outl = w2
        v3 = xr - s2r
        v1 = a1 * s1r + a2 * v3
        v2 = s2r + a2 * s1r + a3 * v3
        s1r = 2.0 * v1 - s1r
        s2r = 2.0 * v2 - s2r
        w3 = v2 - s4r
        w1 = b1 * s3r + b2 * w3
        w2 = s4r + b2 * s3r + b3 * w3
        s3r = 2.0 * w1 - s3r
        s4r = 2.0 * w2 - s4r
        gg = gain_c[ci] + (gain_c[ci + 1] - gain_c[ci]) * fr
        yl[i] = outl * gg
        yr[i] = w2 * gg
    return yl, yr


# ------------------------------------------------------------------------------------- envelopes
def coef(tau_s: float, sr: int = SR) -> float:
    """One-pole smoothing coefficient for time constant tau_s (seconds)."""
    return 1.0 - math.exp(-1.0 / max(tau_s * sr, 1e-9))


@njit(cache=True)
def smooth2(target, c_att, c_rel, y0):
    """Two cascaded asymmetric one-pole smoothers (attack coefficient when rising, release when falling).
    The output has a continuous first derivative: steps in `target` become soft S-curves (no clicks)."""
    n = target.shape[0]
    out = np.empty(n)
    y1 = y0
    y2 = y0
    for i in range(n):
        x = target[i]
        c = c_att if x > y1 else c_rel
        y1 += c * (x - y1)
        c = c_att if y1 > y2 else c_rel
        y2 += c * (y1 - y2)
        out[i] = y2
    return out


@njit(cache=True)
def smooth1(x, c, y0):
    n = x.shape[0]
    out = np.empty(n)
    y = y0
    for i in range(n):
        y += c * (x[i] - y)
        out[i] = y
    return out


# ------------------------------------------------------------------------------------- stereo
def ms_widen(x: np.ndarray, taps: list[tuple[float, float]], amount: float = 1.0, hp_hz: float = 200.0,
             wobble: tuple[float, float] | None = None) -> np.ndarray:
    """Mono-compatible widener on the instrument bus. mid = (L+R)/2 is left untouched; a decorrelated
    copy of the mid (integer-sample delay taps (delay_s, gain), high-passed at hp_hz so the low end stays
    centred) is ADDED to the side. L = mid + side, R = mid - side, so (L+R)/2 is bit-for-bit the
    un-widened mono signal: nothing can cancel in a mono fold-down. Each partial is panned by its phase
    against the taps (a comb of left/right positions across the spectrum). wobble = (rate_hz, depth)
    slowly cross-fades the tap gains (the image drifts; amplitude only, so no pitch change)."""
    from scipy import signal as _sg
    if amount <= 0 or not taps:
        return x
    m = 0.5 * (x[:, 0] + x[:, 1])
    s = 0.5 * (x[:, 0] - x[:, 1])
    n = len(m)
    add = np.zeros(n)
    t = np.arange(n) / SR if wobble else None
    for k, (d, g) in enumerate(taps):
        di = int(round(d * SR))
        if di >= n:
            continue
        gg = g * amount
        if wobble:
            gg = gg * (1.0 + wobble[1] * np.sin(2 * np.pi * wobble[0] * t + 1.7 * k))[di:]
        add[di:] += gg * m[: n - di]
    sos = _sg.butter(2, hp_hz, "high", fs=SR, output="sos")
    s = s + _sg.sosfilt(sos, add)
    return np.stack([m + s, m - s], axis=1)


# ------------------------------------------------------------------------------------- safety limiter
@njit(cache=True)
def _limiter_gain(peak, thr, look, rel_c):
    n = peak.shape[0]
    W = 2 * look - 1
    g1 = np.ones(n)
    hit = False
    for i in range(n):
        if peak[i] > thr:
            hit = True
            r = thr / peak[i]
            j0 = i - W + 1
            if j0 < 0:
                j0 = 0
            for j in range(j0, i + 1):
                if r < g1[j]:
                    g1[j] = r
    if not hit:
        return g1
    g2 = np.empty(n)
    prev = 1.0
    for i in range(n):
        v = prev + rel_c * (1.0 - prev)
        if g1[i] < v:
            v = g1[i]
        g2[i] = v
        prev = v
    # two causal boxcars of length `look`; together they only see g2 inside the lookahead window,
    # so the smoothed gain is still <= the gain each peak requires
    for _ in range(2):
        g3 = np.empty(n)
        acc = 0.0
        first = g2[0]
        for i in range(n):
            acc += g2[i]
            if i >= look:
                acc -= g2[i - look]
                g3[i] = acc / look
            else:
                g3[i] = (acc + first * (look - 1 - i)) / look
        g2 = g3
    return g2


def safety_limit(x: np.ndarray, thr_db: float = -2.0, look_s: float = 0.003, release_s: float = 0.12):
    """Transparent lookahead peak limiter for the instrument bus. Untouched (bit-exact) unless a sample
    exceeds thr_db. Returns (audio, max gain reduction dB)."""
    thr = 10 ** (thr_db / 20)
    peak = np.max(np.abs(x), axis=1) if x.ndim == 2 else np.abs(x)
    if peak.max() <= thr:
        return x, 0.0
    g = _limiter_gain(np.ascontiguousarray(peak, dtype=np.float64), thr, max(2, int(look_s * SR)), coef(release_s))
    gr = float(-20 * np.log10(max(g.min(), 1e-9)))
    return (x * g[:, None] if x.ndim == 2 else x * g), gr
