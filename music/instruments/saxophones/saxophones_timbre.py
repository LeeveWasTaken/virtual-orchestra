"""Colour of the saxophones: how bright a note is at a pitch and a dynamic, and the filter that puts a recording there.

The recordings give two dynamics per sustained key (and one or two per staccato key), each a single take. Between
them the spectrum changes the way a reed instrument's does: the upper harmonics grow faster than the level
(saxophones_calib.fit_tilt, calibration.json `tilt`: between the two layers, 5 dB apart in level, the tenor's
harmonics gain 7.5 dB over the three octaves above 300 Hz and keep that above, the saxello's 12.5 dB over the 2.5
octaves above 450 Hz). That measured tilt is the model of the dynamic, used over the whole velocity range:

    s            the colour coordinate: 0 at the soft recorded dynamic, 1 at the loud one, extended below and above
                 (softer than recorded = darker, louder = brighter; three quarters of the slope above the loud layer)
    tilt(p)      dB per unit of s for every harmonic of pitch p: 0 up to the pivot (or the fundamental, if that is
                 higher), rising over the octaves above it to a plateau
    centre(p)    the harmonic centroid (Hz) a note of pitch p has at s = 0.5, half way between the layers: per key
                 the geometric mean of its takes, each moved there along the tilt, lightly smoothed over the
                 neighbouring keys, interpolated between keys
    place(take)  where a take stands on the s axis at a pitch: 0.5 - x, x being the tilt that gives the take, played
                 at that pitch, the centroid centre(p). Two takes of a key that differ less (or more) in brightness
                 than the typical pair are thereby placed closer together (or further apart), and a neighbouring
                 key's take used as a second take is placed where it sounds as bright as the key's own
    gains        (s - place) * tilt: a take is moved along the tilt and nothing else. Its own balance of single
                 harmonics stays (the recordings' harmonics wander by 2-8 dB over a note; a filter that set every
                 harmonic of a take to a target made that wander audible as pumping: README, iteration 1)
    kernel       a zero-phase FIR with those gains in a narrow band around each harmonic of the RECORDING (it is
                 applied before the pitch is set, where the harmonics stand still), so the breath between the
                 harmonics is not lifted with them; a cut also takes half of itself off the noise.

Every note is ONE take: nothing is crossfaded between two recordings (their phases drift). A moving dynamic blends
filtered versions of the same take, which stay in phase with each other. At the velocity where the soft take hands
over to the loud one both have the same harmonic centroid, and every take carries a measured level residual.

The other saxophones use the same model with their own numbers (calibration.json `tilt`: alto 8.0 dB over 2.5
octaves above 500 Hz, baritone 11.5 dB over 3.5 octaves above 450 Hz; the soprano, recorded at one dynamic, takes
the saxello's). Two things were added for them, both off by default: `bright` (a staccato's centroid as rendered
over the model's, per take: an attack is brighter than the body the harmonics were measured on) and `reach` (a
limit on how far a take is placed from its recorded dynamic, for tones that are nearly their fundamental).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np

from core import SR
from saxophones_calib import MAXH, hz, kw_gain

GRID = 0.25                    # spacing of the filtered versions on the s axis
J_LO, J_HI = -9, 7             # s from -2.25 to 1.75
D_SOFT, D_LOUD = 0.55, 0.80    # where the two recorded dynamics sit on d = velocity / 127 (x expr)
TOP = 0.75                     # slope of s above the loud layer
SNR_OK = 8.0                   # dB: a harmonic this far above the noise next to it is measured, not guessed
G_MIN, G_MAX = -30.0, 15.0     # dB limits of a harmonic's gain
NOISE_FOLLOW = 0.5             # share of a CUT that the noise between the harmonics follows
NTAP, NFFT = 4095, 16384
SIGMA = 0.2                    # width of a harmonic's band (Gaussian sigma, in units of the recording's f0)
PLACE_MAX = 4.0                # a take is placed at most this far from s = 0.5
BOOST_MAX = 1.5                # a take is brightened by at most this many units of s above its place: beyond
                               # that its upper harmonics are too faint to carry the colour, and the louder
                               # take takes over earlier (Colour.switch)


def s_of_d(d, d_soft: float = D_SOFT, d_loud: float = D_LOUD):
    """The colour coordinate of dynamic d. d_soft, d_loud: where an instrument's two recorded dynamics sit."""
    s = (np.asarray(d, dtype=float) - d_soft) / (d_loud - d_soft)
    s = np.where(s > 1.0, 1.0 + (s - 1.0) * TOP, s)
    return np.clip(s, J_LO * GRID, J_HI * GRID)


def d_of_s(s: float) -> float:
    s = float(s)
    if s > 1.0:
        s = 1.0 + (s - 1.0) / TOP
    return s * (D_LOUD - D_SOFT) + D_SOFT


