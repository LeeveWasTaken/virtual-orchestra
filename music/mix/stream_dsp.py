"""Streaming (chunked, state-carrying) versions of the DSP in mix_dsp.py, for pieces that do not loop.

Every block takes chunks of any size, carries its state from one chunk to the next and gives the same output as one
call on the whole signal with the whole-buffer function of mix_dsp.py and `periodic=False`:
  * bit-identical: IIR filters (sosfilt / lfilter with carried zi), the compressor and limiter state machines
    (copies of mix_dsp._comp_kernel / _release_db that take and return their state), the loudness meter
    (a streaming copy of pyloudnorm's BS.1770 integrated loudness), the true-peak envelope (4x resample_poly on
    segments with 256-sample margins), the limiter's look-ahead minimum and its smoothing window (a direct FIR);
  * equal up to FFT rounding (~1e-16 relative): the hall / stage convolution (overlap-add, IR spectra shared by
    every convolver) and the mono lows (mix_dsp.zero_phase_side_highpass is a zero-phase filter; here it is the
    same filter as a two-sided FIR, exact to < 1e-18 of its peak, run D samples behind its input).
Audio is float64 (n, 2) at core.SR. mix_dsp.py (frozen, the loop mixer's) is not changed; the two numba
kernels are copied line for line, with their state passed in and out. `test_stream_mix.py kernels` checks every
block here against the whole-buffer function.

Rules that keep the bit-identity (found by spike S3, the streaming mixer's prototype):
  * do not rewrite a kernel's arithmetic, and keep every per-sample expression of the whole-buffer code in its order;
  * reductions the whole-buffer code takes over blocks (the meter's 400 ms sums, the true peak's maximum) are taken
    over the same blocks, never over chunks;
  * a silent chunk may skip work only where skipping is exact (zero state and zero input);
  * no numba `parallel=True` in a per-chunk kernel: serial `nogil` kernels are driven from the thread pool.
"""
from __future__ import annotations

import sys
import threading
import warnings
from array import array
from collections import OrderedDict
from pathlib import Path

import numpy as np
import scipy.fft as sfft
from numba import njit
from scipy import ndimage, signal

