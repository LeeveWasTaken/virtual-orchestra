"""Hand chimes: the VCSL recordings, their preprocessing and measurement, and the instrument.

Source (see README): VCSL "Idiophones/Struck Idiophones/Hand Chimes" (CC0), 19 files sus_<note>_r01_main.wav
(24-bit, 44.1 kHz, stereo): one stroke per chime, one dynamic, one take, whole tones from C to C.

What the files are (measured, mallets_calibrate.py hand_chimes prints it again):
  * every file sounds ONE OCTAVE ABOVE ITS NAME: C4 D4 E4 F#4 G#4 A#4 C5 D5 E5 F#5 G#5 A5 C6 D6 E6 F#6 G#6 A#6 C7
    (the series has A5 where a whole-tone scale has A#5);
  * tuned -2..+14 cents (the lowest four are 7-14 cents sharp); every take is resampled to its measured pitch;
  * almost pure tones: nothing above the fundamental is stronger than -21 dB, and that only in the first half
    second (the tine's overtone near 5.9 x f0 and the clapper);
  * the fundamental rings for a T60 of 29 s (C4) down to 2.8 s (A#6), unevenly from chime to chime;
  * the two microphones are 0-18 samples apart at the fundamental and up to 8 dB apart in level, differently for
    every chime (they were held in different places).

Two takes are left out (EXCLUDE): A5 and D6 are a loud clapper stroke on a chime that hardly rings.

chime_processed(take): zero-phase high-pass at HP_RATIO x the fundamental, onset trimmed, the second channel shifted
by whole samples until the fundamental is in phase in both (so the mono sum loses nothing), both channels set to
the same level (the chime sits in the centre), the tail faded where the decay meets the noise floor.

HandChimes plays it the way the folder plays its bars (MalletInstrument): hit = let ring, sustain = damped at the
note's end. What is different here:
  * one take per chime: a repeated note is the same chime struck again. The new stroke lands on the ringing
    chime and the clapper takes most of the old ring away (CONTACT), spread over 30 ms;
  * one recorded dynamic: velocity sets the level and a high shelf above 2.5 x f0 (the clapper and the overtone
    grow with the stroke, the fundamental does not change colour).
"""
from __future__ import annotations

import re
from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from scipy import signal

from core import SR
from core.analysis import lufs_momentary_max, measure_f0, peak_db, spectral_centroid
from core.dsp import mix_into
from core.paths import library
from core.resample import resample
from core.sampler import ArtSpec, Sampler, Zone
from core.samples import load_sample
from core.theory import midi_to_hz, name_to_midi

from mallets_common import load_calibration, safety_limiter
from mallets_player import D_REF, MalletInstrument
from mallets_takes import _tail_end, rise

SECTION = "hand_chimes"          # this instrument's part of calibration.json
CHIMES_VERSION = "chimes2"       # bump when chime_processed() or the measurement changes
HP_RATIO = 0.6
OCTAVE = 12                      # sounding = file name + 12 (measured on every file)
POS = 0.6                        # the one recorded dynamic on the d = velocity/127 axis

# Takes left out, with the measurement that excluded them (mallets_calibrate.py hand_chimes prints the numbers):
# below 1.6 x f0 the first 20 ms are 9-12 dB LOUDER than the ring 50-300 ms later (the other 17 chimes: -17..+6
# dB), the peak stands 16-19 dB over the momentary loudness (the others: 2-11 dB), and a partial that is not a
# harmonic stands -19..-25 dB under the weak fundamental. The stroke did not make the chime ring.
EXCLUDE = {
    "sus_A4_r01_main": "A5: a loud stroke, a weak ring (stroke +9 dB over the ring, crest 19 dB), partial at 2.08 x f0 at -19 dB",
    "sus_D5_r01_main": "D6: a loud stroke, a weak ring (stroke +12 dB over the ring, crest 16 dB), partial at 1.85 x f0 at -25 dB",
}


@dataclass(frozen=True)
class ChimeTake:
    key: str          # file stem
    path: str
    bar: int          # sounding MIDI note of the chime (file name + 12)


