"""DSP kernels for the horn section (numba). Our own code.

  var_resample(x, pos, step)   windowed-sinc read of x at fractional positions `pos` (one per output
                               sample) with a per-sample anti-alias cutoff (variable pitch: glides, drift).
                               A copy of core.resample's method, generalised to a time-varying step
                               (core.resample only does a constant step), with 16 zero crossings for speed.
  steepen(x, sigma, f0)        nonlinear wave steepening ("brassiness"): the value at input time s arrives
                               at t = s - tau(s), tau = beta * u(s), normalised so that max slope of tau =
                               sigma (< 1: no shock); output read at the inverted map (implicit solution).
                               This is the first-order Riemann solution of lossless nonlinear propagation in
                               the bore (Hirschberg et al. 1996, "Shock waves in trombones"): high-pressure
                               parts travel faster, fronts steepen, energy moves to high harmonics (the
                               Fubini spectrum). It is a time warp, so the level hardly changes.
  tv_lowpass(x, fc_blocks)     2-pole Butterworth low-pass with a cutoff per control block (soft = dark).
  env_follow(m, att, rel)      one-pole peak follower.
"""
from __future__ import annotations

import numpy as np
from numba import njit

SR = 48000
CTRL = 64

_ZC = 16
_RES = 512
_BETA = 7.5


def _make_table():
    x = np.arange(_ZC * _RES + 2) / _RES
    win = np.kaiser(2 * len(x) - 1, _BETA)[len(x) - 1:]
    t = np.sinc(x) * win
    t[x >= _ZC] = 0.0
    return t.astype(np.float64)


_TABLE = _make_table()


@njit(cache=True, fastmath=True)
def _var_core(x, pos, cut, table, zc, res):
    n, ch = x.shape
    m = len(pos)
    out = np.zeros((m, 2), dtype=np.float64)
    for i in range(m):
        p = pos[i]
        c = cut[i]
        ip = int(np.floor(p))
        frac = p - ip
        half = zc / c
        lo = int(np.ceil(frac - half))
        hi = int(np.floor(frac + half))
        a0 = 0.0
        a1 = 0.0
        for k in range(lo, hi + 1):
            j = ip + k
            if j < 0 or j >= n:
                continue
            d = abs((k - frac) * c)
            if d >= zc:
                continue
            fi = d * res
            i0 = int(fi)
            fr = fi - i0
            w = table[i0] + (table[i0 + 1] - table[i0]) * fr
            a0 += w * x[j, 0]
            a1 += w * x[j, 1]
        out[i, 0] = a0 * c
        out[i, 1] = a1 * c
    return out


def var_resample(x: np.ndarray, pos: np.ndarray, step: np.ndarray) -> np.ndarray:
    """x (n, 2) float32/64; pos (m,) fractional read positions (input samples); step (m,) local read speed.
    Returns (m, 2) float64. Cutoff = min(1, 0.94 / step): band-limited when reading faster (pitch up)."""
    cut = np.minimum(1.0, 0.94 / np.maximum(step, 1e-3)).astype(np.float64)
    return _var_core(np.ascontiguousarray(x, dtype=np.float32), np.ascontiguousarray(pos, dtype=np.float64),
                     cut, _TABLE, _ZC, _RES)


@njit(cache=True, fastmath=True)
def _warp(x, tau):
    n = x.shape[0]
    y = np.empty_like(x)
    for i in range(n):
        p = i + tau[i]
        if p < 1.0:
            p = 1.0
        if p > n - 3.0:
            p = n - 3.0
        ip = int(p)
        f = p - ip
        for c in range(2):
            xm1 = x[ip - 1, c]
            x0 = x[ip, c]
            x1 = x[ip + 1, c]
            x2 = x[ip + 2, c]
            # 4-point, 3rd-order Hermite (Catmull-Rom)
            c1 = 0.5 * (x1 - xm1)
            c2 = xm1 - 2.5 * x0 + 2.0 * x1 - 0.5 * x2
            c3 = 0.5 * (x2 - xm1) + 1.5 * (x0 - x1)
            y[i, c] = ((c3 * f + c2) * f + c1) * f + x0
    return y