MIX = Path(__file__).resolve().parent
MUSIC = MIX.parent
for _p in (str(MIX), str(MUSIC)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import SR  # noqa: E402
from core.dsp import biquad, db_to_amp, raised_cosine  # noqa: E402

# ------------------------------------------------------------------------------------------ IIR
class StreamSos:
    """scipy.signal.sosfilt along axis 0 with carried zi. While the state is exactly zero and a chunk is silent the
    output is exactly zero, so it is not computed (bit-identical either way)."""

    def __init__(self, sos: np.ndarray | None, channels: int | None = 2):
        self.sos = sos
        shape = (2,) if channels is None else (2, channels)
        self.zi = None if sos is None else np.zeros((sos.shape[0],) + shape)
        self.idle = True

    def __call__(self, x: np.ndarray) -> np.ndarray:
        if self.sos is None:
            return x
        if self.idle and not x.any():
            return np.zeros(x.shape)
        y, self.zi = signal.sosfilt(self.sos, x, axis=0, zi=self.zi)
        self.idle = not self.zi.any()
        return y


# ------------------------------------------------------------------------------------------ loudness (BS.1770)
class LoudnessMeter:
    """Streaming integrated loudness, bit-identical to pyloudnorm.Meter(SR).integrated_loudness (which is what
    core.analysis.lufs_integrated calls): same K-weighting (lfilter, carried zi), same 400 ms / 75 % block bounds
    (computed with the same float expressions), the same pairwise sums per block, the same gating code at the end.
    Memory: the K-weighted samples of the open blocks plus one float per block and channel (10 per second)."""

    def __init__(self, channels: int = 2, sr: int = SR):
        import pyloudnorm as pyln
        m = pyln.Meter(sr)
        self.rate, self.T_g, self.step = m.rate, m.block_size, 1.0 - m.overlap
        self.stages = [(f.b, f.a, f.passband_gain) for f in m._filters.values()]
        self.ch = channels
        self.zi = [[np.zeros(max(len(b), len(a)) - 1) for (b, a, _) in self.stages] for _ in range(channels)]
        self.buf = [np.zeros(0) for _ in range(channels)]
        self.buf0 = 0
        self.n = 0
        self.j = 0
        self.z = [array("d") for _ in range(channels)]         # 8 bytes per block and channel: 3 MB per hour
        self.idle = True

    def _bounds(self, j: int) -> tuple[int, int]:
        jj = np.int64(j)                       # pyloudnorm iterates over np.arange: keep its exact float expressions
        return int(self.T_g * (jj * self.step) * self.rate), int(self.T_g * (jj * self.step + 1) * self.rate)

    def push(self, x: np.ndarray) -> None:
        for c in range(self.ch):
            y = x[:, c]
            if self.idle and not y.any() and not any(z.any() for z in self.zi[c]):
                y = np.zeros(len(y))
            else:
                for k, (b, a, g) in enumerate(self.stages):
                    y, self.zi[c][k] = signal.lfilter(b, a, y, zi=self.zi[c][k])
                    y = g * y
            self.buf[c] = np.concatenate([self.buf[c], y])
        self.idle = not any(z.any() for zz in self.zi for z in zz)
        self.n += len(x)
        self._blocks(None)

    def _blocks(self, n_blocks: int | None) -> None:
        while True:
            if n_blocks is not None and self.j >= n_blocks:
                break
            lo, hi = self._bounds(self.j)
            if n_blocks is None and hi > self.n:
                break
            hi = min(hi, self.n)
            for c in range(self.ch):
                seg = self.buf[c][lo - self.buf0:hi - self.buf0]
                self.z[c].append((1.0 / (self.T_g * self.rate)) * np.sum(np.square(seg)))
            self.j += 1
        lo = self._bounds(self.j)[0]
        drop = min(lo, self.n) - self.buf0
        if drop > 0:
            self.buf = [b[drop:] for b in self.buf]
            self.buf0 += drop

    def blocks(self) -> np.ndarray:
        """The gating blocks' mean squares, (channels, blocks), of everything pushed (closes the last block as
        pyloudnorm does: a block that runs past the end is cut at the end)."""
        if self.n < self.T_g * self.rate:
            raise ValueError("needs at least one 400 ms block")
        T = self.n / self.rate
        numBlocks = int(np.round(((T - self.T_g) / (self.T_g * self.step)))) + 1
        self._blocks(numBlocks)
        return np.array([zc[:numBlocks] for zc in self.z])

    def finish(self) -> float:
        """Integrated loudness (LUFS) of everything pushed; -120.0 when not finite (as core.analysis.lufs_integrated)."""
        return gated_loudness(self.blocks())


def gated_loudness(z: np.ndarray) -> float:
    """BS.1770 gating of block mean squares z (channels, blocks) -> integrated loudness, LUFS; -120.0 when not
    finite. The code is pyloudnorm.Meter.integrated_loudness's, unchanged, so one unit's blocks give pyloudnorm's
    value bit for bit; the blocks of several units side by side (np.concatenate(..., axis=1)) give the loudness of
    the whole work (the gate is then relative to the work, not to each movement)."""
    numChannels, numBlocks = z.shape
    j_range = np.arange(0, numBlocks)
    G = [1.0, 1.0, 1.0, 1.41, 1.41]
    Gamma_a = -70.0
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        l = [-0.691 + 10.0 * np.log10(np.sum([G[i] * z[i, j] for i in range(numChannels)])) for j in j_range]
    J_g = [j for j, l_j in enumerate(l) if l_j >= Gamma_a]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        z_avg_gated = [np.mean([z[i, j] for j in J_g]) for i in range(numChannels)]
        Gamma_r = -0.691 + 10.0 * np.log10(np.sum([G[i] * z_avg_gated[i] for i in range(numChannels)])) - 10.0
    J_g = [j for j, l_j in enumerate(l) if (l_j > Gamma_r and l_j > Gamma_a)]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", category=RuntimeWarning)
        z_avg_gated = np.nan_to_num(np.array([np.mean([z[i, j] for j in J_g]) for i in range(numChannels)]))
    with np.errstate(divide="ignore"):
        LUFS = -0.691 + 10.0 * np.log10(np.sum([G[i] * z_avg_gated[i] for i in range(numChannels)]))
    return float(LUFS) if np.isfinite(LUFS) else -120.0


# ------------------------------------------------------------------------------------------ true peak
class TruePeakStream:
    """4x-oversampled true peak of a stream (core.analysis.true_peak_db) and, optionally, the per-sample envelope of
    mix_dsp.true_peak_envelope(periodic=False). Each block of BLOCK samples is upsampled with 256 samples of margin
    on both sides (zeros outside the piece), so every value equals the whole-buffer one whatever the chunks and
    blocks; the output lags the input by 256 samples. Given a thread pool (and called from a thread that is not one
    of its workers) the blocks of a chunk are upsampled in parallel."""

    K = 256
    BLOCK = 1 << 15

    def __init__(self, n_total: int, envelope: bool = False):
        self.n = n_total
        self.envelope = envelope
        self.buf = np.zeros((self.K, 2))
        self.b0 = -self.K
        self.p = 0
        self.peak_up = 0.0
        self.peak_x = 0.0

    def push(self, x: np.ndarray, pool=None) -> np.ndarray:
        self.buf = np.concatenate([self.buf, x], axis=0)
        return self._run(min(self.b0 + len(self.buf) - self.K, self.n), pool)

    def finish(self, pool=None) -> np.ndarray:
        end = self.b0 + len(self.buf)
        self.buf = np.concatenate([self.buf, np.zeros((self.n + self.K - end, 2))], axis=0)
        return self._run(self.n, pool)

    def _block(self, a: int, b: int) -> tuple[float, float, np.ndarray | None]:
        """Samples [a, b) of the piece: (peak of the upsampled signal, sample peak, envelope or None)."""
        K, m = self.K, b - a
        seg = self.buf[a - K - self.b0:b + K - self.b0]
        up = signal.resample_poly(seg, 4, 1, axis=0)
        au = np.maximum(np.abs(up[:, 0]), np.abs(up[:, 1]))        # = np.abs(up).max(axis=1), several times faster
        px = np.maximum(np.abs(seg[K:K + m, 0]), np.abs(seg[K:K + m, 1]))
        env = None
        if self.envelope:
            af = ndimage.maximum_filter1d(au, size=7, mode="nearest")
            env = np.maximum(af[4 * K:4 * K + 4 * m:4], px)
        return float(au[4 * K:4 * K + 4 * m].max()), float(px.max()), env

    def _run(self, p1: int, pool=None) -> np.ndarray:
        p0, K = self.p, self.K
        if p1 <= p0:
            return np.zeros(0)
        spans = [(a, min(p1, a + self.BLOCK)) for a in range(p0, p1, self.BLOCK)]
        res = (list(pool.map(lambda ab: self._block(*ab), spans)) if pool is not None and len(spans) > 1
               else [self._block(a, b) for a, b in spans])
        self.peak_up = max(self.peak_up, max(r[0] for r in res))
        self.peak_x = max(self.peak_x, max(r[1] for r in res))
        env = np.concatenate([r[2] for r in res]) if self.envelope else np.zeros(0)
        self.buf = self.buf[p1 - K - self.b0:].copy()
        self.b0 = p1 - K
        self.p = p1
        return env

    def db(self) -> float:
        return float(20 * np.log10(max(self.peak_up, self.peak_x, 1e-12)))


# ------------------------------------------------------------------------------------------ compressor
@njit(cache=True, nogil=True)
def comp_kernel_state(z, a_rms, thr, ratio, knee, a_att, a_rel, st):
    """mix_dsp._comp_kernel with its state carried in st = [ms, g, started] (updated in place)."""
    n = len(z)
    out = np.empty(n)
    if st[2] == 0.0 and n > 0:
        st[0] = z[0]
        st[1] = 0.0
        st[2] = 1.0
    ms = st[0]
    g = st[1]
    slope = 1.0 / ratio - 1.0
    for i in range(n):
        ms = a_rms * ms + (1.0 - a_rms) * z[i]
        lvl = -0.691 + 10.0 * np.log10(ms + 1e-20)
        over = lvl - thr
        if knee > 0.0 and over > -0.5 * knee and over < 0.5 * knee:
            gr = slope * (over + 0.5 * knee) ** 2 / (2.0 * knee)
        elif over >= 0.5 * knee:
            gr = slope * over
        else:
            gr = 0.0
        c = a_att if gr < g else a_rel
        g = c * g + (1.0 - c) * gr
        out[i] = g
    st[0] = ms
    st[1] = g
    return out


def kweight_sos(sr: int = SR) -> np.ndarray:
    return np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0, sr), biquad("highpass", 38.0, 0.5, 0.0, sr)])


