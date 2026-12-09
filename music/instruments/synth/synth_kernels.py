"""synth_kernels.py - sample-level kernels of the songwriter synths (synth_lead, synth_bass, synth_keys,
synth_strings). Procedural, our own code. synth_dsp.py (the dark layer's kernels) is not touched: these are
additions that follow the same rule, NO stage may create a partial above Nyquist.

  * mono_voice: one continuous monophonic voice for a whole line (lead, bass). Its oscillators read a STACK of
    band-limited tables (one per semitone, the partials of synth_dsp's tables) and cross-fade between the two
    tables that are safe for the frequency of the moment, so a glide or a vibrato never reads a table with a
    partial above 19.5 kHz and a low note is never dull because a high one follows. The tables of low notes are
    longer (up to 32768 points), so the images of the linear table read stay under -125 dB there too. A pulse
    is the difference of two saw reads (band-limited for every width). The filter is a LINEAR
    zero-delay-feedback four-pole ladder: a linear filter cannot fold anything back, even when its cutoff
    moves.
  * env_line: the attack/decay/sustain/release envelopes of such a line at control rate (one-pole stages that
    always continue from the level of the moment, so a re-struck note cannot click).
  * additive_voice: sine partials at whole multiples of one frequency with control-rate amplitudes. The FM
    sounds are rendered with it: fm_partials() gives the partial amplitudes of a two-operator FM pair
    (Jacobi-Anger: sin(c x + I sin(m x)) = sum J_n(I) sin((c + n m) x)), and the partials that would lie above
    19.5 kHz are left out. That is FM without its aliasing.
  * osc_voice: the polyphonic oscillator voice of synth_keys' pluck and of synth_strings: the structure of
    synth_dsp.pad_voice on one long table row.
"""
from __future__ import annotations

import math
from functools import lru_cache

import numpy as np
from numba import njit

import synth_dsp as D

SR = D.SR
TABLE_N = D.TABLE_N

# rows of the control array of mono_voice
(R_F1, R_F2, R_MIP1, R_MIP2, R_SPREAD, R_PW, R_SAW1, R_PUL1, R_TRI1, R_SAW2, R_PUL2, R_TRI2,
 R_G, R_K, R_AMP, R_FUND, R_SUBO) = range(17)
N_ROWS = 17


# ------------------------------------------------------------------------------------- table stacks
IMAGE_LIMIT = 5.6e-7       # -125 dB: the largest image a linearly interpolated table read may leave (see below)