@lru_cache(maxsize=1)
def all_chimes() -> tuple[ChimeTake, ...]:
    root = library("vcsl").joinpath("Idiophones", "Struck Idiophones", "Hand Chimes")
    out = [ChimeTake(p.stem, str(p), name_to_midi(re.search(r"_([A-G]#?\d)_", p.name).group(1)) + OCTAVE)
           for p in root.glob("sus_*_r01_main.wav")]
    return tuple(sorted(out, key=lambda t: t.bar))


def chimes() -> tuple[ChimeTake, ...]:
    """The takes the instrument uses."""
    return tuple(t for t in all_chimes() if t.key not in EXCLUDE)


def _band(x: np.ndarray, f0: float, bw: float = 0.04) -> np.ndarray:
    sos = signal.butter(3, [f0 * (1 - bw), f0 * (1 + bw)], "band", fs=SR, output="sos")
    return signal.sosfiltfilt(sos, x, axis=0)


@lru_cache(maxsize=24)
def _chime_base(path: str, bar: int) -> tuple[np.ndarray, dict]:
    """(high-passed, onset-trimmed, channel-aligned and centred audio up to the noise floor; what was done)."""
    x = np.asarray(load_sample(path), dtype=np.float64)
    f0 = midi_to_hz(bar)
    x = signal.sosfiltfilt(signal.butter(4, HP_RATIO * f0, "high", fs=SR, output="sos"), x, axis=0)
    a = np.abs(x).max(axis=1)
    on = int(np.argmax(a > 0.05 * a.max()))
    x = x[max(0, on - int(0.0015 * SR)):]
    # the two channels: phase of the fundamental between 50 ms and 2 s, then a whole-sample shift of channel 1
    fb = _band(x, f0)
    k = slice(int(0.05 * SR), min(len(x), int(2.0 * SR)))
    a0, a1 = signal.hilbert(fb[k, 0]), signal.hilbert(fb[k, 1])
    cross = np.sum(a0 * np.conj(a1))
    p0, p1 = float(np.sum(np.abs(a0) ** 2)), float(np.sum(np.abs(a1) ** 2))
    lag = int(round(np.angle(cross) / (2 * np.pi * f0) * SR))       # channel 1 is this many samples late
    if lag > 0:
        x[:, 1] = np.concatenate([x[lag:, 1], np.zeros(lag)])
    elif lag < 0:
        x[:, 1] = np.concatenate([np.zeros(-lag), x[:lag, 1]])
    x = x[:_tail_end(x.mean(axis=1))].copy()
    diff_db = 10 * np.log10(np.sum(x[:, 0] ** 2) / np.sum(x[:, 1] ** 2))     # the whole stroke, both channels
    x[:, 0] *= 10 ** (-diff_db / 40.0)
    x[:, 1] *= 10 ** (diff_db / 40.0)
    info = {"lag": lag, "level_diff_db": round(diff_db, 2), "coherence": round(float(np.abs(cross) / np.sqrt(p0 * p1)), 3),
            "phase_deg": round(float(np.degrees(np.angle(cross))), 1)}
    return x, info


@lru_cache(maxsize=24)
def chime_processed(path: str, bar: int) -> np.ndarray:
    x = _chime_base(path, bar)[0].copy()
    fi = int(0.0008 * SR)
    x[:fi] *= rise(fi)[:, None]
    fo = int(np.clip(0.3 * len(x), 0.04 * SR, 0.8 * SR))
    x[len(x) - fo:] *= rise(fo)[::-1][:, None]
    return np.ascontiguousarray(x, dtype=np.float32)