class StreamCompressor:
    """mix_dsp.compressor_gain_db(x, ..., periodic=False) for a stream: K-weighted detector (sosfilt, carried zi) and
    the state-carrying kernel. Returns the gain in dB per sample of each chunk."""

    def __init__(self, threshold_lufs, ratio, knee_db=6.0, attack=0.03, release=0.4, rms_time=0.05, sr: int = SR):
        self.kw = StreamSos(kweight_sos(sr))
        a = lambda t: float(np.exp(-1.0 / max(1.0, t * sr)))  # noqa: E731
        self.p = (a(rms_time), float(threshold_lufs), float(ratio), float(knee_db), a(attack), a(release))
        self.st = np.zeros(3)

    def __call__(self, x: np.ndarray) -> np.ndarray:
        y = self.kw(x)
        z = y[:, 0] * y[:, 0] + y[:, 1] * y[:, 1]                  # = (y ** 2).sum(axis=1), bit for bit
        return comp_kernel_state(z, *self.p, self.st)


# ------------------------------------------------------------------------------------------ limiter
@njit(cache=True, nogil=True)
def release_db_state(gmin_db, a_rel, st):
    """mix_dsp._release_db with its state carried in st = [e, started]."""
    n = len(gmin_db)
    out = np.empty(n)
    if st[1] == 0.0 and n > 0:
        st[0] = gmin_db[0]
        st[1] = 1.0
    e = st[0]
    for i in range(n):
        t = gmin_db[i]
        if t < e:
            e = t
        else:
            e = t + (e - t) * a_rel
        out[i] = e
    st[0] = e
    return out