@lru_cache(maxsize=4096)
def _kw(pitch100: int, n: int) -> np.ndarray:
    return kw_gain(hz(pitch100 / 100.0) * np.arange(1, n + 1))


def kw_gain_at(pitch: float, n: int) -> np.ndarray:
    """Power gain of the K-weighting at harmonics 1..n of `pitch`."""
    return _kw(int(round(pitch * 100)), n)


def kw_level(lv: np.ndarray, pitch: float) -> float:
    """K-weighted level (dB) of harmonic levels lv (dB) played at `pitch`."""
    return float(10 * np.log10((10 ** (np.asarray(lv) / 10) * _kw(int(round(pitch * 100)), len(lv))).sum() + 1e-30))


def n_harm(pitch: float) -> int:
    return int(min(MAXH, np.floor(0.47 * SR / hz(pitch) - 0.7)))


@dataclass(eq=False)
class Take:
    """One recording as the engine plays it (one channel)."""
    rel: str
    path: Path
    style: str                 # "nv" (sustain) or "stac"
    key: int                   # sounding MIDI note of the recording
    layer: int
    root: float                # measured pitch (MIDI, fractional)
    ch: int                    # the channel played
    t20: float
    t3: float
    sus_end: float
    body_end: float
    length: float
    harm: np.ndarray           # dB, the played channel
    snr: np.ndarray
    harm_both: np.ndarray      # dB, power of both channels
    k_ch: float                # K-weighted level (dB) of the played channel's harmonics
    pcurve: np.ndarray         # cents vs the take's mean pitch, every 10 ms from the onset (0.4 s)
    pslow: np.ndarray          # and its slow drift after that, every 50 ms (sustains)
    s: float = 0.0             # its place on the colour axis (0 soft layer, 1 loud layer)
    resid: dict = field(default_factory=dict)      # pitch -> measured level residual per grid point (dB)
    tune: dict = field(default_factory=dict)       # pitch -> measured pitch residual per grid point (cents)
    rr: int = 0                # which take of its key and layer (libraries with alternate takes)
    att: dict = field(default_factory=dict)        # pitch -> gain (dB) on the tongued attack per grid point
    pfix: np.ndarray = field(default_factory=lambda: np.zeros(0))      # cents on pcurve's grid: what the attack of
                                                   # the PREPARED take was still off by (level_calibration.json `scoop`)

    @property
    def start(self) -> float:
        """Where a tongued note starts reading: 12 ms before the onset, but never more than 70 ms before the tone
        is within 3 dB of its level (a slow breath attack is entered late and faded in)."""
        return max(0.0, self.t20 - 0.012, self.t3 - 0.07)

    @property
    def slow(self) -> bool:
        return self.t3 - self.t20 > 0.07 + 0.012

    @property
    def entry(self) -> float:
        """Start of the steady tone (slurred and breath entries read from here)."""
        return self.t3 + 0.12