# ------------------------------------------------------------------------------------------ measurement
def measure_chime(t: ChimeTake) -> dict:
    x = np.asarray(chime_processed(t.path, t.bar), dtype=np.float64)
    info = _chime_base(t.path, t.bar)[1]
    f0n = midi_to_hz(t.bar)
    m = measure_f0(x, f0n, t0=0.03, t1=min(0.6, len(x) / SR), search_cents=150)
    f0 = m["hz"]
    fb = _band(x, f0)
    env = np.sqrt(signal.sosfiltfilt(signal.butter(2, 15, fs=SR, output="sos"), (fb ** 2).sum(axis=1)).clip(1e-24))
    ed = 20 * np.log10(env + 1e-12)
    tt = np.arange(len(x)) / SR
    i0 = int(0.2 * SR)
    below = np.nonzero(ed[i0:] < ed[i0] - 35)[0]
    i1 = i0 + (int(below[0]) if len(below) else len(x) - i0 - int(0.9 * SR))
    slope = float(np.polyfit(tt[i0:i1:48], ed[i0:i1:48], 1)[0])
    lo = signal.sosfiltfilt(signal.butter(4, 1.6 * f0, "low", fs=SR, output="sos"), x, axis=0)
    rms = lambda s, a, b: 20 * np.log10(np.sqrt(np.mean(s[int(a * SR):int(b * SR)] ** 2)) + 1e-12)
    mono = x.mean(axis=1)
    seg = mono[: int(0.5 * SR)]
    nfft = 1 << 18
    S = 20 * np.log10(np.abs(np.fft.rfft(seg * np.hanning(len(seg)), nfft)) + 1e-12)
    fr = np.fft.rfftfreq(nfft, 1 / SR)
    ref = S[(fr > f0 * 0.97) & (fr < f0 * 1.03)].max()
    up = fr > f0 * 1.3
    iu = int(np.argmax(np.where(up, S, -999.0)))
    c = float(np.dot(x[:, 0], x[:, 1]) / np.sqrt(np.dot(x[:, 0], x[:, 0]) * np.dot(x[:, 1], x[:, 1]) + 1e-30))
    return {"bar": t.bar, "cents": round(m["cents"], 2), "root": round(t.bar + m["cents"] / 100.0, 4),
            "lufs_mmax": round(lufs_momentary_max(x), 2), "peak_db": round(peak_db(x), 2),
            "t60_s": round(-60.0 / slope, 1), "seconds": round(len(x) / SR, 2),
            "stroke_over_ring_db": round(rms(lo, 0.002, 0.02) - rms(lo, 0.05, 0.3), 1),
            "strongest_partial": [round(float(fr[iu] / f0), 2), round(float(S[iu] - ref), 1)],
            "centroid_hz": round(spectral_centroid(x[: int(0.25 * SR)]), 1),
            "channel_lag": info["lag"], "channel_phase_deg": info["phase_deg"], "channel_level_diff_db": info["level_diff_db"],
            "channel_corr_after": round(c, 3)}


def measure_chimes() -> dict:
    meas = {t.key: measure_chime(t) for t in all_chimes()}
    for k, why in EXCLUDE.items():
        meas[k]["excluded"] = why
    return {"takes": meas, "version": CHIMES_VERSION}


