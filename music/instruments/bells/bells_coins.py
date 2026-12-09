"""coins: the slot-machine shimmer, key-mapped (unpitched=True), articulation "hit".

KEYMAP
  60  mark tree sweep DOWN   VCSL Idiophones/Struck Idiophones/Mark Trees/Legacy: windchimes_desc1, _slowDesc1
  61  mark tree sweep UP     VCSL .../Mark Trees/Legacy: windchimes_fastAsc1, _asc1, _slowAsc1
  62  a few coins on stone   procedural (our own code): 2-5 small coins, each a free thin disc whose main mode
                             is tuned to D minor (A7 D8 E8 F8 A8 by default), bouncing 2-4 times on stone
  63  bell tree stroke       VCSL .../Bell Tree/Stroke: BellTree_Stroke_1/3/4/6/10_Mid + VSCO 2 CE
                             Percussion/BellTree_Stroke4_v1_Sum (a take not in VCSL)

Duration matters for the sweeps (60, 61, 63): the take whose sweep length (time to its loudest moment) is
closest to the event's duration is chosen, rotating between takes of similar length (round robin). If every
take is much longer than the event (> 1.4 x), a partial sweep is played: the take starts part-way (fewer
rods brushed) so that its loudest moment lands on the event end.
params
  align: "start" (default: the sweep begins at the event start) or "end" (the take is shifted so its loudest
         moment lands on the event end: a shimmer INTO a downbeat)
  pitches (key 62): list of MIDI pitches, one coin per pitch, in order of impact (e.g. the head cell
         [98, 105, 106, 105]); default: 2-5 coins from the D-minor set, more coins at higher velocity
Velocity scales level (~16 dB from 30 to 120) and brightness (high shelf; for 62 also the number of coins
and the hardness of the impacts).
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np
from scipy import signal

from core import SR
from core.analysis import loudness_curve, lufs_momentary_max
from core.dsp import mix_into
from core.events import NoteEvent
from core.instrument import Instrument
from core.paths import library
from core.samples import load_sample
from core.theory import midi_to_hz

from bells_common import bar_rng, end_fade, hf_taper, load_calibration, modal_bank, rise, safety_limiter

VCSL = ("Idiophones", "Struck Idiophones")
KEYMAP = {60: "mark tree sweep down", 61: "mark tree sweep up", 62: "coins clinking on stone (tuned, procedural)",
          63: "bell tree stroke"}
TAKES = {
    60: [("vcsl", VCSL + ("Mark Trees", "Legacy", "windchimes_desc1.wav")),
         ("vcsl", VCSL + ("Mark Trees", "Legacy", "windchimes_slowDesc1.wav"))],
    61: [("vcsl", VCSL + ("Mark Trees", "Legacy", "windchimes_fastAsc1.wav")),
         ("vcsl", VCSL + ("Mark Trees", "Legacy", "windchimes_asc1.wav")),
         ("vcsl", VCSL + ("Mark Trees", "Legacy", "windchimes_slowAsc1.wav"))],
    63: [("vcsl", VCSL + ("Bell Tree", "Stroke", f"BellTree_Stroke_{k}_Mid.wav")) for k in (1, 3, 4, 6, 10)]
        + [("vsco2ce", ("Percussion", "BellTree_Stroke4_v1_Sum.wav"))],
}
HP_HZ = {60: 1000.0, 61: 1000.0, 63: 700.0}      # the content starts at ~1.4 kHz (mark tree) / ~1 kHz (bell tree)
MAX_LEN = {60: 7.5, 61: 7.5, 63: 6.0}           # s, with a long fade over the last 2 s / 1.2 s
FADE = {60: 2.0, 61: 2.0, 63: 1.2}
MATCH_TOL = 0.25                                # takes within e^0.25 = 1.28x of the best sweep length rotate
PARTIAL_RATIO = 1.4                             # sweep > 1.4 x duration: play a partial sweep (v1: whole take)
COIN_PITCHES = [105, 110, 112, 113, 117]        # A7 D8 E8 F8 A8: D-minor-friendly main modes
# free thin disc: mode ratios relative to the (2,0) mode and their levels for an edge impact
DISC_RATIOS = np.array([1.0, 1.73, 2.33, 3.91, 4.11, 6.30])
DISC_DB = np.array([0.0, -5.0, -6.0, -11.0, -12.0, -17.0])


def take_path(key: int, i: int):
    lib, parts = TAKES[key][i]
    return library(lib).joinpath(*parts)


@lru_cache(maxsize=32)
def take_audio(key: int, i: int) -> np.ndarray:
    """High-passed, onset-trimmed, length-capped, faded take (n, 2) float32 (not yet level-normalised)."""
    x = np.asarray(load_sample(take_path(key, i)), dtype=np.float64)
    sos = signal.butter(4, HP_HZ[key], "high", fs=SR, output="sos")
    x = signal.sosfiltfilt(sos, x, axis=0)
    a = np.abs(x).max(axis=1)
    on = int(np.argmax(a > 0.02 * a.max()))
    x = x[max(0, on - int(0.004 * SR)):]
    x = x[: int(MAX_LEN[key] * SR)].copy()
    nf = min(len(x) // 2, int(FADE[key] * SR))
    x[len(x) - nf:] *= rise(nf)[::-1][:, None] ** 2
    x[: int(0.004 * SR)] *= rise(int(0.004 * SR))[:, None]
    return np.ascontiguousarray(x, dtype=np.float32)


def measure_coin_samples() -> dict:
    out = {}
    for key in TAKES:
        for i in range(len(TAKES[key])):
            x = take_audio(key, i)
            t, lk = loudness_curve(x, 0.4, 0.05)
            out[f"{key}:{i}"] = {"file": take_path(key, i).name, "lufs_mmax": round(float(lk.max()), 2),
                                 "sweep_s": round(float(t[int(np.argmax(lk))]), 3), "seconds": round(len(x) / SR, 2)}
    return out


def coin_cluster(d: float, rng: np.random.Generator, pitches=None) -> np.ndarray:
    """A few small coins dropped on stone: each bounces 2-4 times; every impact re-excites the disc's modes
    (superposition), with a hard contact tick and a dull stone tap. Returns (n, 2) float64, peak-free start."""
    norm = 1.0
    if pitches is None:
        k = 2 + int(round(2.5 * d)) + int(rng.integers(0, 2))
        norm = float(np.sqrt((2.5 + round(2.5 * d)) / k))    # the random extra coin must not change the level
        pitches = list(rng.choice(COIN_PITCHES, size=k, replace=True))
        t0s = np.cumsum(np.concatenate([[0.0], rng.uniform(0.02, 0.11, k - 1)]))
    else:
        pitches = list(pitches)
        t0s = np.zeros(len(pitches)) if len(pitches) == 1 else np.cumsum(
            np.concatenate([[0.0], rng.uniform(0.05, 0.09, len(pitches) - 1)]))
    length = float(t0s[-1]) + 1.4
    n = int(length * SR)
    out = np.zeros((n, 2))
    for c, (p, t0) in enumerate(zip(pitches, t0s)):
        cr = bar_rng("coin", int(round(p * 100)), c % 3)      # three distinct coins per pitch
        f = midi_to_hz(float(p))
        ratios = DISC_RATIOS * np.exp(cr.normal(0, 0.012, len(DISC_RATIOS)) * (np.arange(len(DISC_RATIOS)) > 0))
        freqs = f * ratios
        nb = int(rng.integers(2, 5))
        e = rng.uniform(0.5, 0.68)
        gap = rng.uniform(0.035, 0.08)
        t = float(t0)
        amp = norm * (1.0 if c == 0 else float(rng.uniform(0.55, 0.95)))
        pan = float(rng.uniform(-0.35, 0.35))
        for b in range(nb):
            hard = d * (0.6 + 0.4 * amp)
            lv = DISC_DB - (1.0 - hard) * 4.0 * np.arange(len(DISC_DB)) / 2.0 + rng.normal(0, 2.0, len(DISC_DB))
            amps = amp * 10 ** (lv / 20.0) * hf_taper(freqs)
            last = b == nb - 1
            t60 = np.clip((0.55 if last else 0.3) * (2600.0 / freqs) ** 0.5, 0.06, 0.6)
            m = int((float(t60.max()) * 1.6 + 0.01) * SR)
            s0 = int(t * SR)
            if s0 + 16 >= n:
                break
            m = min(m, n - s0)
            ph = rng.uniform(0, 2 * np.pi, len(freqs))
            gl, gr = np.sqrt(1 - pan), np.sqrt(1 + pan)
            y = modal_bank(m, freqs, amps * gl, amps * gr, t60, ph, ph + rng.normal(0, 0.3, len(freqs)))
            na = int(0.0002 * SR)
            y[:na] *= rise(na)[:, None]
            # contact tick (metal on stone) and the dull tap of the stone itself
            nt = min(m, int(0.003 * SR))
            tt = np.arange(nt) / SR
            tick = rng.standard_normal(nt)
            tick = signal.sosfilt(signal.butter(2, [3000.0, 14000.0], "band", fs=SR, output="sos"), tick)
            tick *= (1 - np.exp(-tt / 0.00005)) * np.exp(-tt / 0.0004)
            tap = signal.sosfilt(signal.butter(2, [250.0, 900.0], "band", fs=SR, output="sos"), rng.standard_normal(nt))
            tap *= (1 - np.exp(-tt / 0.0002)) * np.exp(-tt / 0.0012)
            y[:nt] += (amp * (0.25 * tick * (0.4 + 0.6 * hard) + 0.12 * tap))[:, None]
            end_fade(y, min(m // 4, int(0.02 * SR)))
            out[s0:s0 + m] += y
            t += gap
            gap *= e
            amp *= e * rng.uniform(0.75, 1.0)
    return out


class Coins(Instrument):
    id = "coins"
    name = "Coins: mark tree, coin clinks, bell tree (slot-machine shimmer)"
    family = "percussion"
    ranges = {"hit": (60, 63)}
    max_polyphony = 6
    tail = 8.0
    unpitched = True

    def __init__(self, calibrated: bool = True, **options):
        super().__init__(**options)
        self.calibrated = calibrated
        self.last_gr_db = 0.0

    def problems(self, notes):
        out = super().problems(notes)
        for e in notes:
            if e.articulation in self.ranges and int(round(e.pitch)) not in KEYMAP:
                out.append(f"coins: key {e.pitch} is not mapped (keys {sorted(KEYMAP)}) at t={e.start:.2f}")
        return out

    def _sample_info(self, key: int, i: int) -> dict:
        info = load_calibration().get("coins_samples", {}).get(f"{key}:{i}")
        if info is None:
            x = take_audio(key, i)
            t, lk = loudness_curve(x, 0.4, 0.05)
            info = {"lufs_mmax": float(lk.max()), "sweep_s": float(t[int(np.argmax(lk))])}
        return info

    def choose_take(self, key: int, duration: float, counter: dict) -> int:
        n = len(TAKES[key])
        target = max(duration, 0.25)
        sc = np.array([abs(np.log(max(self._sample_info(key, i)["sweep_s"], 0.1) / target)) for i in range(n)])
        good = [i for i in range(n) if sc[i] <= sc.min() + MATCH_TOL]
        c = counter.get(key, 0)
        counter[key] = c + 1
        return good[c % len(good)]

    def render_notes(self, notes: list[NoteEvent], n: int, rng: np.random.Generator) -> np.ndarray:
        out = np.zeros((n, 2), dtype=np.float64)
        cal = load_calibration() if self.calibrated else {}
        trims = cal.get("coins_key_trim_db", {})
        counter = {k: int(rng.integers(0, 6)) for k in TAKES}
        for e in notes:
            key = int(round(e.pitch))
            d = float(np.clip(e.velocity / 127.0, 0.0, 1.0))
            lvl = -22.0 * (1.0 - d) ** 1.3 + float(trims.get(str(key), 0.0)) + float(rng.normal(0, 0.3))
            s0 = int(round(e.start * SR))
            if key == 62:
                y = coin_cluster(d, rng, e.params.get("pitches"))
            else:
                i = self.choose_take(key, e.duration, counter)
                info = self._sample_info(key, i)
                y = np.asarray(take_audio(key, i), dtype=np.float64) * 10 ** ((-20.0 - info["lufs_mmax"]) / 20.0)
                partial = e.duration * PARTIAL_RATIO < info["sweep_s"]
                if e.params.get("align") == "end" or partial:
                    # align=end, or a sweep much shorter than every take: a player brushes fewer rods, so start
                    # inside the take and let its loudest moment land at the event end (a partial sweep)
                    shift = int((e.duration - info["sweep_s"]) * SR)
                    if shift < 0:                         # start inside the sweep, with a short fade-in
                        y = y[-shift:].copy()
                        fi = min(len(y), int(0.06 * SR))
                        y[:fi] *= rise(fi)[:, None]
                    else:
                        s0 += shift
                # brightness: softer strokes excite the short (high) rods less
                shelf = -10.0 * (1.0 - d)
                if abs(shelf) > 0.05:
                    from core.dsp import biquad
                    y = signal.sosfilt(biquad("highshelf", 5000.0, 0.6, shelf), y, axis=0)
            y *= 10 ** (lvl / 20.0)
            if s0 + len(y) > n:                          # cut by the end of the buffer: fade gracefully
                y = y[: max(0, n - s0)]
                end_fade(y, min(len(y) // 3, int(0.5 * SR)))
            mix_into(out, y, s0)
        end_fade(out, int(0.02 * SR))
        if self.options.get("limiter", True):
            out, self.last_gr_db = safety_limiter(out)
        return out


def coins_audition(inst):
    """Every key at three velocities, the sweeps at different lengths, align=end, the head cell as coins."""
    from core import SEC_PER_BEAT
    ev, marks = [], []
    t = 0.3
    for key in (60, 61, 62, 63):
        marks.append((t, f"{key} {KEYMAP[key].split(' (')[0]}"))
        for v in (50, 85, 120):
            dur = 2.5 if key != 62 else 0.6
            ev.append(NoteEvent(key, t, dur, v, "hit"))
            t += (3.2 if key != 62 else 1.2)
        t += 1.0
    marks.append((t, "sweep lengths 61"))
    for dur in (0.5, 1.5, 4.5):
        ev.append(NoteEvent(61, t, dur, 96, "hit"))
        t += dur + 3.0
    marks.append((t, "align=end into downbeat"))
    ev.append(NoteEvent(60, t, 2 * SEC_PER_BEAT * 2, 100, "hit", params={"align": "end"}))
    ev.append(NoteEvent(62, t + 4 * SEC_PER_BEAT, 0.5, 100, "hit"))
    t += 4 * SEC_PER_BEAT + 4.0
    marks.append((t, "coin motif D A Bb A (62, pitches)"))
    for (p, sb, lb) in ((98, 0.0, 2.0), (105, 2.0, 1.0), (106, 3.0, 0.5), (105, 3.5, 0.5)):
        ev.append(NoteEvent(62, t + sb * SEC_PER_BEAT, lb * SEC_PER_BEAT, 70, "hit", params={"pitches": [p]}))
    t += 4 * SEC_PER_BEAT + 1.0
    ev.append(NoteEvent(62, t, 0.6, 80, "hit", params={"pitches": [98, 105, 106, 105]}))
    return ev, marks