class Colour:
    """The colour model of one instrument and playing style (see the module text)."""

    def __init__(self, takes: list[Take], amp: float, pivot: float, width: float, bright: dict | None = None,
                 reach: float | None = None):
        self.amp, self.pivot, self.width = float(amp), float(pivot), float(width)
        self.reach = reach               # how far from its recorded dynamic a take may be placed (None: PLACE_MAX
                                         # from the middle). A tone that is nearly its fundamental has a centroid
                                         # that hardly moves with the tilt: a few Hz between two takes then ask
                                         # for tens of dB, and the centroid is not to be trusted that far (the
                                         # baritone's subtone)
        self.bright = bright or {}       # take.rel -> its centroid as RENDERED over what calibration.json's
                                         # harmonics give (level_calibration.json `bright`; staccatos of the
                                         # instruments added after the tenor: a short note's attack is brighter
                                         # than its body, and how much differs from take to take)
        by: dict[int, list[Take]] = {}
        for t in takes:
            by.setdefault(t.key, []).append(t)
        self.keys = sorted(by)
        raw = []
        for k in self.keys:          # the key's centroid at s = 0.5: its takes moved there from their layer
            cs = [self.centroid(t, k, 0.5 - t.s) for t in by[k]]
            raw.append(float(np.mean(np.log(cs))))
        raw = np.array(raw)
        pad = np.concatenate([[raw[0]], raw, [raw[-1]]])
        self._centre = 0.25 * pad[:-2] + 0.5 * pad[1:-1] + 0.25 * pad[2:]       # log Hz per key
        self._kernels: dict = {}
        self._place: dict = {}

    def tilt(self, pitch: float, n: int) -> np.ndarray:
        """dB per unit of s for harmonics 1..n of `pitch`."""
        return self.tilt_at(hz(pitch) * np.arange(1, n + 1), pitch)

    def tilt_at(self, f, pitch: float) -> np.ndarray:
        piv = max(self.pivot, hz(pitch))
        return self.amp * np.clip(np.log2(np.maximum(np.asarray(f, dtype=float), piv) / piv) / self.width, 0.0, 1.0)

    def centroid(self, take: Take, pitch: float, x: float) -> float:
        """Harmonic centroid (Hz, power-weighted) of the take played at `pitch` and moved by x along the tilt.
        Only the harmonics the take shows above its noise count."""
        n = min(len(take.harm), n_harm(pitch))
        pw = np.where(take.snr[:n] >= SNR_OK, 10 ** ((take.harm[:n] + x * self.tilt(pitch, n)) / 10), 0.0)
        c = float((hz(pitch) * np.arange(1, n + 1) * pw).sum() / pw.sum())
        return c * self.bright[take.rel] if take.rel in self.bright else c

    def centre(self, pitch: float) -> float:
        """The centroid (Hz) of a note of `pitch` at s = 0.5."""
        return float(np.exp(np.interp(pitch, self.keys, self._centre)))

    def place(self, take: Take, pitch: float) -> float:
        """The take's place on the s axis when played at `pitch` (see the module text). Cached."""
        key = (take.rel, round(pitch * 2.0) / 2.0)
        hit = self._place.get(key)
        if hit is not None:
            return hit
        want = self.centre(key[1])
        lo, hi = -PLACE_MAX, PLACE_MAX
        if self.centroid(take, key[1], lo) >= want:
            x = lo
        elif self.centroid(take, key[1], hi) <= want:
            x = hi
        else:
            for _ in range(40):
                x = 0.5 * (lo + hi)
                if self.centroid(take, key[1], x) < want:
                    lo = x
                else:
                    hi = x
        pl = 0.5 - x
        if self.reach is not None:
            pl = float(np.clip(pl, take.s - self.reach, take.s + self.reach))
        self._place[key] = pl
        return pl

    def switch(self, soft: Take | None, pitch: float) -> float:
        """The colour s from which a note at `pitch` plays its loud take: half way between the layers, or as far
        as the soft take can be brightened if that is less."""
        if soft is None:
            return -99.0
        return min(0.5, self.place(soft, pitch) + BOOST_MAX)

    def gains(self, take: Take, pitch: float, s: float) -> tuple[np.ndarray, float]:
        """(gain dB per harmonic of the take, K-weighted level dB of the result relative to take.k_ch) for the take
        played at `pitch` with colour s. A harmonic the take does not show above its noise is not boosted; gains
        are limited to G_MIN .. G_MAX."""
        n = min(len(take.harm), n_harm(pitch))
        N = take.harm[:n] - take.k_ch
        g = (s - self.place(take, pitch)) * self.tilt(pitch, n)
        g = np.clip(np.where(take.snr[:n] >= SNR_OK, g, np.minimum(g, 0.0)), G_MIN, G_MAX)
        return g, kw_level(N + g, pitch)

    def kernel(self, take: Take, pitch: float, j: int) -> tuple[np.ndarray | None, float]:
        """(FIR or None for no change, level dB as gains()) for grid point j (s = j * GRID). The pitch is taken to
        the half semitone. Cached."""
        p = round(pitch * 2.0) / 2.0
        key = (take.rel, p, j)
        hit = self._kernels.get(key)
        if hit is not None:
            return hit
        s = j * GRID
        g, kout = self.gains(take, p, s)
        f0 = hz(take.root)                              # the recording's own fundamental: the filter works there
        ratio = hz(p) / f0                              # file frequency -> sounding frequency
        fq = np.fft.rfftfreq(NFFT, 1 / SR)
        ds = s - self.place(take, p)
        model = ds * self.tilt_at(fq * ratio, p)        # what the tilt alone asks at every frequency
        n = len(g)
        top = (n + 0.5) * f0                            # above the measured harmonics: the tilt, cuts only
        floor = np.where(fq > top, np.minimum(model, 0.0), NOISE_FOLLOW * np.minimum(model, 0.0))
        db = floor.copy()
        sig = SIGMA * f0
        df = fq[1]
        for k in range(1, n + 1):
            fk = k * f0
            i0, i1 = max(0, int((fk - 4 * sig) / df)), min(len(fq), int((fk + 4 * sig) / df) + 2)
            ctr = float(np.interp(fk, fq, floor))
            db[i0:i1] += (g[k - 1] - ctr) * np.exp(-0.5 * ((fq[i0:i1] - fk) / sig) ** 2)
        if np.abs(db).max() < 0.05:
            out = (None, kout)
        else:
            h = np.roll(np.fft.irfft(10 ** (db / 20), NFFT), NTAP // 2)[:NTAP] * np.hanning(NTAP)
            out = (h.astype(np.float32), kout)
        if len(self._kernels) > 6000:
            self._kernels.clear()
        self._kernels[key] = out
        return out