# ------------------------------------------------------------------------------------------ the instrument
class HandChimes(MalletInstrument):
    id = "hand_chimes"
    name = "Hand chimes (VCSL: 17 chimes, one dynamic)"
    family = "mallets"
    INST = "hand_chimes"
    MALLETS = ("default",)
    DEFAULT_MALLET = "default"
    ranges = {"hit": (60, 96), "sustain": (60, 96)}     # C4..C7 sounding: the recorded chimes, nothing beyond
    max_polyphony = 8             # a choir of ringers (two chimes each); a chord of eight
    tail = 8.0
    END_FADE = 3.0
    S_LO = 26.0                   # dB per unit d below velocity 96 (one recorded dynamic: the law is ours)
    S_HI = 6.0
    BRIGHT_DB = 18.0              # the clapper and the tine's overtone against the fundamental, dB per unit d
    SHELF_RATIO = 2.5
    HIGH_SECONDS = 2.5            # they are gone after half a second: the high band is kept this long
    DAMP_T60 = 0.25               # the chime pressed against the shoulder
    CONTACT = 0.35                # amplitude left of a ringing chime when its clapper strikes it again
    CONTACT_TIME = 0.03
    CHORD_SPREAD = 0.012          # several ringers never ring in the same millisecond

    def __init__(self, trims: bool = True, humanize: bool = True, limiter: bool = True, **options):
        Sampler.__init__(self, **options)
        cal = load_calibration().get(SECTION, {})
        tk = cal.get("takes", {})
        self._pairs: dict = {}
        self._trims = {self.DEFAULT_MALLET: cal.get("trims", {})} if trims else {}
        self.humanize, self.limiter = humanize, limiter
        self._layer_name = {POS: "sus"}
        self._shift: dict = {}
        self._bar_of: dict[str, int] = {}
        zones = []
        for t in chimes():
            c = tk.get(t.key, {})
            zones.append(Zone(path=t.path, root=float(c.get("root", t.bar)), layer=POS, gain_db=-20.0 - float(c.get("lufs_mmax", -20.0))))
            self._bar_of[t.path] = t.bar
        spec = ArtSpec(zones=zones, attack=0.0, one_shot=True)
        self.specs = {self.DEFAULT_MALLET: spec}
        self._bars = {self.DEFAULT_MALLET: self._group_bars(spec)}
        self.arts = {a: spec for a in self.ranges}
        self.s_lo = {self.DEFAULT_MALLET: self.S_LO}
        self.mallet_trim = {self.DEFAULT_MALLET: 0.0}
        self._cache: OrderedDict = OrderedDict()
        self._cache_bytes = 0
        self.last_gr_db = 0.0

    def dyn_db(self, d: float, mallet: str) -> float:
        """The folder's law, but open a little above d = 1: a fff stroke that its stroke-to-stroke variation
        carries over the top is that much louder (with the clamp at 1, velocities 124 and 127 could come out
        equal)."""
        d = float(np.clip(d, 0.0, 1.06))
        return self.s_lo.get(mallet, 30.0) * (d - D_REF) if d < D_REF else self.S_HI * (d - D_REF)

    def choose(self, mallet: str, pitch: float, rank: int) -> tuple[int, dict, int]:
        """The nearest chime, always (the lower one when two are equally near): a repeated note is the same chime."""
        bars = self._bars[mallet]
        b = min(bars, key=lambda b: (abs(next(iter(bars[b].values())).root - pitch), b))
        return b, bars[b], 0

    def play(self, z: Zone, pitch: float, n_out: int) -> tuple[np.ndarray, np.ndarray]:
        """(the take at `pitch`, its part above SHELF_RATIO x f0 for the first HIGH_SECONDS), cached."""
        key = (z.path, round(pitch, 4))
        hit = self._cache.get(key)
        if hit is not None:
            self._cache.move_to_end(key)
        else:
            x = chime_processed(str(z.path), self._bar_of[str(z.path)])
            step = 2.0 ** ((pitch - z.root) / 12.0)
            full = resample(x, step, out_len=int((len(x) - 1) / step), start=0.0)
            nh = min(len(full), int(self.HIGH_SECONDS * SR))
            # zero-phase, so the band adds to or takes from the take without a phase error (a causal filter's
            # 75 degrees at 3 x f0 left that partial almost untouched: iteration 13 in the README)
            sos = signal.butter(2, min(self.SHELF_RATIO * midi_to_hz(pitch), 0.4 * SR), "high", fs=SR, output="sos")
            high = signal.sosfiltfilt(sos, full[:nh].astype(np.float64), axis=0)
            nf = min(nh, int(0.5 * SR))
            high[nh - nf:] *= rise(nf)[::-1][:, None]
            hit = (full, high.astype(np.float32))
            self._cache[key] = hit
            self._cache_bytes += full.nbytes + hit[1].nbytes
            while self._cache_bytes > self.CACHE_BYTES and len(self._cache) > 1:
                old = self._cache.popitem(last=False)[1]
                self._cache_bytes -= old[0].nbytes + old[1].nbytes
        return hit[0][:n_out], hit[1][:n_out]

    def strike(self, mallet: str, pitch: float, d: float, rank: int, n_out: int) -> tuple[np.ndarray, int]:
        """One stroke at unit level: the chime, with everything above SHELF_RATIO x f0 (the clapper, the tine's
        overtone) raised or lowered by BRIGHT_DB per unit of d around velocity 96 for the first HIGH_SECONDS."""
        _, bar, _ = self.choose(mallet, pitch, rank)
        z = next(iter(bar.values()))
        full, high = self.play(z, pitch, n_out)
        y = full.astype(np.float64)
        y[:len(high)] += (10 ** (self.BRIGHT_DB * (float(np.clip(d, 0.0, 1.0)) - D_REF) / 20.0) - 1.0) * high
        return y * 10 ** (z.gain_db / 20.0), 0

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        nstart: dict = {}
        for e in notes:
            k = round(e.start, 3)
            nstart[k] = nstart.get(k, 0) + 1
        rr: dict = {}
        ringing: dict = {}                        # pitch -> (start sample, buffer) of the chime's last stroke
        nr0 = int(self.CONTACT_TIME * SR)
        ramp = 1.0 - (1.0 - self.CONTACT) * (0.5 - 0.5 * np.cos(np.pi * (np.arange(nr0) + 0.5) / nr0))
        for e in notes:
            spread = float(rng.uniform(0.0, self.CHORD_SPREAD)) if (self.humanize and nstart[round(e.start, 3)] > 1) else 0.0
            s0 = int(round((e.start + spread) * SR))
            n_fit = max(1, min(n - s0, int(round((e.duration + self.tail) * SR))))
            buf = self._hit(e, e.params.get("mallet", self.DEFAULT_MALLET), n_fit, rng, rr)
            k = round(float(e.pitch), 2)
            if k in ringing:                      # the clapper lands on the ringing chime and takes energy out of it
                ps, pb = ringing[k]
                a = s0 - ps
                if 0 <= a < len(pb):
                    nr = min(nr0, len(pb) - a)
                    pb[a:a + nr] *= ramp[:nr, None]
                    pb[a + nr:] *= self.CONTACT
                mix_into(out, pb, ps)
            ringing[k] = (s0, buf)
        for ps, pb in ringing.values():
            mix_into(out, pb, ps)
        self.last_gr_db = 0.0
        if self.limiter:
            out, self.last_gr_db = safety_limiter(out, threshold_db=-1.5, release=self.LIMITER_RELEASE)
        return out


