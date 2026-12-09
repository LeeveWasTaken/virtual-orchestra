"""Verification as streaming accumulators: the measurements of core.analysis and of the loop mixer's report, taken
chunk by chunk while the audio is written, in memory that does not grow with the piece (beyond a few bytes per
100 ms).

  KBlocks        K-weighted power in 100 ms blocks: short-term and momentary loudness curves (core.analysis.
                 loudness_curve), loudness per section
  ClickScan      core.analysis.find_clicks (isolated HF spikes), the same hits as the whole-buffer function
  Welch          scipy.signal.welch (8192, Hann, 50 %): band balance, spectral centroid, energy shares
  Spectrogram    a log-frequency spectrogram picture with at most `max_cols` columns, whatever the length
  SignalStats    one signal's bundle: integrated loudness (stream_dsp.LoudnessMeter, = pyloudnorm), true peak
                 (stream_dsp.TruePeakStream, = core.analysis.true_peak_db), sample peak, end level, and the
                 accumulators above as asked for
  limiter_worst  where the limiter works hardest (the loop mixer's `limiter_worst`), from the gain file
Every accumulator is fed by one thread at a time; different accumulators may be fed from different threads.
`test_stream_mix.py verify` checks each one against the whole-buffer function.
"""
from __future__ import annotations

import numpy as np
import scipy.fft as sfft
from scipy import signal

from stream_dsp import SR, LoudnessMeter, StreamSos, TruePeakStream, kweight_sos

from core.analysis import BANDS  # noqa: E402


def _db10(x: float, floor: float = 1e-30) -> float:
    return float(10 * np.log10(max(float(x), floor)))


def _mono(x: np.ndarray) -> np.ndarray:
    """core.dsp.to_mono (x.mean(axis=1)) for stereo, bit for bit, without numpy's slow reduction over two columns."""
    return x if x.ndim == 1 else (x[:, 0] + x[:, 1]) * 0.5


# ------------------------------------------------------------------------------------------ loudness over time
class KBlocks:
    """K-weighted power (the filter of core.analysis._kweight, channels summed) in blocks of 100 ms, and summed
    over each section. Windows of whole blocks give core.analysis.loudness_curve's values (to float rounding:
    block sums instead of differences of a cumulative sum) whenever window and hop are multiples of 100 ms."""

    def __init__(self, sections: list | None = None, sr: int = SR):
        self.sr = sr
        self.B = int(0.1 * sr)
        self.kw = StreamSos(kweight_sos(sr))
        self.rem = np.zeros(0)
        self.blocks: list[np.ndarray] = []
        self.pos = 0
        self.sections = [(s["name"], max(0, int(s["start"] * sr)), int(min(s["end"], 1e12) * sr)) for s in (sections or [])]
        self.sec_sum = [0.0] * len(self.sections)
        self.sec_n = [0] * len(self.sections)

    def push(self, x: np.ndarray) -> None:
        n = len(x)
        y = self.kw(x)
        z = y[:, 0] * y[:, 0] + y[:, 1] * y[:, 1]                  # = (y ** 2).sum(axis=1), bit for bit
        for k, (_, a, b) in enumerate(self.sections):
            lo, hi = max(a, self.pos) - self.pos, min(b, self.pos + n) - self.pos
            if hi > lo:
                self.sec_sum[k] += float(z[lo:hi].sum())
                self.sec_n[k] += hi - lo
        self.pos += n
        z = np.concatenate([self.rem, z]) if len(self.rem) else z
        nb = len(z) // self.B
        if nb:
            self.blocks.append(z[:nb * self.B].reshape(nb, self.B).sum(axis=1))
        self.rem = z[nb * self.B:].copy()

    def block_sums(self) -> np.ndarray:
        return np.concatenate(self.blocks) if self.blocks else np.zeros(0)

    def curve(self, win: float = 3.0, hop: float = 0.5) -> tuple[np.ndarray, np.ndarray]:
        """(window centres s, loudness LUFS): loudness_curve(x, win, hop) for win and hop in whole 100 ms."""
        wb, hb = int(round(win * 10)), int(round(hop * 10))
        s = self.block_sums()
        if len(s) < wb:
            s = np.concatenate([s, np.zeros(wb - len(s))])
        c = np.concatenate([[0.0], np.cumsum(s)])
        starts = np.arange(0, len(s) - wb + 1, hb)
        ms = (c[starts + wb] - c[starts]) / (wb * self.B)
        return (starts * self.B + wb * self.B / 2) / self.sr, -0.691 + 10 * np.log10(np.maximum(ms, 1e-20))

    def section_lufs(self) -> dict:
        """Ungated K-weighted loudness of each section (the loop mixer's `energy_lufs` of the section's samples)."""
        return {name: (-0.691 + _db10(self.sec_sum[k] / self.sec_n[k], 1e-20) if self.sec_n[k] else -120.0)
                for k, (name, _, _) in enumerate(self.sections)}