@njit(cache=True)
def env_follow(m, att, rel):
    out = np.empty_like(m)
    e = 0.0
    for i in range(len(m)):
        v = m[i]
        c = att if v > e else rel
        e = c * e + (1.0 - c) * v
        out[i] = e
    return out


@njit(cache=True)
def _tv_lp(x, fc, block, sr):
    n = x.shape[0]
    y = np.empty_like(x)
    z1 = np.zeros(2)
    z2 = np.zeros(2)
    nb = len(fc)
    for b in range(nb):
        f = fc[b]
        if f > 0.45 * sr:
            f = 0.45 * sr
        w0 = 2.0 * np.pi * f / sr
        cw = np.cos(w0)
        al = np.sin(w0) / (2.0 * 0.7071)
        a0 = 1.0 + al
        b0 = (1.0 - cw) / 2.0 / a0
        b1 = (1.0 - cw) / a0
        b2 = b0
        a1 = -2.0 * cw / a0
        a2 = (1.0 - al) / a0
        i0 = b * block
        i1 = min(n, i0 + block)
        for i in range(i0, i1):
            for c in range(2):
                xi = x[i, c]
                yi = b0 * xi + z1[c]
                z1[c] = b1 * xi - a1 * yi + z2[c]
                z2[c] = b2 * xi - a2 * yi
                y[i, c] = yi
        if i1 >= n:
            break
    return y


def tv_lowpass(x: np.ndarray, fc_blocks: np.ndarray, block: int = CTRL) -> np.ndarray:
    nb = int(np.ceil(len(x) / block))
    fc = np.asarray(fc_blocks, dtype=np.float64)
    if len(fc) < nb:
        fc = np.concatenate([fc, np.full(nb - len(fc), fc[-1] if len(fc) else 20000.0)])
    return _tv_lp(np.ascontiguousarray(x, dtype=np.float64), fc, block, float(SR))


def _sos_lp(fc: float, order: int = 4):
    from scipy import signal
    return signal.butter(order, fc, "low", fs=SR, output="sos")


def steepen(x: np.ndarray, sigma: np.ndarray, f0, lp_in: float = 6000.0, lp_out: float = 9000.0) -> np.ndarray:
    """Brassiness by nonlinear wave steepening. x (n, 2) float64, sigma (n,) shock proximity 0..~0.9
    (per sample). The displacement is driven by the band-limited mid signal; only the generated difference
    (band-limited again) is added, so nothing aliases and nothing above ~9 kHz fizzes."""
    from scipy import signal
    if float(np.max(sigma)) < 1e-3:
        return x
    xl = signal.sosfilt(_sos_lp(lp_in), x, axis=0)
    u = xl.mean(axis=1)
    du = np.abs(np.diff(u, prepend=u[0]))
    # peak slope over about a period, then smoothed: the steepest front sets the shock proximity
    f0 = np.broadcast_to(np.asarray(f0, dtype=np.float64), u.shape)
    period = max(8, int(SR / max(float(f0.min()), 20.0)))
    att = np.exp(-1.0 / (0.25 * period))
    rel = np.exp(-1.0 / (0.04 * SR))
    D = env_follow(du, att, rel)
    D = np.maximum(D, 1e-9 + 1e-3 * D.max())
    tau = sigma * u / D
    lim = SR / (2.0 * np.pi * np.maximum(f0, 20.0))
    tau = np.clip(tau, -lim, lim)
    # Riemann solution: the input sample at s (value u(s)) arrives at output time t = s - tau(s). Below the
    # shock (sigma < 1) t(s) is monotonic, so invert it and read x at s(t) (exact, unlike x(t + tau(t)),
    # which is only self-phase-modulation and gives J_n(sigma) instead of the Fubini J_n(n sigma) / n).
    idx = np.arange(len(u), dtype=np.float64)
    tmap = np.maximum.accumulate(idx - tau)
    spos = np.interp(idx, tmap, idx)
    w = _warp(np.ascontiguousarray(xl), spos - idx)
    # the generated part, band-limited (no fizz) and DC-blocked (the warp of an enveloped wave has a mean:
    # -1/2 integral x^2 dbeta/dt)
    sos = np.concatenate([_sos_lp(lp_out, 2), signal.butter(2, 20.0, "high", fs=SR, output="sos")])
    diff = signal.sosfiltfilt(sos, w - xl, axis=0)
    return x + diff