# ------------------------------------------------------------------------------------------ calibration
def calibrate(save) -> dict:
    """Measure the takes, then the residual level trim of every pitch on the rendered instrument (velocity 96)."""
    from core.events import NoteEvent
    data = measure_chimes()
    data["trims"] = {}
    save(SECTION, data)
    tk = data["takes"]
    for k, v in tk.items():
        print(f"   {k:20s} bar {v['bar']} {v['cents']:+6.1f} c  T60 {v['t60_s']:5.1f} s  stroke/ring {v['stroke_over_ring_db']:+5.1f} dB  "
              f"partial {v['strongest_partial']}  channels: lag {v['channel_lag']:+3d} ({v['channel_phase_deg']:+.0f} deg), "
              f"{v['channel_level_diff_db']:+.1f} dB, corr after {v['channel_corr_after']:.2f}  {'EXCLUDED' if 'excluded' in v else ''}")
    inst = HandChimes(trims=False, humanize=False, limiter=False)
    lo, hi = (int(v) for v in inst.ranges["hit"])
    hit = {str(p): round(-20.0 - lufs_momentary_max(inst.render([NoteEvent(p, 0.0, 2.0, 96, "hit")], seed=0)), 2) for p in range(lo, hi + 1)}
    data["trims"] = {"hit": {"0": hit}}
    save(SECTION, data)
    raw = [v["cents"] for k, v in tk.items() if "excluded" not in v]
    print(f"hand_chimes: {len(tk)} takes measured, {len(EXCLUDE)} excluded, raw tuning {min(raw):+.1f}..{max(raw):+.1f} cents; "
          f"trims {min(hit.values()):+.2f}..{max(hit.values()):+.2f} dB")
    return data