# ------------------------------------------------------------------------------------------ clicks
class ClickScan:
    """core.analysis.find_clicks for a stream: 1 ms frames of the signal above 3 kHz (sosfilt, carried state); a
    frame is a hit when its energy exceeds the second-loudest frame within +-60 ms (centre +-3 ms left out) by
    threshold_db and is above floor_db. A frame is judged once the 60 frames after it are known; the ends are
    padded with the edge frame as numpy.pad(mode="edge") does. finish() returns [(time_s, dB), ...]."""

    def __init__(self, sr: int = SR, threshold_db: float = 15.0, floor_db: float = -70.0, hf_hz: float = 3000.0):
        self.sr, self.thr, self.floor = sr, threshold_db, floor_db
        self.hp = StreamSos(signal.butter(4, hf_hz, "high", fs=sr, output="sos"), channels=None)
        self.w = int(0.001 * sr)
        self.rem = np.zeros(0)
        self.buf = np.zeros(0)                 # frame energies [first unjudged frame - 60, ...)
        self.i0 = 0                            # index of the first unjudged frame
        self.nf = 0
        self.last = -10
        self.out: list[tuple[float, float]] = []
        fp = np.ones(121, dtype=bool)
        fp[57:64] = False
        self.fp = fp

    def push(self, x: np.ndarray) -> None:
        h = self.hp(_mono(x))
        h = np.concatenate([self.rem, h]) if len(self.rem) else h
        k = len(h) // self.w
        self.rem = h[k * self.w:].copy()
        if not k:
            return
        fr = (h[:k * self.w].reshape(k, self.w) ** 2).mean(axis=1) + 1e-20
        if self.nf == 0:
            self.buf = np.full(60, fr[0])
        self.buf = np.concatenate([self.buf, fr])
        self.nf += k
        self._judge(len(self.buf) - 120)

    def _judge(self, count: int) -> None:
        for c0 in range(0, max(count, 0), 20000):
            c = min(20000, count - c0)
            seg = self.buf[c0:c0 + c + 120]
            win = np.lib.stride_tricks.sliding_window_view(seg, 121)[:, self.fp]
            ref = np.partition(win, -2, axis=1)[:, -2]
            fr = seg[60:60 + c]
            ex = 10 * np.log10(fr / (ref + 1e-20))
            lvl = 10 * np.log10(fr)
            for j in np.nonzero((ex > self.thr) & (lvl > self.floor))[0]:
                i = self.i0 + c0 + int(j)
                if i - self.last > 5:
                    self.out.append((i * self.w / self.sr, float(ex[j])))
                self.last = i
        if count > 0:
            self.buf = self.buf[count:].copy()
            self.i0 += count

    def finish(self) -> list[tuple[float, float]]:
        if self.nf < 60:
            return []
        self.buf = np.concatenate([self.buf, np.full(60, self.buf[-1])])
        self._judge(len(self.buf) - 120)
        return self.out


def classify_clicks(hits: list, onsets: list, tol: float = 0.015) -> dict:
    """The loop mixer's clicks_periodic(periodic=False): a hit within tol of a note onset is an attack, any other is
    isolated. onsets = [(start_s, track, instrument, articulation), ...]."""
    ts = np.array(sorted(o[0] for o in onsets)) if onsets else np.zeros(0)
    attack, isolated = [], []
    for t, d in hits:
        near = []
        if len(ts):
            a, b = np.searchsorted(ts, t - tol, "left"), np.searchsorted(ts, t + tol, "right")
            if b > a:
                near = [o for o in onsets if abs(o[0] - t) <= tol]
        (attack if near else isolated).append({"t": round(t, 3), "db": round(d, 1),
                                               "near": sorted({f"{o[1]}:{o[3]}" for o in near})[:4]})
    return {"isolated": len(isolated), "at_note_onsets": len(attack), "isolated_list": isolated[:20],
            "onset_list": attack[:20]}