PRESENCE_DB = 5.0       # bell 'ring' shelf at full brightening
SIGMA_MAX = 0.92        # steepening at full brightening (just below the shock)
DARK_DB = 24.0          # high-shelf cut at full darkening


def _zp(kind: str, fc: float, x: np.ndarray) -> np.ndarray:
    from scipy import signal
    sos = signal.butter(2, min(fc, 0.45 * SR), kind, fs=SR, output="sos")
    return signal.sosfiltfilt(sos, x, axis=0)


def tilt(y: np.ndarray, tau: np.ndarray, f0, f0_ref: float) -> np.ndarray:
    """The timbre operator. tau per sample in -1..1. tau > 0: brighter (wave steepening sigma = 0.92 tau, then a
    zero-phase 1.6 kHz 'ring' shelf of +5 tau dB). tau < 0: darker (zero-phase high shelf above 2.5 f0 of
    24 tau dB). tau = 0: unchanged. Monotonic in tau; calibrated per take (calibration.json: tilt)."""
    tau = np.asarray(tau, dtype=np.float64)
    pos = np.maximum(tau, 0.0)
    neg = np.minimum(tau, 0.0)
    out = y
    if pos.max() > 1e-3:
        out = steepen(out, SIGMA_MAX * pos, f0)
        out = out + _zp("high", 1600.0, out) * (10 ** (PRESENCE_DB * pos / 20.0) - 1.0)[:, None]
    if neg.min() < -1e-3:
        out = out + _zp("high", 2.5 * f0_ref, out) * (10 ** (DARK_DB * neg / 20.0) - 1.0)[:, None]
    return out


_WIN = {}


def _stft_window(n: int):
    """The window and scale of scipy's stft (hann, scaling 'spectrum', mode 'stft'), computed as scipy does."""
    if n not in _WIN:
        from scipy.signal import get_window
        win = get_window("hann", n)
        _WIN[n] = (win, np.sqrt(1.0 / win.sum() ** 2))
    return _WIN[n]


@njit(cache=True)
def _running3(v, a, f0, f1, nfr, tmp, out):
    """The time pass of scipy.ndimage.uniform_filter(size 3, mode 'nearest') for frames f0..f1-1, computed
    as scipy computes it (a running sum along the line: (v0 + v0) + v1 at frame 0, then += v[f+1] - v[f-2],
    divided by 3 on output) so that the block result is bit-identical to the whole-line result. v holds
    frames a.. on its last axis (edges clamped to 0..nfr-1); tmp (freq, ch) carries the sum between blocks.
    No fastmath: the order of the additions is the result."""
    nf, nc = tmp.shape
    for i in range(nf):
        for c in range(nc):
            t = tmp[i, c]
            for f in range(f0, f1):
                if f == 0:
                    t = 0.0
                    t += v[i, c, -a]
                    t += v[i, c, -a]
                    t += v[i, c, min(1, nfr - 1) - a]
                else:
                    t += v[i, c, min(f + 1, nfr - 1) - a] - v[i, c, max(f - 2, 0) - a]
                out[i, c, f - f0] = t / 3.0
            tmp[i, c] = t


