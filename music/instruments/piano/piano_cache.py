"""The disk cache of the newer pianos (piano_kawai, piano_upright): music/.cache/piano/<model>_*.npy.

Every file name carries a hash of what it was made from: the source file, the parameters measured in calibration
(tuning, onset, side gain), the limits below, and CODE = the content of THIS file and of core/resample.py. Change
the code that fills the cache and every key changes (CLAUDE.md: disk caches must follow the code). The Steinway's
cache (piano_lib.py, version tag "p3") is separate and is not touched by anything here.

  sample   one recording: 44.1 -> 48 kHz and re-tuned in ONE windowed-sinc pass, cut so that its onset sits
           PRE_ROLL after the start, side signal scaled (stereo evenness), DC removed, capped with a natural fade.
           Where calibration asks for it: the first partial moved onto the string's own partial series
           (fund_fix), everything above the last frequency at which the strike rises out of the recording's own
           noise removed (noise_fc: soft recordings are played 15..30 dB up), the rumble of a bass release under
           its note's sixth partial removed (hp).
  ring     the sympathetic ring of one recording (sustain pedal down): its STRIKE (the first tens of ms) through a
           synthetic bank of all the piano's open strings (resonance(), our own synthesis), stored at 24 kHz as
           float16.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy import signal

_MUSIC = Path(__file__).resolve().parents[2]
if str(_MUSIC) not in sys.path:
    sys.path.insert(0, str(_MUSIC))

from core import SR  # noqa: E402
from core.paths import cache_dir, library  # noqa: E402
from core.resample import resample  # noqa: E402

SRC_SR = 44100
PRE_ROLL = 0.003                      # s kept before the onset (first sample above 10 % of the peak)
CAP = {"sus": 16.0, "rel": 2.0}       # s kept; a piano note held past ~12 s is rare and far down
END_FADE = {"sus": 4.0, "rel": 0.25}  # s of extra exponential fade (-30 dB) into the cap
RING_SR = 24000                       # the ring is slow and dull: half rate, float16
RING_LEN = 6.0                        # s of the string bank's response
RING_CAP = 8.0                        # s of ring kept per recording
RING_STRIKE = 0.05                    # s: time constant of the window that takes the strike out of a recording
RING_CLEAR = 4                        # the ring is taken out around this many of the note's own first partials


def _code() -> str:
    h = hashlib.sha1()
    for p in (Path(__file__), _MUSIC / "core" / "resample.py"):
        h.update(p.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:10]


CODE = _code()


def _name(model: str, tag: str, *parts) -> Path:
    h = hashlib.sha1("|".join(str(p) for p in parts + (CODE,)).encode()).hexdigest()[:16]
    return cache_dir("piano") / f"{model}_{tag}_{h}.npy"


def read_src(lib: str, rel: str) -> np.ndarray:
    x, sr = sf.read(str(library(lib) / rel), dtype="float32", always_2d=True)
    assert sr == SRC_SR, (rel, sr)
    if x.shape[1] == 1:
        x = np.repeat(x, 2, axis=1)
    return x[:, :2]


def onset_index(x: np.ndarray) -> int:
    """First sample whose magnitude (mono sum) passes 10 % of the file's peak: the hammer's arrival."""
    m = np.abs(x.mean(axis=1))
    return int(np.argmax(m > 0.1 * m.max()))


def side_gain_for(x: np.ndarray, floor: float = 0.3) -> float:
    """Gain (<= 1) on the side signal that lifts the inter-channel correlation of the first 2 s to `floor`.
    These are spaced pairs: on some keys the strongest partial arrives out of phase at the two microphones, the
    channels are anti-correlated (down to -0.7), and such a key loses up to 6 LU in mono and 3.7 LU at the mixer's
    seat (pan, width 0.7), key by key. 1.0 where the correlation is already above the floor."""
    seg = np.asarray(x[: 2 * SRC_SR], dtype=np.float64)
    m, s = 0.5 * (seg[:, 0] + seg[:, 1]), 0.5 * (seg[:, 0] - seg[:, 1])
    em, es, c = float(m @ m), float(s @ s), float(m @ s)

    def corr(g: float) -> float:
        return (em - g * g * es) / np.sqrt(max((em + g * g * es) ** 2 - 4 * g * g * c * c, 1e-30))
    if corr(1.0) >= floor:
        return 1.0
    a, b = 0.0, 1.0
    for _ in range(30):
        mid = 0.5 * (a + b)
        if corr(mid) >= floor:
            a = mid
        else:
            b = mid
    return round(a, 4)


def shift_fundamental(x: np.ndarray, f0: float, cents: float, onset: int) -> np.ndarray:
    """Move the first partial by `cents` and nothing else: the band 0.62..1.45 f0 (raised-cosine edges 0.12 f0
    wide) is taken out as an analytic signal, turned by a slow rotation (f0 (2^(cents/1200) - 1) Hz, a fraction
    of a hertz, zero at the onset) and put back. On short bass strings over a small soundboard the first partial
    sits 5..16 cents under the series k f0 sqrt(1 + B k^2) of all the others; tuned by ear (the series) the note is
    right, but a meter that reads the first partial calls it flat. Magnitudes and envelopes do not change."""
    n = len(x)
    N = 1 << int(np.ceil(np.log2(n)))
    f = np.fft.fftfreq(N, 1.0 / SRC_SR)
    lo, hi, w = 0.62 * f0, 1.45 * f0, 0.12 * f0
    up = np.clip((f - (lo - w / 2)) / w, 0.0, 1.0)
    dn = np.clip(((hi + w / 2) - f) / w, 0.0, 1.0)
    mask = (0.5 - 0.5 * np.cos(np.pi * up)) * (0.5 - 0.5 * np.cos(np.pi * dn)) * (f > 0)
    rot = np.exp(2j * np.pi * f0 * (2.0 ** (cents / 1200.0) - 1.0) * (np.arange(n) - onset) / SRC_SR)
    y = np.array(x, dtype=np.float64)
    for c in range(y.shape[1]):
        b = np.fft.ifft(2.0 * mask * np.fft.fft(y[:, c], N))[:n]
        y[:, c] += (b * rot).real - b.real
    return y.astype(np.float32)


def prepared(s: dict) -> np.ndarray:
    """The source recording with the corrections calibration asked for (first partial, side gain)."""
    x = read_src(s["lib"], s["file"])
    if s.get("fund_fix"):
        x = shift_fundamental(x, 440.0 * 2.0 ** ((s["key"] - 69) / 12.0), float(s["fund_fix"]), int(s["onset"]))
    g = float(s["side_gain"])
    if g < 1.0:
        m, sd = 0.5 * (x[:, 0] + x[:, 1]), 0.5 * (x[:, 0] - x[:, 1]) * g
        x = np.stack([m + sd, m - sd], axis=1)
    for kind, fc in (("low", float(s.get("noise_fc") or 0.0)), ("high", float(s.get("hp") or 0.0))):
        if 0.0 < fc < 0.45 * SRC_SR:        # zero phase, 24 dB/oct: nothing moves in time
            x = signal.sosfiltfilt(signal.butter(2, fc, kind, fs=SRC_SR, output="sos"), x, axis=0).astype(np.float32)
    return x


def noise_cutoff(x: np.ndarray, onset: int, f0: float) -> float:
    """Where a recording's strike sinks into its own noise: the highest frequency (third-octave steps) at which
    the envelope of the strike's spectrum (first 0.5 s) still stands 10 dB over the noise (30th percentile over
    time of the spectrum in the second half of the file, digital silence left out), times 1.3. 0.0 = the strike
    is above the noise all the way up (or the file is too short to tell): leave it alone. Never under
    max(1.2 kHz, 4 f0)."""
    m = x.mean(axis=1).astype(np.float64)
    n = len(m)
    if n < int(2.5 * SRC_SR):
        return 0.0
    f, S = signal.welch(m[onset:onset + SRC_SR // 2], SRC_SR, nperseg=4096)
    late = m[max(n // 2, onset + SRC_SR):n - int(0.2 * SRC_SR)]
    fr = [late[i:i + 16384] for i in range(0, len(late) - 16384, 8192)]
    fr = [q for q in fr if np.mean(q ** 2) > 1e-11]
    if len(fr) < 3:
        return 0.0
    N = np.percentile(np.array([signal.welch(q, SRC_SR, nperseg=4096)[1] for q in fr]), 30, axis=0)
    last = 0.0
    for c in 500.0 * 2.0 ** (np.arange(0, 16) / 3.0):          # 500 Hz .. 16 kHz
        band = (f >= c / 2 ** (1 / 6)) & (f < c * 2 ** (1 / 6))
        if 10 * np.log10(S[band].max() / (np.median(N[band]) + 1e-30) + 1e-30) > 10.0:
            last = c * 2 ** (1 / 6)
    fc = max(1.3 * last, 1200.0, 4.0 * f0)
    return 0.0 if fc > 14000.0 else round(fc, 0)


def sample_path(model: str, s: dict) -> Path:
    return _name(model, f"{s['set']}_{s['key']}_vl{s['vl']}", s["lib"], s["file"], f"{s['tune_cents']:.3f}",
                 s["onset"], f"{s['side_gain']:.4f}", f"{float(s.get('fund_fix') or 0.0):.2f}",
                 f"{float(s.get('noise_fc') or 0.0):.0f}", f"{float(s.get('hp') or 0.0):.0f}", CAP[s["set"]],
                 END_FADE[s["set"]], PRE_ROLL)


def build_sample(model: str, s: dict) -> Path:
    """s: {"set", "key", "vl", "lib", "file", "tune_cents" (+ raises the pitch), "onset" (source sample),
    "side_gain", "fund_fix" (cents, 0 = none), "noise_fc" and "hp" (Hz, 0 = none)}. Returns the cached file (float32, 48 kHz stereo), building it if it is not there."""
    cp = sample_path(model, s)
    if cp.exists():
        return cp
    x = prepared(s)
    start = max(0.0, s["onset"] - PRE_ROLL * SRC_SR)
    step = (SRC_SR / SR) * 2.0 ** (s["tune_cents"] / 1200.0)
    cap = CAP[s["set"]]
    n_out = int(min(cap * SR, np.floor((len(x) - 1 - start) / step)))
    y = resample(x, step, out_len=n_out, start=start).astype(np.float64)
    y -= y.mean(axis=0, keepdims=True) * (np.abs(y.mean(axis=0)) > 1e-5)
    nf = min(len(y), int(END_FADE[s["set"]] * SR))
    if nf > 0:
        t = np.linspace(0.0, 1.0, nf)
        y[-nf:] *= (10 ** (-30 * t / 20))[:, None]
        z = min(nf, int(0.02 * SR))
        y[-z:] *= (0.5 + 0.5 * np.cos(np.pi * np.arange(z) / z))[:, None]
    z = min(len(y), int(0.0005 * SR))                 # the cut before the onset: half a millisecond up from zero
    y[:z] *= (0.5 - 0.5 * np.cos(np.pi * np.arange(z) / z))[:, None]
    tmp = cp.with_suffix(".tmp.npy")
    np.save(tmp, y.astype(np.float32))
    tmp.replace(cp)
    return cp


# ------------------------------------------------------------------------------------------------ pedal ring
def resonance(spec: dict) -> np.ndarray:
    """The response of all the open strings of a piano to an impulse at the bridge (sustain pedal down): for every
    key 21..108 its partials f = p f0 sqrt(1 + B p^2) up to `fmax`, each an exponentially decaying sinusoid with a
    seeded random phase and a few cents of mistuning (no two strings of a piano agree exactly), slower in the bass
    and for low partials. (n, 2) at RING_SR, the two channels with independent phases. Our own synthesis.
    spec: {"seed", "B": [[key, B], ...], "t60": [[key, s], ...], "fmax", "tilt", "mistune_cents"}."""
    cp = _name("ring", "bank", sorted(spec.items()), RING_SR, RING_LEN)
    if cp.exists():
        return np.load(cp)
    rng = np.random.default_rng(int(spec["seed"]))
    n = int(RING_LEN * RING_SR)
    t = np.arange(n) / RING_SR
    bk, bv = zip(*spec["B"])
    tk, tv = zip(*spec["t60"])
    out = np.zeros((n, 2))
    for key in range(21, 109):
        f0 = 440.0 * 2.0 ** ((key - 69) / 12.0)
        B = float(np.exp(np.interp(key, bk, np.log(bv))))
        t60 = float(np.interp(key, tk, tv))
        p = np.arange(1, 41, dtype=float)
        f = p * f0 * np.sqrt(1.0 + B * p * p)
        p, f = p[f < spec["fmax"]], f[f < spec["fmax"]]
        f = f * 2.0 ** (rng.uniform(-1.0, 1.0, len(f)) * spec["mistune_cents"] / 1200.0)
        amp = p ** -float(spec["tilt"])
        dec = np.log(1000.0) / (t60 / (1.0 + 0.12 * (p - 1.0)))          # high partials die sooner
        for ch in range(2):
            ph = rng.uniform(0.0, 2 * np.pi, len(f))
            out[:, ch] += (amp[None, :] * np.exp(-dec[None, :] * t[:, None])
                           * np.cos(2 * np.pi * f[None, :] * t[:, None] + ph[None, :])).sum(axis=1)
    out[: int(0.004 * RING_SR)] *= np.linspace(0.0, 1.0, int(0.004 * RING_SR))[:, None]   # strings answer, they do not click
    out /= np.sqrt(np.mean(out[: RING_SR] ** 2))
    tmp = cp.with_suffix(".tmp.npy")
    np.save(tmp, out.astype(np.float32))
    tmp.replace(cp)
    return out


def ring_path(model: str, s: dict, spec: dict) -> Path:
    return _name(model, f"ring_{s['key']}_vl{s['vl']}", sample_path(model, s).name, sorted(spec.items()), RING_SR,
                 RING_LEN, RING_CAP, RING_STRIKE, RING_CLEAR)


def build_ring(model: str, s: dict, spec: dict) -> Path:
    """What the other strings add when the dampers are up: the STRIKE of the cached recording `s` (the recording
    times exp(-t / RING_STRIKE)) through the string bank. The blow at the bridge sets every string of the piano
    ringing, a wash between the note's own partials that outlasts a short note. (The sustained part of the note is
    left out on purpose: through a bank tuned in equal temperament it piled up on string partials a few cents
    beside the note's own and pulled the pitch of soft notes by up to 18 cents.)
    Stored with its peak at 0.5 (float16 at RING_SR keeps 66 dB under every sample value); calibration measures
    it against the strike and stores the gain that sets its level (`ring_norm_db`)."""
    cp = ring_path(model, s, spec)
    if cp.exists():
        return cp
    x = np.load(build_sample(model, s), mmap_mode="r")
    x = np.asarray(x[: int(1.0 * SR)], dtype=np.float64)
    x = x * np.exp(-np.arange(len(x)) / (RING_STRIKE * SR))[:, None]
    lo = signal.resample_poly(x, 1, SR // RING_SR, axis=0)
    h = resonance(spec)
    n = int(RING_CAP * RING_SR)
    y = np.stack([signal.fftconvolve(lo[:, c], h[:, c])[:n] for c in range(2)], axis=1)
    # The wash keeps clear of the note's own first RING_CLEAR partials (+-130 cents, opening over another 50): the
    # strings of the bank are in equal temperament and their upper partials are sharp, so what they leave beside a
    # note's first partials is off it, and it outlasts a short treble note (a meter read 12 cents on D#7 and, with
    # only +-50 cents cleared, 75 cents on C8: the loudest thing left in its search range).
    f0 = 440.0 * 2.0 ** ((s["key"] - 69) / 12.0)
    bk, bv = zip(*spec["B"])
    B = float(np.exp(np.interp(s["key"], bk, np.log(bv))))
    N = 1 << int(np.ceil(np.log2(len(y))))
    f = np.maximum(np.fft.rfftfreq(N, 1.0 / RING_SR), 1e-6)
    mask = np.ones(len(f))
    for k in range(1, RING_CLEAR + 1):
        fk = k * f0 * np.sqrt(1.0 + B * k * k)
        if fk < 0.45 * RING_SR:
            d = np.abs(1200.0 * np.log2(f / fk))
            mask *= np.where(d < 130.0, 0.0, np.where(d < 180.0, 0.5 - 0.5 * np.cos(np.pi * (d - 130.0) / 50.0), 1.0))
    y = np.fft.irfft(np.fft.rfft(y, N, axis=0) * mask[:, None], N, axis=0)[: len(y)]
    nf = min(len(y), int(2.0 * RING_SR))
    y[-nf:] *= (10 ** (-30 * np.linspace(0.0, 1.0, nf) / 20))[:, None]
    z = min(len(y), int(0.02 * RING_SR))
    y[-z:] *= (0.5 + 0.5 * np.cos(np.pi * np.arange(z) / z))[:, None]
    y[:z] *= (0.5 - 0.5 * np.cos(np.pi * np.arange(z) / z))[:, None]
    y *= 0.5 / max(float(np.abs(y).max()), 1e-20)
    tmp = cp.with_suffix(".tmp.npy")
    np.save(tmp, y.astype(np.float16))
    tmp.replace(cp)
    return cp