# ------------------------------------------------------------------------------------------ spectrum
class Welch:
    """scipy.signal.welch(mono, sr, nperseg=8192) for a stream (Hann, 50 % overlap, constant detrend, density
    scaling, mean of the segments; a last partial segment is dropped, as welch does)."""

    def __init__(self, nperseg: int = 8192, sr: int = SR):
        self.n, self.hop, self.sr = nperseg, nperseg // 2, sr
        self.win = signal.get_window("hann", nperseg)
        self.buf = np.zeros(0)
        self.P = np.zeros(nperseg // 2 + 1)
        self.count = 0

    def push(self, x: np.ndarray) -> None:
        m = _mono(x)
        buf = np.concatenate([self.buf, m]) if len(self.buf) else m
        k = (len(buf) - self.n) // self.hop + 1 if len(buf) >= self.n else 0
        for k0 in range(0, k, 64):
            k1 = min(k, k0 + 64)
            seg = np.lib.stride_tricks.sliding_window_view(buf[k0 * self.hop:(k1 - 1) * self.hop + self.n], self.n)[::self.hop]
            seg = (seg - seg.mean(axis=1, keepdims=True)) * self.win
            X = sfft.rfft(seg, axis=1)
            self.P += (X.real ** 2 + X.imag ** 2).sum(axis=0)
        self.count += k
        self.buf = buf[k * self.hop:].copy()

    def result(self) -> tuple[np.ndarray, np.ndarray]:
        f = np.fft.rfftfreq(self.n, 1 / self.sr)
        p = self.P / max(self.count, 1) / (self.sr * (self.win ** 2).sum())
        p[1:-1] *= 2.0
        return f, p

    def band_balance(self) -> dict:
        """core.analysis.band_balance: share of energy per band, dB."""
        f, p = self.result()
        tot = p.sum() + 1e-30
        return {k: float(10 * np.log10(p[(f >= a) & (f < b)].sum() / tot + 1e-30)) for k, (a, b) in BANDS.items()}

    def share_db(self, lo: float, hi: float) -> float:
        f, p = self.result()
        if not p.any():
            return -120.0
        return _db10(p[(f >= lo) & (f < hi)].sum() / (p.sum() + 1e-30), 1e-20)

    def darkness(self) -> dict:
        """The loop mixer's `darkness`: spectral centroid (Hz) and the share of energy above 2 and 4 kHz (%)."""
        f, p = self.result()
        return {"centroid_hz": float((f * p).sum() / (p.sum() + 1e-30)),
                "above_2k_pct": 100 * 10 ** (self.share_db(2000, 24000) / 10),
                "above_4k_pct": 100 * 10 ** (self.share_db(4000, 24000) / 10)}


class Spectrogram:
    """A spectrogram of the whole stream in a picture of bounded size: Hann frames of `nperseg` every `hop`
    samples; consecutive frames are averaged (power) into at most `max_cols` columns, so a 30-minute movement costs
    the same memory (max_cols x (nperseg/2 + 1) float32) as a 2-minute piece. n_total must be known up front."""

    def __init__(self, n_total: int, nperseg: int = 4096, hop: int = 1024, max_cols: int = 3000, sr: int = SR):
        self.n, self.hop, self.sr = nperseg, hop, sr
        frames = max(1, (n_total - nperseg) // hop + 1)
        self.group = max(1, -(-frames // max_cols))
        self.cols = np.zeros((-(-frames // self.group), nperseg // 2 + 1), dtype=np.float32)
        self.win = signal.get_window("hann", nperseg)
        self.buf = np.zeros(0)
        self.k = 0                             # frames seen
        self.acc = np.zeros(nperseg // 2 + 1)
        self.acc_n = 0

    def push(self, x: np.ndarray) -> None:
        m = _mono(x)
        buf = np.concatenate([self.buf, m]) if len(self.buf) else m
        k = (len(buf) - self.n) // self.hop + 1 if len(buf) >= self.n else 0
        for k0 in range(0, k, 128):
            k1 = min(k, k0 + 128)
            seg = np.lib.stride_tricks.sliding_window_view(buf[k0 * self.hop:(k1 - 1) * self.hop + self.n], self.n)[::self.hop]
            X = sfft.rfft(seg * self.win, axis=1)
            P = X.real ** 2 + X.imag ** 2
            for j in range(k1 - k0):
                self.acc += P[j]
                self.acc_n += 1
                self.k += 1
                if self.acc_n == self.group:
                    self._close()
        self.buf = buf[k * self.hop:].copy()

    def _close(self) -> None:
        c = (self.k - 1) // self.group
        if self.acc_n and c < len(self.cols):
            self.cols[c] = self.acc / self.acc_n
        self.acc[:] = 0.0
        self.acc_n = 0

    def result(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(column centre times s, frequencies Hz, level dB (frequencies, columns)); magnitude scaling as
        scipy.signal.spectrogram(mode="magnitude") (its default, density: |X| / sqrt(sr * sum(window^2)))."""
        if self.acc_n:
            self._close()
        ncol = min(len(self.cols), -(-self.k // self.group)) if self.k else 0
        t = (np.arange(ncol) * self.group * self.hop + (self.group - 1) * self.hop / 2 + self.n / 2) / self.sr
        f = np.fft.rfftfreq(self.n, 1 / self.sr)
        mag = np.sqrt(self.cols[:ncol].T.astype(np.float64) / (self.sr * (self.win ** 2).sum()))
        return t, f, 20 * np.log10(mag + 1e-10)


def spectrogram_png(spec: Spectrogram, momentary: tuple, path, title: str = "", fmax: float = 16000.0,
                    marks: list | None = None, seconds: float | None = None) -> None:
    """core.analysis.spectrogram_png's picture from the accumulators: the spectrogram and the momentary loudness
    (400 ms) under it; marks = [(t_s, label), ...] (section starts)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    t, f, S = spec.result()
    dur = seconds if seconds is not None else (float(t[-1]) if len(t) else 1.0)
    fig, ax = plt.subplots(2, 1, figsize=(max(10, min(28, dur * 0.6)), 7), gridspec_kw={"height_ratios": [4, 1]}, sharex=True)
    if len(t) > 1:
        vmax = float(S.max())
        ax[0].pcolormesh(t, f, S, shading="auto", cmap="magma", vmin=vmax - 90, vmax=vmax)
    ax[0].set_yscale("symlog", linthresh=200)
    ax[0].set_ylim(30, fmax)
    ax[0].set_ylabel("Hz")
    ax[0].set_title(title)
    tt, lk = momentary
    if len(tt):
        ax[1].plot(tt, lk, color="#B08A3C", lw=1)
        ax[1].set_ylim(max(-70, float(lk.max()) - 50), float(lk.max()) + 3)
    ax[1].set_ylabel("LUFS (M)")
    ax[1].set_xlabel("s")
    ax[1].grid(alpha=0.3)
    for tm, label in (marks or []):
        for a in ax:
            a.axvline(tm, color="#6FC7BF", lw=0.8, alpha=0.7)
        ax[0].text(tm, fmax * 0.8, label, color="#E6DCC3", fontsize=8, rotation=90, va="top")
    fig.tight_layout()
    fig.savefig(path, dpi=90)
    plt.close(fig)


def loudness_png(path, curves: dict, sections: list, title: str) -> None:
    """The loop mixer's loudness plot: short-term (3 s) loudness of the master and the stems over time."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(14, 5))
    palette = ["#8e44ad", "#2e86c1", "#17a589", "#d4ac0d", "#ca6f1e", "#c0392b", "#7f8c8d", "#27ae60", "#e84393", "#34495e"]
    top = -100.0
    k = 0
    for name, (t, l) in curves.items():
        if not len(t):
            continue
        master = name == "master"
        ax.plot(t, l, lw=2.2 if master else 1.1, color="#1f1f1f" if master else palette[k % len(palette)], label=name,
                alpha=1.0 if master else 0.85)
        k += 0 if master else 1
        top = max(top, float(np.max(l)))
    for s in sections:
        ax.axvline(s["start"], color="#888", lw=0.8, ls="--")
        ax.text(s["start"] + 0.3, top + 1.5, s["name"], fontsize=9, color="#444")
    ax.set_ylim(top - 40, top + 4)
    ax.set_xlabel("s")
    ax.set_ylabel("short-term loudness, LUFS (3 s)")
    ax.set_title(title)
    ax.grid(alpha=0.3)
    ax.legend(loc="lower right", ncol=7, fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=90)
    plt.close(fig)


# ------------------------------------------------------------------------------------------ one signal's bundle
class SignalStats:
    """Everything measured on one signal (a share, a stem or the master) while it streams by. `full` adds the
    master's spectrum, spectrogram and per-section loudness."""

    def __init__(self, n_total: int, true_peak: bool = False, curves: bool = False, clicks: bool = False,
                 full: bool = False, sections: list | None = None, sr: int = SR):
        self.n, self.sr = n_total, sr
        self.pos = 0
        self.peak = 0.0
        self.meter = LoudnessMeter(2, sr)
        self.tp = TruePeakStream(n_total) if true_peak else None
        self.kb = KBlocks(sections if full else None, sr) if (curves or full) else None
        self.clicks = ClickScan(sr) if clicks else None
        self.welch = Welch(8192, sr) if full else None
        self.spec = Spectrogram(n_total, sr=sr) if full else None
        self.tail = np.zeros((0, 2))           # the last 50 ms, for the level the file ends at
        self.tail_n = int(0.05 * sr)

    def _basic(self, x: np.ndarray) -> None:
        n = len(x)
        self.pos += n
        if x.any():
            self.peak = max(self.peak, float(x.max()), -float(x.min()))
        self.tail = x[-self.tail_n:].copy() if n >= self.tail_n else np.concatenate([self.tail, x])[-self.tail_n:]

    def tasks(self, x: np.ndarray) -> list:
        """The chunk's work as separate callables, one per accumulator (each may run on another thread), without
        the true peak: call true_peak(x, pool) for that."""
        if len(x) == 0:
            return []
        acc = [self.meter, self.kb, self.clicks, self.welch, self.spec]
        return [lambda: self._basic(x)] + [(lambda a=a: a.push(x)) for a in acc if a is not None]

    def true_peak(self, x: np.ndarray, pool=None) -> None:
        if self.tp is not None and len(x):
            self.tp.push(x, pool)

    def push(self, x: np.ndarray) -> None:
        for t in self.tasks(x):
            t()
        self.true_peak(x)

    def result(self, onsets: list | None = None) -> dict:
        """Close the accumulators and return the measurements (plain floats)."""
        out = {"frames": self.pos, "peak_dbfs": float(20 * np.log10(max(self.peak, 1e-10))),
               "lufs_integrated": self.meter.finish() if self.peak > 0 else -120.0,
               "end_level_dbfs": _db10(float(np.mean(self.tail ** 2)) if len(self.tail) else 0.0, 1e-20)}
        if self.tp is not None:
            self.tp.finish()
            out["true_peak_dbtp"] = self.tp.db()
        if self.kb is not None:
            t3, l3 = self.kb.curve(3.0, 0.5)
            tm, lm = self.kb.curve(0.4, 0.1)
            out["short_term_max_lufs"] = float(l3.max())
            out["momentary_max_lufs"] = float(lm.max())
            out["activity"] = float(np.mean(lm > -50.0))
        if self.clicks is not None:
            hits = self.clicks.finish()
            out["clicks"] = classify_clicks(hits, onsets) if onsets is not None else \
                {"unclassified": len(hits), "list": [{"t": round(t, 3), "db": round(d, 1)} for t, d in hits[:20]]}
        if self.welch is not None:
            out["band_balance"] = self.welch.band_balance()
            out["darkness"] = self.welch.darkness()
        return out


# ------------------------------------------------------------------------------------------ limiter report
def limiter_worst(read, n: int, sr: int = SR, count: int = 6, block: int = 4800) -> list[dict]:
    """The loop mixer's `limiter_worst` without holding the gain curve: up to `count` times the place of the
    deepest gain reduction (stop above -0.5 dB), each time silencing +-0.5 s around it. read(s0, s1) returns the
    limiter gain in dB for that range (the scratch file). Block minima find the place; only the blocks a silenced
    range cuts are read again."""
    nb = -(-n // block)
    mins, args = np.zeros(nb), np.zeros(nb, dtype=np.int64)
    for b0 in range(0, nb, 512):
        b1 = min(nb, b0 + 512)
        g = read(b0 * block, min(n, b1 * block))
        for b in range(b0, b1):
            seg = g[(b - b0) * block:(b - b0 + 1) * block]
            j = int(np.argmin(seg))
            mins[b], args[b] = seg[j], b * block + j
    cut: list[tuple[int, int]] = []
    worst = []
    for _ in range(count):
        b = int(np.argmin(mins))
        if mins[b] > -0.5:
            break
        i = int(args[b])
        worst.append({"t": round(i / sr, 3), "gr_db": round(float(-mins[b]), 2)})
        lo, hi = max(0, i - sr // 2), min(n, i + sr // 2)
        cut.append((lo, hi))
        for bb in range(lo // block, min(nb, (hi - 1) // block + 1)):
            s0, s1 = bb * block, min(n, (bb + 1) * block)
            seg = read(s0, s1).copy()
            for a, c in cut:
                if c > s0 and a < s1:
                    seg[max(a, s0) - s0:min(c, s1) - s0] = 0.0
            j = int(np.argmin(seg))
            mins[bb], args[bb] = seg[j], s0 + j
    return worst