def sosfiltfilt_inplace(sos: np.ndarray, x: np.ndarray, chunk: int = 1 << 18) -> np.ndarray:
    """scipy.signal.sosfiltfilt(sos, x, axis=0) (odd padding, default padlen), bit-identical, but in place
    and in chunks: the forward pass carries the filter state from chunk to chunk and overwrites x, the
    backward pass runs over x from the end. Memory: two chunks instead of four copies of x."""
    from scipy import signal
    sos = np.atleast_2d(np.asarray(sos, dtype=np.float64))
    nsec = sos.shape[0]
    ntaps = 2 * nsec + 1 - min(int((sos[:, 2] == 0).sum()), int((sos[:, 5] == 0).sum()))
    edge = 3 * ntaps
    n = x.shape[0]
    if n <= edge:
        raise ValueError(f"The length of the input vector x must be greater than padlen, which is {edge}.")
    left = 2 * x[0:1] - x[edge:0:-1]                    # scipy's odd_ext, the same expressions
    right = 2 * x[-1:] - x[-2:-(edge + 2):-1]
    zi = signal.sosfilt_zi(sos).reshape(nsec, 2, 1)
    _, z = signal.sosfilt(sos, left, axis=0, zi=zi * left[0:1])
    for a in range(0, n, chunk):
        x[a:a + chunk], z = signal.sosfilt(sos, x[a:a + chunk], axis=0, zi=z)
    yr, z = signal.sosfilt(sos, right, axis=0, zi=z)
    _, z = signal.sosfilt(sos, yr[::-1], axis=0, zi=zi * yr[-1:])
    for b in range(n, 0, -chunk):
        a = max(0, b - chunk)
        y, z = signal.sosfilt(sos, x[a:b][::-1], axis=0, zi=z)
        x[a:b] = y[::-1]
    return x