def _row(shape: str, f_bucket: float) -> np.ndarray:
    """One band-limited cycle for frequencies up to f_bucket: the same partials as synth_dsp._table (none at
    or above 19.5 kHz, raised-cosine taper from 14 kHz), but as long as the read needs. Reading a table of N
    points with linear interpolation leaves images of partial k at about a_k (k / N)^2 of the fundamental;
    for a saw (a_k = 1/k) the highest partial K is the worst: K / N^2. N is the power of two that keeps it
    under IMAGE_LIMIT (4096 points for the top notes, 32768 around C1). Two guard points close the cycle."""
    K = max(1, int(D.F_LIMIT // f_bucket))
    k = np.arange(1, K + 1, dtype=np.float64)
    fk = k * f_bucket
    if shape == "saw":
        a = 2.0 / (np.pi * k)
        worst = K
    elif shape == "tri":
        a = np.where(k % 2 == 1, 8.0 / (np.pi ** 2 * k ** 2) * (-1.0) ** ((k - 1) // 2), 0.0)
        worst = 1.0
    else:
        raise ValueError(shape)
    a = a * partial_taper(fk)
    N = 4096
    while worst / (N * N) > IMAGE_LIMIT or N < 4 * (K + 1):
        N *= 2
    X = np.zeros(N // 2 + 1, dtype=np.complex128)
    X[1:K + 1] = -1j * a * (N / 2.0)
    tab = np.fft.irfft(X, N)
    return np.concatenate([tab, tab[:2]])


@lru_cache(maxsize=None)
def mip_stack(shape: str, semi_lo: int, semi_hi: int):
    """Band-limited tables for every semitone semi_lo..semi_hi (MIDI numbers), row i safe for every frequency
    up to that of semitone semi_lo + i. Returns (flat, offsets, sizes): row i is flat[offsets[i] :
    offsets[i] + sizes[i] + 2]."""
    rows = [_row(shape, D._MIDI0_HZ * 2.0 ** (s / 12.0)) for s in range(int(semi_lo), int(semi_hi) + 1)]
    sizes = np.array([len(r) - 2 for r in rows], dtype=np.int64)
    offs = np.concatenate([[0], np.cumsum(sizes + 2)[:-1]]).astype(np.int64)
    return np.ascontiguousarray(np.concatenate(rows)), offs, sizes


def partial_taper(f_hz: np.ndarray) -> np.ndarray:
    """Weight of a partial at f_hz: 1 below 14 kHz, raised cosine down to 0 at 19.5 kHz (as the tables)."""
    x = np.clip((np.asarray(f_hz, dtype=float) - D.F_TAPER) / (D.F_LIMIT - D.F_TAPER), 0.0, 1.0)
    return np.where(np.asarray(f_hz) >= D.F_LIMIT, 0.0, 0.5 + 0.5 * np.cos(np.pi * x))


# ------------------------------------------------------------------------------------- mono voice
@njit(cache=True, fastmath=True)
def _rd(flat, oa, na, ob, nb, x, ph):
    p = ph * na
    j = int(p)
    a = flat[oa + j] + (flat[oa + j + 1] - flat[oa + j]) * (p - j)
    p = ph * nb
    j = int(p)
    b = flat[ob + j] + (flat[ob + j + 1] - flat[ob + j]) * (p - j)
    return a + (b - a) * x


@njit(cache=True, fastmath=True)
def mono_voice(saw, saw_o, saw_n, tri, tri_o, tri_n, C, hop, n, rs_idx, rs_ph, comp, smooth_c, sr):
    """One monophonic voice for a whole line. C is (17, nc): one value every `hop` samples, linearly
    interpolated per sample:
      0 osc-1 frequency (Hz)          1 osc-2 centre frequency (Hz)
      2 osc-1 table position          3 osc-2 table position   (semitones above the first table of the stack)
      4 osc-2 half spread (relative frequency offset of its two mirrored copies)
      5 pulse width                   6,7,8 osc-1 saw, pulse, triangle level
      9,10,11 osc-2 saw, pulse, triangle level (each of the two copies)
      12 filter g = tan(pi fc / sr)   13 filter feedback k (0 .. <4)
      14 amplitude                    15 sine at the note's fundamental (bypasses the filter)
      16 sine one octave below (bypasses the filter)
    Oscillator 2 is a mirrored pair (centre frequency x (1 -+ spread)): it beats and thickens but its mean
    frequency is exactly its centre. rs_idx/rs_ph: sample indices (ascending) at which the four phase
    accumulators (osc 1, the two copies of osc 2, the octave-below sine) are set; the caller only does that in
    silence. The ladder input is scaled by (1 + comp * k) so resonance does not thin the tone.
    saw/tri: table stacks from mip_stack (flat, offsets, sizes). The amplitude is smoothed per sample by
    two cascaded one-poles (coefficient smooth_c): its slope is continuous, so the start of a release cannot
    tick. Returns mono (n,)."""
    top = saw_o.shape[0] - 1
    nc = C.shape[1]
    out = np.empty(n)
    ph1 = 0.0
    ph2a = 0.0
    ph2b = 0.0
    phs = 0.0
    s1 = 0.0
    s2 = 0.0
    s3 = 0.0
    s4 = 0.0
    amp = 0.0
    amp1 = 0.0
    inv = 1.0 / sr
    ihop = 1.0 / hop
    tp = 2.0 * math.pi
    nr = rs_idx.shape[0]
    r = 0
    cur = np.empty(N_ROWS)
    dlt = np.empty(N_ROWS)
    i = 0
    ci = 0
    while i < n:
        c1 = ci + 1
        if c1 >= nc:
            c1 = nc - 1
        for q in range(N_ROWS):
            cur[q] = C[q, ci]
            dlt[q] = (C[q, c1] - C[q, ci]) * ihop
        e = i + hop
        if e > n:
            e = n
        while i < e:
            if r < nr and rs_idx[r] == i:
                ph1 = rs_ph[r, 0]
                ph2a = rs_ph[r, 1]
                ph2b = rs_ph[r, 2]
                phs = rs_ph[r, 3]
                r += 1
            # ---- oscillator 1
            m = cur[2]
            if m < 0.0:
                m = 0.0
            ia = int(m) + 1
            x = m - int(m)
            if ia > top:
                ia = top
            ib = ia + 1
            if ib > top:
                ib = top
            pw = cur[5]
            v = 0.0
            a_s = cur[6]
            a_p = cur[7]
            a_t = cur[8]
            if a_s != 0.0 or a_p != 0.0:
                sv = _rd(saw, saw_o[ia], saw_n[ia], saw_o[ib], saw_n[ib], x, ph1)
                v += a_s * sv
                if a_p != 0.0:
                    p2 = ph1 + pw
                    if p2 >= 1.0:
                        p2 -= 1.0
                    v += a_p * (sv - _rd(saw, saw_o[ia], saw_n[ia], saw_o[ib], saw_n[ib], x, p2))
            if a_t != 0.0:
                v += a_t * _rd(tri, tri_o[ia], tri_n[ia], tri_o[ib], tri_n[ib], x, ph1)
            # ---- oscillator 2: two mirrored copies
            b_s = cur[9]
            b_p = cur[10]
            b_t = cur[11]
            if b_s != 0.0 or b_p != 0.0 or b_t != 0.0:
                m = cur[3]
                if m < 0.0:
                    m = 0.0
                ja = int(m) + 1
                y = m - int(m)
                if ja > top:
                    ja = top
                jb = ja + 1
                if jb > top:
                    jb = top
                if b_s != 0.0 or b_p != 0.0:
                    sa = _rd(saw, saw_o[ja], saw_n[ja], saw_o[jb], saw_n[jb], y, ph2a)
                    sb = _rd(saw, saw_o[ja], saw_n[ja], saw_o[jb], saw_n[jb], y, ph2b)
                    v += b_s * (sa + sb)
                    if b_p != 0.0:
                        p2 = ph2a + pw
                        if p2 >= 1.0:
                            p2 -= 1.0
                        p3 = ph2b + pw
                        if p3 >= 1.0:
                            p3 -= 1.0
                        v += b_p * (sa - _rd(saw, saw_o[ja], saw_n[ja], saw_o[jb], saw_n[jb], y, p2)
                                    + sb - _rd(saw, saw_o[ja], saw_n[ja], saw_o[jb], saw_n[jb], y, p3))
                if b_t != 0.0:
                    v += b_t * (_rd(tri, tri_o[ja], tri_n[ja], tri_o[jb], tri_n[jb], y, ph2a)
                                + _rd(tri, tri_o[ja], tri_n[ja], tri_o[jb], tri_n[jb], y, ph2b))
            # ---- linear zero-delay-feedback ladder (four one-pole stages, feedback k)
            g = cur[12]
            k = cur[13]
            G = g / (1.0 + g)
            G2 = G * G
            xin = v * (1.0 + comp * k)
            sg = (1.0 - G) * (G2 * G * s1 + G2 * s2 + G * s3 + s4)
            y4 = (G2 * G2 * xin + sg) / (1.0 + k * G2 * G2)
            u = xin - k * y4
            t = (u - s1) * G
            u = t + s1
            s1 = u + t
            t = (u - s2) * G
            u = t + s2
            s2 = u + t
            t = (u - s3) * G
            u = t + s3
            s3 = u + t
            t = (u - s4) * G
            u = t + s4
            s4 = u + t
            # ---- sines that bypass the filter, amplitude
            if cur[15] != 0.0:
                u += cur[15] * math.sin(tp * ph1)
            if cur[16] != 0.0:
                u += cur[16] * math.sin(tp * phs)
            amp1 += smooth_c * (cur[14] - amp1)
            amp += smooth_c * (amp1 - amp)
            out[i] = u * amp
            # ---- advance
            f1 = cur[0] * inv
            f2 = cur[1] * inv
            sp = cur[4]
            ph1 += f1
            if ph1 >= 1.0:
                ph1 -= 1.0
            ph2a += f2 * (1.0 - sp)
            if ph2a >= 1.0:
                ph2a -= 1.0
            ph2b += f2 * (1.0 + sp)
            if ph2b >= 1.0:
                ph2b -= 1.0
            phs += 0.5 * f1
            if phs >= 1.0:
                phs -= 1.0
            for q in range(N_ROWS):
                cur[q] += dlt[q]
            i += 1
        ci += 1
    return out


@njit(cache=True)
def env_line(nc, on, off, retrig, ka, kd, sus, kr):
    """Attack / decay / sustain / release for a monophonic line, one value per control tick.
    on/off: tick at which note i starts / is released (off = the next note's start when that note is slurred
    onto it); retrig: the note starts a new attack (a slurred note does not, unless the envelope is already
    releasing or silent). Every stage moves from the level of the moment toward its target (attack toward
    1.25, cut at 1; decay toward the note's sustain; release toward -0.002, cut at 0: it reaches exactly 0),
    so nothing ever jumps. ka/kd/kr are per-tick one-pole coefficients per note."""
    out = np.zeros(nc)
    m = on.shape[0]
    lvl = 0.0
    stage = 0                  # 0 silent, 1 attack, 2 decay/sustain, 3 release
    i = 0
    cur = -1
    for j in range(nc):
        while i < m and on[i] <= j:
            cur = i
            if retrig[i] or stage == 0 or stage == 3:
                stage = 1
            i += 1
        if cur >= 0 and (stage == 1 or stage == 2) and j >= off[cur]:
            stage = 3
        if stage == 1:
            lvl += ka[cur] * (1.25 - lvl)
            if lvl >= 1.0:
                lvl = 1.0
                stage = 2
        elif stage == 2:
            lvl += kd[cur] * (sus[cur] - lvl)
        elif stage == 3:
            lvl += kr[cur] * (-0.002 - lvl)
            if lvl <= 0.0:
                lvl = 0.0
                stage = 0
        out[j] = lvl
    return out


# ------------------------------------------------------------------------------------- oscillator voice
@lru_cache(maxsize=192)
def note_table(shape: str, f_max: float) -> np.ndarray:
    """One table row (see _row) safe for frequencies up to f_max: for a voice whose pitch does not travel."""
    return np.ascontiguousarray(_row(shape, D.bucket_hz(f_max)))


@njit(cache=True, fastmath=True)
def osc_voice(tab, freqs_c, amps, wl, phases, hollow, pairw_c, fc_c, gain_c, q1, q2, hop, n, sr):
    """One polyphonic voice in a single pass (the structure of synth_dsp.pad_voice, reading one long table
    row): k saw oscillators with control-rate frequencies freqs_c (k, nc), levels amps, share in the LEFT
    channel wl, start phases. Oscillator 0 is mixed toward a half-level square by `hollow` (0..1; the square
    is saw(x) - saw(x + 1/2), so it is as band-limited as the saw); oscillators 1.. are scaled by pairw_c.
    Two cascaded state-variable low-passes per channel (q1 resonant, q2 flat), cutoff fc_c, gain gain_c.
    Control values are linear between control points. Returns (left, right)."""
    k = freqs_c.shape[0]
    nc = freqs_c.shape[1]
    N = tab.shape[0] - 2
    yl = np.empty(n)
    yr = np.empty(n)
    ph = np.empty(k)
    f = np.empty(k)
    df = np.empty(k)
    for j in range(k):
        ph[j] = phases[j] - math.floor(phases[j])
    k1 = 1.0 / q1
    k2 = 1.0 / q2
    s1l = 0.0; s2l = 0.0; s3l = 0.0; s4l = 0.0
    s1r = 0.0; s2r = 0.0; s3r = 0.0; s4r = 0.0
    inv = 1.0 / sr
    ihop = 1.0 / hop
    fmax = 0.40 * sr
    a0s = amps[0] * (1.0 - hollow)
    a0q = amps[0] * 0.5 * hollow
    i = 0
    ci = 0
    while i < n:
        c1 = ci + 1
        if c1 >= nc:
            c1 = nc - 1
        for j in range(k):
            f[j] = freqs_c[j, ci]
            df[j] = (freqs_c[j, c1] - freqs_c[j, ci]) * ihop
        pw = pairw_c[ci]
        dpw = (pairw_c[c1] - pairw_c[ci]) * ihop
        fc = fc_c[ci]
        dfc = (fc_c[c1] - fc_c[ci]) * ihop
        gg = gain_c[ci]
        dgg = (gain_c[c1] - gain_c[ci]) * ihop
        e = i + hop
        if e > n:
            e = n
        while i < e:
            # oscillator 0: saw (+ hollow square)
            x = ph[0] * N
            jj = int(x)
            v = tab[jj] + (tab[jj + 1] - tab[jj]) * (x - jj)
            xl = a0s * v
            if a0q != 0.0:
                x = ph[0] + 0.5
                if x >= 1.0:
                    x -= 1.0
                x *= N
                jj = int(x)
                xl += a0q * (v - (tab[jj] + (tab[jj + 1] - tab[jj]) * (x - jj)))
            xr = xl
            ph[0] += f[0] * inv
            if ph[0] >= 1.0:
                ph[0] -= 1.0
            f[0] += df[0]
            for j in range(1, k):
                x = ph[j] * N
                jj = int(x)
                v = (tab[jj] + (tab[jj + 1] - tab[jj]) * (x - jj)) * amps[j] * pw
                xl += 2.0 * wl[j] * v
                xr += 2.0 * (1.0 - wl[j]) * v
                ph[j] += f[j] * inv
                if ph[j] >= 1.0:
                    ph[j] -= 1.0
                f[j] += df[j]
            c = fc
            if c > fmax:
                c = fmax
            if c < 5.0:
                c = 5.0
            g = math.tan(math.pi * c * inv)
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
            yl[i] = w2 * gg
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
            yr[i] = w2 * gg
            pw += dpw
            fc += dfc
            gg += dgg
            i += 1
        ci += 1
    return yl, yr


# ------------------------------------------------------------------------------------- additive voice / FM
@njit(cache=True, fastmath=True)
def additive_voice(freq, ks, A_c, B_c, gl_c, gr_c, hop, n, ph0, sr):
    """Partials at the whole multiples ks[j] (ascending) of `freq` (Hz): A_c[j, :] sin(k x) + B_c[j, :] cos(k x),
    amplitudes and the channel gains gl_c / gr_c at control rate (one value every `hop` samples, linear in
    between). One phase accumulator; sin(k x) and cos(k x) by the Chebyshev recurrence. Returns (left, right)."""
    m = ks.shape[0]
    yl = np.empty(n)
    yr = np.empty(n)
    ph = ph0 - math.floor(ph0)
    dph = freq / sr
    ihop = 1.0 / hop
    tp = 2.0 * math.pi
    a = np.empty(m)
    da = np.empty(m)
    b = np.empty(m)
    db = np.empty(m)
    nc = A_c.shape[1]
    i = 0
    ci = 0
    while i < n:
        c1 = ci + 1
        if c1 >= nc:
            c1 = nc - 1
        for j in range(m):
            a[j] = A_c[j, ci]
            da[j] = (A_c[j, c1] - A_c[j, ci]) * ihop
            b[j] = B_c[j, ci]
            db[j] = (B_c[j, c1] - B_c[j, ci]) * ihop
        gl = gl_c[ci]
        dgl = (gl_c[c1] - gl_c[ci]) * ihop
        gr = gr_c[ci]
        dgr = (gr_c[c1] - gr_c[ci]) * ihop
        e = i + hop
        if e > n:
            e = n
        while i < e:
            th = tp * ph
            cc = math.cos(th)
            c2 = 2.0 * cc
            sp = 0.0
            sc = math.sin(th)
            cp = 1.0
            kk = 1
            acc = 0.0
            for j in range(m):
                kt = ks[j]
                while kk < kt:
                    sn = c2 * sc - sp
                    sp = sc
                    sc = sn
                    cn = c2 * cc - cp
                    cp = cc
                    cc = cn
                    kk += 1
                acc += a[j] * sc + b[j] * cc
                a[j] += da[j]
                b[j] += db[j]
            yl[i] = acc * gl
            yr[i] = acc * gr
            gl += dgl
            gr += dgr
            ph += dph
            if ph >= 1.0:
                ph -= 1.0
            i += 1
        ci += 1
    return yl, yr


INDEX_MAX = 12.0           # FM indices are clipped here (the sounds stay below 9)
_BESSEL_ORDERS = 28


@lru_cache(maxsize=1)
def _bessel_table():
    """J_0 .. J_27 on a grid of 0.0025 over 0..INDEX_MAX. Read with linear interpolation the error is below
    1e-6 of full scale: a partial amplitude that is off by -120 dB, not a new partial. (Calling
    scipy.special.jv for every control point of every note made 120 s of FM chords take 23 s.)"""
    from scipy.special import jv
    xs = np.linspace(0.0, INDEX_MAX, int(INDEX_MAX / 0.0025) + 1)
    return xs, jv(np.arange(_BESSEL_ORDERS)[:, None], xs[None, :])


def bessel_j(n: int, x: np.ndarray) -> np.ndarray:
    """J_n(x) for whole n (negative too: J_-n = (-1)^n J_n) and 0 <= x <= INDEX_MAX."""
    xs, tab = _bessel_table()
    a = abs(n)
    if a >= _BESSEL_ORDERS:
        return np.zeros(len(x))
    v = np.interp(x, xs, tab[a])
    return -v if (n < 0 and a % 2 == 1) else v


def fm_partials(c: int, m: int, index_c: np.ndarray, k_max: int, mod_phase: float = 0.0) -> dict:
    """Partials of one FM pair, sin(c x + I sin(m x + mod_phase)), for an index curve I (control rate):
    {partial number k: [sine amplitude curve, cosine amplitude curve]} for 1 <= k <= k_max. Exact
    (Jacobi-Anger, Bessel functions of the first kind): the component of order n is J_n(I) sin((c + n m) x +
    n mod_phase); one at a negative multiple is folded onto its mirror. The component at 0 Hz (a level that
    would follow the index) is left out."""
    index_c = np.clip(np.asarray(index_c, dtype=float), 0.0, INDEX_MAX)
    nmax = min(_BESSEL_ORDERS - 1, int(math.ceil(float(index_c.max()) + 9.0)))
    acc: dict = {}
    for nn in range(-nmax, nmax + 1):
        k = c + nn * m
        if k == 0 or abs(k) > k_max:
            continue
        j = bessel_j(nn, index_c)
        cs, sn = math.cos(nn * mod_phase), math.sin(nn * mod_phase)
        if abs(cs) < 1e-12:
            cs = 0.0
        if abs(sn) < 1e-12:
            sn = 0.0
        if k not in acc and -k not in acc:
            acc[abs(k)] = [np.zeros(len(index_c)), np.zeros(len(index_c))]
        e = acc[abs(k)]
        e[0] += (cs if k > 0 else -cs) * j
        e[1] += sn * j
    return acc