@njit(cache=True, nogil=True)
def _fir_direct(xe, w, n):
    """out[i] = sum_k w[k] * xe[i + L - 1 - k]: a causal FIR on xe = [history (L-1), chunk]. Each output is summed in
    a fixed order (8 interleaved partial sums, then combined), whatever the chunking, so the result does not depend
    on chunk boundaries."""
    L = len(w)
    L8 = L - L % 8
    out = np.empty(n)
    for i in range(n):
        b = i + L - 1
        a0 = 0.0
        a1 = 0.0
        a2 = 0.0
        a3 = 0.0
        a4 = 0.0
        a5 = 0.0
        a6 = 0.0
        a7 = 0.0
        for k in range(0, L8, 8):
            a0 += w[k] * xe[b - k]
            a1 += w[k + 1] * xe[b - k - 1]
            a2 += w[k + 2] * xe[b - k - 2]
            a3 += w[k + 3] * xe[b - k - 3]
            a4 += w[k + 4] * xe[b - k - 4]
            a5 += w[k + 5] * xe[b - k - 5]
            a6 += w[k + 6] * xe[b - k - 6]
            a7 += w[k + 7] * xe[b - k - 7]
        for k in range(L8, L):
            a0 += w[k] * xe[b - k]
        out[i] = ((a0 + a1) + (a2 + a3)) + ((a4 + a5) + (a6 + a7))
    return out