class SectionSum:
    """Section summation model. Several players on the same pitch, summed coherently at one point, fade in
    and out by up to 10+ dB as their nearly equal partials drift in and out of phase (Rayleigh statistics).
    In a hall the listener hears close to the POWER sum: reflections average the interference. We keep the
    coherent mix's waveform and steer its short-time band powers (STFT, 85 ms, smoothed over ~60 ms and
    3 bins, limited to -6..+9 dB) towards the sum of the players' powers. Chords are untouched (different
    partials do not interfere), single players too (gain 1).

    Memory. The result is defined on whole-piece spectra (an STFT of the mix, the players' power sum P, a
    3x3 smoothing, istft), but it is computed in blocks of BLOCK frames and is sample-identical to the
    whole-piece computation (each step reproduces scipy's own arithmetic in the same order: the STFT frames
    of a slice, the smoothing's running sum carried across blocks, the overlap-add in frame order). One
    global number couples the blocks: the gain floor eps follows the loudest bin of the WHOLE mix, so no
    gain is known before the last note is rendered, and P (32 kB per frame, 1.5 MB per second) must be
    kept until then. P lives in chunks of CHUNK frames; chunks that no later player can reach (the caller
    says so with release()) go to an anonymous temporary file and are read back once by apply()."""
    NPER = 4096
    HOP = 1024
    CHUNK = 64          # frames per P chunk (2 MB)
    BLOCK = 128         # frames per apply() block (2.7 s)

    def __init__(self, n: int):
        self.n = n
        self.nfr = -(-n // self.HOP) + 1           # frames of the mix's STFT (the only ones apply uses)
        self.count = 0
        self.used = False
        self.mem: dict[int, np.ndarray] = {}       # chunk -> (freq, 2, CHUNK) float64
        self.disk: set[int] = set()
        self.file = None
        self.bytes_out = 0

    def _stft(self, x: np.ndarray, off: int = 0) -> np.ndarray:
        """scipy.signal.stft of [off zeros, x] (hann NPER, hop HOP, boundary zeros, padded, axis 0):
        (freq, ch, frames)."""
        N, H = self.NPER, self.HOP
        L = off + len(x)
        if L < N:                                         # scipy shortens the window here; never in a render
            from scipy import signal
            x = np.concatenate([np.zeros((off, 2)), x])
            return signal.stft(x, nperseg=N, noverlap=N - H, boundary="zeros", padded=True, axis=0)[2]
        nadd = (-L % H) % N                               # scipy's padding to whole frames
        seg = np.zeros((2, L + N + nadd))
        seg[:, N // 2 + off:N // 2 + L] = x.T
        return self._frames_of(seg)

    def _frames_of(self, seg: np.ndarray) -> np.ndarray:
        """The STFT frames of seg (2, m), channel-major like scipy's padded copy, at 0, HOP, ...: the arithmetic of
        scipy's stft (window product, rfft, *= scale) without its copies (two paddings, an astype):
        (freq, ch, frames), the same bits."""
        from scipy import fft as sp_fft
        win, scale = _stft_window(self.NPER)
        fr = np.lib.stride_tricks.sliding_window_view(seg, self.NPER, axis=-1)[..., ::self.HOP, :]
        r = sp_fft.rfft(win * fr, n=self.NPER)
        r *= scale
        return np.moveaxis(r, -1, 0)

    # ---- P store: chunks in memory or in the temporary file (at offset chunk * size) --------------------
    def _shape(self):
        return (self.NPER // 2 + 1, 2, self.CHUNK)

    def _chunk_bytes(self) -> int:
        return int(np.prod(self._shape())) * 8

    def _load(self, c: int) -> np.ndarray:
        self.file.seek(c * self._chunk_bytes())
        return np.frombuffer(self.file.read(self._chunk_bytes()), dtype=np.float64).reshape(self._shape()).copy()

    def _chunk(self, c: int) -> np.ndarray:
        """Chunk c for adding into (read back if it was released too early: the hint is never trusted)."""
        if c not in self.mem:
            if c in self.disk:
                self.disk.discard(c)
                self.mem[c] = self._load(c)
            else:
                self.mem[c] = np.zeros(self._shape())
        return self.mem[c]

    def release(self, s: int) -> None:
        """No later add() starts before sample s: frames below s // HOP are final, move them out of memory."""
        last = (s // self.HOP) // self.CHUNK            # chunks below this one are final
        done = [c for c in self.mem if c < last]
        if not done:
            return
        if self.file is None:
            import tempfile
            self.file = tempfile.TemporaryFile()
        for c in sorted(done):
            self.file.seek(c * self._chunk_bytes())
            self.file.write(self.mem.pop(c).tobytes())
            self.disk.add(c)
            self.bytes_out += self._chunk_bytes()

    def _read(self, a: int, b: int) -> np.ndarray:
        """P for frames a..b-1, (freq, 2, b - a)."""
        out = np.zeros(self._shape()[:2] + (b - a,))
        C = self.CHUNK
        for c in range(a // C, (b - 1) // C + 1):
            lo, hi = max(a, c * C), min(b, (c + 1) * C)
            if c in self.mem:
                out[:, :, lo - a:hi - a] = self.mem[c][:, :, lo - c * C:hi - c * C]
            elif c in self.disk:
                out[:, :, lo - a:hi - a] = self._load(c)[:, :, lo - c * C:hi - c * C]
        return out

    def close(self) -> None:
        self.mem.clear()
        self.disk.clear()
        if self.file is not None:
            self.file.close()
            self.file = None

    # ---- the model -------------------------------------------------------------------------------------
    def add(self, buf: np.ndarray, s0: int) -> None:
        self.count += 1
        if s0 >= self.n:
            return
        if s0 < 0:
            buf, s0 = buf[-s0:], 0
        f0 = s0 // self.HOP
        Z = self._stft(buf[: self.n - s0], off=s0 - f0 * self.HOP)
        p = np.abs(Z) ** 2
        self.used = True
        k = min(p.shape[2], self.nfr - f0)             # later frames are never used
        C = self.CHUNK
        for c in range(f0 // C, (f0 + k - 1) // C + 1):
            lo, hi = max(f0, c * C), min(f0 + k, (c + 1) * C)
            self._chunk(c)[:, :, lo - c * C:hi - c * C] += p[:, :, lo - f0:hi - f0]

    def _frames(self, out: np.ndarray, a: int, b: int) -> np.ndarray:
        """STFT frames a..b-1 of the mix, as the whole-piece stft (boundary zeros, padded) gives them."""
        N, H = self.NPER, self.HOP
        s, e = a * H - N // 2, (b - 1) * H + N // 2
        seg = np.zeros((2, e - s))
        lo, hi = max(0, s), min(self.n, e)
        seg[:, lo - s:hi - s] = out[lo:hi].T
        return self._frames_of(seg)

    def apply(self, out: np.ndarray) -> np.ndarray:
        """Steer the mix's band powers towards P. Works on `out` in place (and returns it)."""
        try:
            if not self.used or self.count < 2:
                return out
            return self._apply(out)
        finally:
            self.close()

    def _apply(self, out: np.ndarray) -> np.ndarray:
        from scipy import fft as sp_fft
        from scipy import signal
        from scipy.ndimage import uniform_filter1d
        # B >= 2: a block's output is written back after the NEXT block has read the mix (it reads 2 frames back)
        N, H, B, nfr, n = self.NPER, self.HOP, max(2, self.BLOCK), self.nfr, self.n
        assert out.shape == (n, 2)
        # pass 1: the gain floor follows the loudest bin of the whole mix. max(|Z|^2) = max(|Z|)^2 exactly
        # (rounding a square is monotonic), one square instead of one per bin
        amax = 0.0
        for F0 in range(0, nfr, B):
            amax = max(amax, float(np.abs(self._frames(out, F0, min(nfr, F0 + B))).max()))
        eps = 1e-12 + 1e-9 * float(np.float64(amax) ** 2)
        # pass 2: gains and overlap-add, block by block (istft's arithmetic, in frame order)
        win = signal.get_window("hann", N)
        wsum, w2 = win.sum(), win ** 2
        tP = np.zeros((N // 2 + 1, 2))
        tS = np.zeros((N // 2 + 1, 2))
        carry, ncarry = np.zeros((2, N - H)), np.zeros(N - H)
        pend = None                                       # finished output the next block still reads
        for F0 in range(0, nfr, B):
            F1 = min(nfr, F0 + B)
            a, b = max(0, F0 - 2), min(nfr, F1 + 1)       # the smoothing needs frames f-2..f+1
            Z = self._frames(out, a, b)
            if pend is not None:
                out[pend[0]:pend[1]] = pend[2]
            Sf = uniform_filter1d(np.abs(Z) ** 2, 3, axis=0, mode="nearest")
            Pf = uniform_filter1d(self._read(a, b), 3, axis=0, mode="nearest")
            Ps = np.empty(Pf.shape[:2] + (F1 - F0,))
            Ss = np.empty(Ps.shape)
            _running3(Pf, a, F0, F1, nfr, tP, Ps)
            _running3(Sf, a, F0, F1, nfr, tS, Ss)
            gdb = 10 * np.log10((Ps + eps) / (Ss + eps))
            gdb = np.clip(gdb, -6.0, 9.0)
            g = 10 ** (gdb / 20.0)
            Zg = Z[:, :, F0 - a:F1 - a] * g + 0j
            xs = sp_fft.irfft(np.transpose(Zg, [1, 0, 2]), axis=-2, n=N)[..., :N, :]
            xs *= wsum
            L = (F1 - F0) * H + N - H                     # padded samples F0*H .. (F1-1)*H + N
            acc, nrm = np.zeros((2, L)), np.zeros(L)
            acc[:, :N - H], nrm[:N - H] = carry, ncarry
            for k in range(F1 - F0):
                acc[:, k * H:k * H + N] += xs[..., k] * win
                nrm[k * H:k * H + N] += w2
            carry, ncarry = acc[:, L - (N - H):].copy(), nrm[L - (N - H):].copy()
            m = L if F1 == nfr else (F1 - F0) * H         # finished: no later frame reaches them
            t0 = F0 * H - N // 2                          # padded -> output sample (istft's boundary cut)
            lo, hi = max(0, t0), min(n, t0 + m)
            y = acc[:, lo - t0:hi - t0] / np.where(nrm[lo - t0:hi - t0] > 1e-10, nrm[lo - t0:hi - t0], 1.0)
            pend = (lo, hi, y.T) if hi > lo else None
        if pend is not None:
            out[pend[0]:pend[1]] = pend[2]
        return out