class StreamLimiter:
    """mix_dsp.limiter_gain_db(env, ceiling, lookahead, release, periodic=False) for a stream. Each call gets the
    envelope of its chunk plus L-1 samples of look-ahead (fewer at the end of the piece). The look-ahead minimum and
    the release are exact; the causal Hann smoothing is a direct FIR (the whole-buffer function uses oaconvolve:
    equal to ~1e-16 dB)."""

    def __init__(self, ceiling_db: float, lookahead: float = 0.004, release: float = 0.12, sr: int = SR, pool=None):
        self.pool = pool
        self.L = max(3, int(lookahead * sr))
        self.ceiling = float(ceiling_db)
        self.a_rel = float(np.exp(-1.0 / (release * sr)))
        w = np.hanning(self.L + 2)[1:-1]
        self.w = w / w.sum()
        self.st = np.zeros(2)
        self.hist = np.zeros(self.L - 1)
        self.pos = 0

    def __call__(self, env_ahead: np.ndarray, n: int, gain_db: float = 0.0) -> np.ndarray:
        L = self.L
        req = np.minimum(0.0, self.ceiling - 20 * np.log10(np.maximum(env_ahead * db_to_amp(gain_db), 1e-12)))
        gmin = ndimage.minimum_filter1d(req, size=L, origin=-(L // 2), mode="nearest")[:n]
        rel = release_db_state(gmin, self.a_rel, self.st)
        xe = np.concatenate([self.hist, rel])
        if self.pool is None or n < 65536:
            sm = _fir_direct(xe, self.w, n)
        else:                                          # same per-output sums, split over threads
            parts = [(a, min(n, a + 32768)) for a in range(0, n, 32768)]
            sm = np.concatenate(list(self.pool.map(lambda ab: _fir_direct(xe[ab[0]:ab[1] + L - 1], self.w, ab[1] - ab[0]), parts)))
        self.hist = xe[len(xe) - (L - 1):].copy()
        if self.pos < L:
            k = min(L - self.pos, n)
            sm[:k] = np.minimum(sm[:k], rel[:k])
        self.pos += n
        return sm


# ------------------------------------------------------------------------------------------ convolution
class IRBank:
    """A fixed true-stereo IR (L, 2, 2) and its spectra for each FFT size in use, shared by every convolver
    (thread-safe)."""

    def __init__(self, ir: np.ndarray, keep: int = 3):
        self.ir = np.ascontiguousarray(ir, dtype=np.float64)
        self.L = len(ir)
        self._H: OrderedDict = OrderedDict()
        self.keep = keep
        self._lock = threading.Lock()

    def spectra(self, nfft: int) -> np.ndarray:
        with self._lock:
            H = self._H.get(nfft)
            if H is None:
                H = np.ascontiguousarray(sfft.rfft(self.ir.transpose(1, 2, 0), n=nfft, axis=-1, workers=-1))  # (in, out, F)
                self._H[nfft] = H
                while len(self._H) > self.keep:
                    self._H.popitem(last=False)
            return H


class OlaState:
    """Overlap-add state of one true-stereo convolver: the not-yet-output tail, channel-major (2, L-1)."""

    def __init__(self, bank: IRBank):
        self.bank = bank
        self.tail = np.zeros((2, bank.L - 1))


@njit(cache=True, nogil=True)
def _mac_true_stereo(X, H):
    """In place: X[o, f] <- X[0, f] H[0, o, f] + X[1, f] H[1, o, f] (releases the GIL)."""
    F = X.shape[1]
    for f in range(F):
        x0 = X[0, f]
        x1 = X[1, f]
        X[0, f] = x0 * H[0, 0, f] + x1 * H[1, 0, f]
        X[1, f] = x0 * H[0, 1, f] + x1 * H[1, 1, f]


def ola(st: OlaState, x: np.ndarray, workers: int = 1) -> np.ndarray:
    """Convolve the chunk x (c, 2) with the state's IR by overlap-add: FFT of the chunk at nfft >= c + L - 1,
    product with the shared IR spectra, inverse FFT, add the carried tail, keep the new tail. A silent chunk skips
    the FFTs (its contribution is exactly zero). Returns (c, 2) (a view of a channel-major buffer)."""
    c = len(x)
    L = st.bank.L
    if not x.any():
        buf = np.concatenate([st.tail, np.zeros((2, c))], axis=1)
        st.tail = buf[:, c:c + L - 1].copy()
        return buf[:, :c].T
    nfft = sfft.next_fast_len(c + L - 1, real=True)
    H = st.bank.spectra(nfft)
    X = sfft.rfft(x.T, n=nfft, axis=-1, workers=workers)
    _mac_true_stereo(X, H)
    y = sfft.irfft(X, n=nfft, axis=-1, workers=workers)
    del X
    y[:, :L - 1] += st.tail
    st.tail[:] = y[:, c:c + L - 1]
    return y[:, :c].T


class MonoOla:
    """Overlap-add convolution of a mono stream with a fixed FIR h (length Lh)."""

    def __init__(self, h: np.ndarray):
        self.h = np.asarray(h, dtype=np.float64)
        self.L = len(h)
        self.tail = np.zeros(self.L - 1)
        self._H: dict = {}

    def __call__(self, x: np.ndarray) -> np.ndarray:
        c, L = len(x), self.L
        if not x.any():
            buf = np.zeros(c + L - 1)
            buf[:L - 1] = self.tail
        else:
            nfft = sfft.next_fast_len(c + L - 1, real=True)
            H = self._H.get(nfft)
            if H is None:
                H = self._H[nfft] = sfft.rfft(self.h, n=nfft)
                while len(self._H) > 3:
                    self._H.pop(next(iter(self._H)))
            buf = sfft.irfft(sfft.rfft(x, n=nfft) * H, n=nfft)[:c + L - 1]
            buf[:L - 1] += self.tail
        self.tail = buf[c:].copy()
        return buf[:c]


# ------------------------------------------------------------------------------------------ mono lows
def side_lowpass_fir(fc: float, order: int = 4, sr: int = SR, tail_energy: float = 1e-24) -> tuple[np.ndarray, int]:
    """The zero-phase low-pass of mix_dsp.zero_phase_side_highpass (|H| = 1 / (1 + (f/fc)^order), no phase) as a
    two-sided FIR h[-D..D]. Its impulse response decays like exp(-2 pi fc t / sqrt 2), then (from the response's
    kink at Nyquist, which the FFT filter has too) like 1/k^2 at ~1e-15 of h[0]: D is the shortest half-length
    whose dropped tails hold < tail_energy of the filter's energy (-240 dB). Returned causal: h[j] = h0[j - D]."""
    M = 1 << 18
    f = np.fft.rfftfreq(M, 1 / sr)
    h = np.fft.irfft(1.0 / (1.0 + (f / fc) ** order), M)
    e = h[:M // 2] ** 2
    total = e[0] + 2 * e[1:].sum()
    beyond = 2 * np.cumsum(e[::-1])[::-1]              # beyond[k] = energy of both tails from |index| >= k
    D = int(np.nonzero(beyond >= tail_energy * total)[0][-1])
    return np.concatenate([h[M - D:], h[:D + 1]]), D


class SideLows:
    """Stream version of mix_dsp.zero_phase_side_highpass(x, fc, periodic=False): the low band of the side signal
    (L-R)/2 is subtracted from L and added to R (L+R untouched). The two-sided FIR needs D samples of look-ahead,
    so the output runs D samples behind the input: push() returns (t0, y) with y covering [t0, t0 + len(y)) of the
    piece's time line; after the last chunk, flush() pushes D samples of silence."""

    def __init__(self, fc: float, order: int = 4, sr: int = SR):
        h, self.D = side_lowpass_fir(fc, order, sr)
        self.conv = MonoOla(h)
        self.xd = np.zeros((self.D, 2))
        self.t_in = 0

    def push(self, x: np.ndarray) -> tuple[int, np.ndarray]:
        c = len(x)
        side = 0.5 * (x[:, 0] - x[:, 1])
        low = self.conv(side)                          # low[m] belongs to piece time t_in + m - D
        xd = np.concatenate([self.xd, x], axis=0)
        y = xd[:c].copy()
        self.xd = xd[c:].copy()
        y[:, 0] -= low
        y[:, 1] += low
        t0 = self.t_in - self.D
        self.t_in += c
        if t0 < 0:
            return 0, y[-t0:]
        return t0, y

    def flush(self) -> tuple[int, np.ndarray]:
        return self.push(np.zeros((self.D, 2)))


# ------------------------------------------------------------------------------------------ section strips
def section_intervals(sections: list, which: list, n_total: int, sr: int = SR) -> list[tuple[int, int]]:
    """Sample intervals where a section strip is on (its sections, by role or name), merged. An interval that
    touches the start (end) of the piece is extended to -inf (+inf): the crossfade kernel sees the first (last)
    section continue beyond the piece instead of wrapping around as the loop mixer's circular weight does."""
    iv = sorted((max(0, int(s["start"] * sr)), min(n_total, int(s["end"] * sr)))
                for s in sections if s.get("role") in which or s["name"] in which)
    iv = [(a, b) for a, b in iv if b > a]
    merged: list = []
    for a, b in iv:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    BIG = 1 << 60
    return [(-BIG if a <= 0 else a, BIG if b >= n_total else b) for a, b in merged]


class SectionWeight:
    """0..1 weight of a section strip at any sample index: the indicator of its intervals smoothed with the loop
    mixer's raised-cosine kernel (centred, xfade seconds), evaluated in closed form from the kernel's cumulative sum,
    so any chunk of it can be computed on its own (bit-identical to evaluating the whole piece at once)."""

    def __init__(self, sections: list, which: list, xfade: float, n_total: int, sr: int = SR):
        self.iv = section_intervals(sections, which, n_total, sr)
        k = max(1, int(xfade * sr))
        if k > 1:
            ker = raised_cosine(k, True) * raised_cosine(k, False)
            ker /= ker.sum()
        else:
            ker = np.ones(1)
        self.k = k
        self.C = np.concatenate([[0.0], np.cumsum(ker)])

    def any(self) -> bool:
        return bool(self.iv)

    def __call__(self, s0: int, s1: int) -> np.ndarray:
        idx = np.arange(s0, s1, dtype=np.int64)
        w = np.zeros(s1 - s0)
        k, h = self.k, self.k // 2
        for a, b in self.iv:
            lo = np.clip(idx + h - b + 1, 0, k)
            hi = np.clip(idx + h - a + 1, 0, k)
            w += self.C[hi] - self.C[lo]
        return np.clip(w, 0.0, 1.0)


# ------------------------------------------------------------------------------------------ fader rides
class Ride:
    """mix.ride_gain for a stream: a fader ride [[t_s, gain_db], ...] on the track's own time line, raised cosine
    between points, held before the first and after the last. A pure function of the sample index, so any chunk can
    be computed on its own. Returns the gain as an amplitude factor."""

    def __init__(self, points: list, sr: int = SR):
        self.pts = sorted((float(t), float(g)) for t, g in points)
        self.sr = sr

    def __call__(self, s0: int, s1: int) -> np.ndarray:
        idx = np.arange(s0, s1, dtype=np.int64)
        g = np.full(s1 - s0, self.pts[0][1])
        for (t0, g0), (t1, g1) in zip(self.pts, self.pts[1:]):
            a, b = int(t0 * self.sr), int(t1 * self.sr)
            if b > a:
                m = (idx >= a) & (idx < b)
                g[m] = g0 + (g1 - g0) * (0.5 - 0.5 * np.cos(np.pi * ((idx[m] - a) + 0.5) / (b - a)))
            g[idx >= b] = g1
        return db_to_amp(g)


# ------------------------------------------------------------------------------------------ ordered work
class Lane:
    """Tasks for one accumulator (a meter, a file), run in the order they were submitted on a thread of their own,
    so the caller can go on with the next chunk. At most `depth` tasks wait: memory stays bounded."""

    def __init__(self, depth: int = 3):
        from collections import deque
        from concurrent.futures import ThreadPoolExecutor
        self.ex = ThreadPoolExecutor(max_workers=1)
        self.pending: deque = deque()
        self.depth = depth

    def submit(self, fn, *args) -> None:
        while len(self.pending) >= self.depth:
            self.pending.popleft().result()
        self.pending.append(self.ex.submit(fn, *args))

    def join(self) -> None:
        while self.pending:
            self.pending.popleft().result()

    def close(self) -> None:
        self.ex.shutdown(wait=True)
