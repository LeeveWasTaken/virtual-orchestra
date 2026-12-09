"""A guitar amplifier for guitar_overdrive: our own signal processing, nothing measured or taken from elsewhere.

What is modelled, and from what description. A valve guitar amplifier as every textbook block diagram draws it:
the guitar's signal, a few gain stages in a row, a tone stack, a power stage and a loudspeaker cabinet. No
circuit was simulated and no response was copied; each block is a filter or a curve of our own that does what
the description says the block does:

  input        what sits between pickup and first valve. A low shelf (`tight`: cut below a corner) takes the
               bass out BEFORE it is distorted: a bass note that clips carries everything above it up and down
               with it (intermodulation), which is what turns chords to mud. The lead sound adds the mid hump
               of an overdrive pedal in front of the amp. A low-pass (cable and input capacitance).
  gain stages  each: a gain, then an asymmetric soft clipper (`triode`), then the coupling capacitor (a
               first-order high-pass, which also takes away the DC the asymmetry makes) and the valve's input
               capacitance (a first-order low-pass). The clipper follows the description of a triode stage: one
               half-wave runs into grid conduction (a firm limit: a x tanh), the other into cut-off (a gradual
               one: x / sqrt(1 + x^2), which reaches its limit much later), and the stage rests off-centre on
               that curve (BIAS), so even a soft note gets a second harmonic. Each stage inverts, so the firm
               and the gradual side change places from stage to stage.
  tone stack   the passive bass / middle / treble network between pre-amplifier and power stage, as three
               filters: a low shelf, the broad scoop in the middle that such a network always has, a high
               shelf. `tone` (-1..1) turns the treble.
  power stage  push-pull, so symmetric (tanh): it adds odd harmonics only, and compression when it is driven.
               Then presence (a high shelf) and the output transformer (band-pass 45 Hz .. 9 kHz).
  cabinet      a closed cabinet with 12-inch guitar loudspeakers in front of a close microphone, as a filter:
               a second-order high-pass with a resonance at the box frequency (no bass below it, a thump on
               it), the boxy low mids a little down, the cone's break-up as two peaks between 2 and 4 kHz (the
               presence peak), and above 5 kHz the cone stops radiating: a sixth-order low-pass, -36 dB per
               octave. `cabinet_response()` prints what the filter does.

Aliasing. A clipper makes harmonics without end; at 48 kHz those above 24 kHz would fold back as tones that
belong to no note. Everything non-linear therefore runs at OS x 48 kHz (OS = 8: 384 kHz; 16 when params.gain
adds gain) between two linear-phase FIR low-passes (40 x OS + 1 taps, Kaiser, -120 dB from 28.7 kHz). What still
folds is what a clipper makes above the oversampled rate itself, and that depends on how steep the wave is that
it clips: the first stage sees the guitar, the later ones see the stage before them through its low-pass. So the
low-pass after every stage matters as much as the rate, and most of the gain sits in the first stage.
guitars_ampcheck.alias_floor measures what is left (test_guitars.py, README).

Blocks. `Amp.process` works through its input in blocks of one second and carries every filter's state from one
block to the next, so memory does not grow with the length and the result does not depend on the block size.

Level. The amplifier does not know loudness: `out_db` only brings the three sounds near each other. The
instrument (guitars_overdrive.py) levels every stroke by measurement.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np
from scipy import signal

from core import SR
from core.dsp import biquad

OS = 8                         # oversampling of everything non-linear
BLOCK = SR                     # samples per block
KAISER_BETA = 12.26            # -120 dB side lobes
BIAS = 0.3                     # where a stage rests on its curve, as a share of the firm limit
AMP_VERSION = "a1"


@dataclass(frozen=True)
class Stage:
    gain_db: float             # gain in front of the clipper
    pos: float                 # limit of the firm half-wave (grid conduction)
    neg: float                 # limit of the gradual half-wave (cut-off)
    hp: float                  # Hz: coupling capacitor after the stage
    lp: float                  # Hz: input capacitance of what follows


@dataclass(frozen=True)
class Sound:
    name: str
    tight: tuple               # (Hz, dB): low shelf in front of the first stage
    hump: tuple | None         # (Hz, dB, Q): mid boost in front of the first stage (the pedal before the amp)
    in_lp: float               # Hz: low-pass in front of the first stage
    stages: tuple
    bass: tuple                # (Hz, dB)
    mid: tuple                 # (Hz, dB, Q)
    treble: tuple              # (Hz, dB)
    power_db: float            # drive into the power stage
    presence_db: float         # high shelf at 3.2 kHz after the power stage
    out_db: float              # brings the sound near the reference level (the instrument does the rest)


SOUNDS = {
    # a small amplifier turned up until it just breaks: clean when the strings are touched, a bark when they are hit
    "crunch": Sound("crunch", tight=(110.0, -3.0), hump=None, in_lp=7500.0,
                    stages=(Stage(13.0, 1.0, 1.7, 25.0, 11000.0), Stage(7.0, 1.0, 1.5, 70.0, 9000.0)),
                    bass=(120.0, 1.0), mid=(600.0, -3.0, 0.6), treble=(2800.0, 2.0),
                    power_db=3.0, presence_db=2.0, out_db=-13.0),
    # the stack of a rock band's rhythm guitar: three stages, the bass held back before them
    "rhythm": Sound("rhythm", tight=(260.0, -9.0), hump=None, in_lp=7000.0,
                    stages=(Stage(21.0, 1.0, 1.6, 40.0, 8000.0), Stage(11.0, 1.0, 1.5, 120.0, 7000.0),
                            Stage(7.0, 1.0, 1.4, 120.0, 6500.0)),
                    bass=(110.0, 3.0), mid=(650.0, -4.0, 0.6), treble=(3000.0, 1.0),
                    power_db=2.0, presence_db=3.0, out_db=-14.0),
    # a pedal with a mid hump into a high-gain amplifier: every note is held at the limit for seconds
    "lead": Sound("lead", tight=(300.0, -10.0), hump=(800.0, 7.0, 0.7), in_lp=5500.0,
                  stages=(Stage(26.0, 1.0, 1.6, 40.0, 7000.0), Stage(13.0, 1.0, 1.5, 130.0, 5500.0),
                          Stage(10.0, 1.0, 1.4, 130.0, 5500.0)),
                  bass=(110.0, 2.0), mid=(700.0, 0.0, 0.6), treble=(3000.0, -2.0),
                  power_db=3.0, presence_db=1.0, out_db=-15.0),
}
DEFAULT_SOUND = "rhythm"
GAIN_RANGE = (-18.0, 6.0)      # dB that params.gain may add to the first stage
HISS_DB = -80.0                # dBFS at the input, noise = 1: white noise
HUM = ((50.0, -82.0), (100.0, -86.0), (150.0, -90.0))       # (Hz, dBFS at the input), noise = 1: mains hum


@dataclass(frozen=True)
class Settings:
    """How the amplifier is set for a stroke: params.sound, gain (dB), tone (-1..1), noise (0..1)."""
    sound: str = DEFAULT_SOUND
    gain: float = 0.0
    tone: float = 0.0
    noise: float = 0.0

    def quiet(self) -> "Settings":
        return replace(self, noise=0.0)


# ------------------------------------------------------------------------------------------ building blocks
def _curve(x: np.ndarray, pos: float, neg: float) -> np.ndarray:
    return np.where(x >= 0.0, pos * np.tanh(x / pos), x / np.sqrt(1.0 + (x / neg) ** 2))


def triode(x: np.ndarray, pos: float, neg: float, bias: float = BIAS) -> np.ndarray:
    """Asymmetric soft clipper with unit slope at rest. The curve: the positive half-wave runs into a firm limit
    `pos` (pos x tanh), the negative one into a gradual limit `neg` (x / sqrt(1 + (x / neg)^2)); value, slope and
    curvature are continuous where the two meet. The stage rests at `bias` x pos on the firm side, not in the
    middle, so the curve is bent where the signal sits: a second harmonic from the softest note on."""
    b = bias * pos
    return (_curve(x + b, pos, neg) - pos * np.tanh(bias)) * np.cosh(bias) ** 2


def _one_pole(kind: str, hz: float, fs: float) -> np.ndarray:
    return signal.butter(1, hz, kind, fs=fs, output="sos")


def _shelf1(hz: float, gain_db: float, fs: float, high: bool) -> np.ndarray:
    """First-order shelf: gain_db below (low shelf) or above (high shelf) the corner, 0 dB on the other side."""
    g = 10 ** (gain_db / 20.0)
    k = np.tan(np.pi * hz / fs)
    if high:                                    # H(s) = (g s + w) / (s + w), w = corner x sqrt(g)
        k = k * np.sqrt(g)
        b = np.array([g + k, k - g]) / (1.0 + k)
    else:                                       # H(s) = (s + g w) / (s + w), w = corner / sqrt(g)
        k = k / np.sqrt(g)
        b = np.array([1.0 + g * k, g * k - 1.0]) / (1.0 + k)
    a1 = (k - 1.0) / (1.0 + k)
    return np.array([[b[0], b[1], 0.0, 1.0, a1, 0.0]])


def cabinet_sos(fs: float = SR) -> np.ndarray:
    """The loudspeaker cabinet (see the module text). All of it is our own choice of numbers."""
    rows = [
        biquad("highpass", 82.0, 1.15, 0.0, fs),        # the closed box: nothing below it, a resonance on it
        biquad("peak", 118.0, 1.4, 2.5, fs),            # the thump of four cones in one box
        biquad("peak", 420.0, 1.0, -3.0, fs),           # boxy low mids, a little down
        biquad("peak", 1250.0, 2.5, -1.5, fs),          # the dip before the cone breaks up
        biquad("peak", 2500.0, 1.4, 5.0, fs),           # presence: the cone's first break-up
        biquad("peak", 3700.0, 3.0, 3.0, fs),           # and its second
        signal.butter(6, 5000.0, "low", fs=fs, output="sos"),     # the cone stops radiating: -36 dB per octave
    ]
    return np.concatenate(rows, axis=0)


def _fir(L: int) -> np.ndarray:
    """Linear-phase low-pass at L x 48 kHz for going up and coming down: 40 L + 1 taps, half-way point 24 kHz."""
    return signal.firwin(40 * L + 1, 24000.0, window=("kaiser", KAISER_BETA), fs=SR * L)


# ------------------------------------------------------------------------------------------ the amplifier
class Amp:
    def __init__(self, settings: Settings | str = DEFAULT_SOUND, oversample: int | None = None, cabinet: bool = True,
                 sound: Sound | None = None):
        if isinstance(settings, str):
            settings = Settings(settings)
        self.settings = settings
        self.sound = s = sound or SOUNDS[settings.sound]
        # more gain makes the harmonics reach further: with params.gain above 0 the oversampling doubles
        self.L = L = int(oversample or (2 * OS if settings.gain > 0.0 else OS))
        fs = float(SR * L)
        self.h = _fir(L) if L > 1 else None
        # 48 kHz, before the stages
        pre = [_shelf1(s.tight[0], s.tight[1], SR, high=False)]
        if s.hump:
            pre.append(biquad("peak", s.hump[0], s.hump[2], s.hump[1], SR))
        pre.append(signal.butter(2, s.in_lp, "low", fs=SR, output="sos"))
        self.pre = np.concatenate(pre, axis=0)
        # oversampled: the stages
        self.gains = [10 ** (st.gain_db / 20.0) for st in s.stages]
        self.gains[0] *= 10 ** (float(np.clip(settings.gain, *GAIN_RANGE)) / 20.0)
        self.after = [np.concatenate([_one_pole("high", st.hp, fs), _one_pole("low", st.lp, fs)], axis=0) for st in s.stages]
        tone = float(np.clip(settings.tone, -1.0, 1.0))
        self.stack = np.concatenate([
            _shelf1(s.bass[0], s.bass[1], fs, high=False),
            biquad("peak", s.mid[0], s.mid[2], s.mid[1], fs),
            _shelf1(s.treble[0], s.treble[1] + 6.0 * tone, fs, high=True)], axis=0)
        self.power = 10 ** (s.power_db / 20.0)
        self.post = np.concatenate([
            _shelf1(3200.0, s.presence_db + 2.0 * tone, fs, high=True),
            signal.butter(2, 45.0, "high", fs=fs, output="sos"),
            signal.butter(2, 9000.0, "low", fs=fs, output="sos")], axis=0)
        self.cab = cabinet_sos() if cabinet else None
        self.out = 10 ** (s.out_db / 20.0)

    # ---- the non-linear part of one block, at the oversampled rate (state: one zi per filter group) ----------
    def _zeros(self) -> dict:
        z = {"pre": np.zeros((len(self.pre), 2)), "stack": np.zeros((len(self.stack), 2)),
             "post": np.zeros((len(self.post), 2)), "after": [np.zeros((len(a), 2)) for a in self.after]}
        if self.cab is not None:
            z["cab"] = np.zeros((len(self.cab), 2))
        if self.L > 1:
            z["up"] = np.zeros(40)
            z["down"] = np.zeros(40 * self.L)
        return z

    def _block(self, x: np.ndarray, z: dict) -> np.ndarray:
        L = self.L
        x, z["pre"] = signal.sosfilt(self.pre, x, zi=z["pre"])
        if L > 1:                                   # up: zero-stuff, low-pass (delay 20 L samples of the fast rate)
            buf = np.concatenate([z["up"], x])
            z["up"] = buf[-40:]
            x = signal.upfirdn(L * self.h, buf, up=L)[40 * L: 40 * L + L * (len(buf) - 40)]
        for k, st in enumerate(self.sound.stages):
            x = -triode(self.gains[k] * x, st.pos, st.neg)
            x, z["after"][k] = signal.sosfilt(self.after[k], x, zi=z["after"][k])
        x, z["stack"] = signal.sosfilt(self.stack, x, zi=z["stack"])
        x = np.tanh(self.power * x)
        x, z["post"] = signal.sosfilt(self.post, x, zi=z["post"])
        if L > 1:                                   # down: low-pass, keep every L-th (another 20 L samples)
            buf = np.concatenate([z["down"], x])
            z["down"] = buf[-40 * L:]
            x = signal.upfirdn(self.h, buf, down=L)[40: 40 + (len(buf) - 40 * L) // L]
        if self.cab is not None:
            x, z["cab"] = signal.sosfilt(self.cab, x, zi=z["cab"])
        return x * self.out

    def noise(self, n: int, seed: int) -> np.ndarray:
        """The amplifier's own noise at its input (settings.noise = 1): white hiss and mains hum, seeded."""
        rng = np.random.default_rng(seed)
        x = rng.standard_normal(n) * 10 ** (HISS_DB / 20.0)
        t = np.arange(n) / SR
        for hz, db in HUM:
            x += np.sqrt(2.0) * 10 ** (db / 20.0) * np.sin(2 * np.pi * hz * t + 0.7 * hz / 50.0)
        return x * self.settings.noise

    def process(self, x: np.ndarray, noise_seed: int | None = None, block: int = BLOCK) -> np.ndarray:
        """Mono 48 kHz in, mono 48 kHz out, same length, no delay."""
        x = np.asarray(x, dtype=np.float64)
        n = len(x)
        if self.settings.noise > 0.0 and noise_seed is not None:
            x = x + self.noise(n, noise_seed)
        lag = 40 if self.L > 1 else 0               # the two FIR filters together delay by 40 samples
        x = np.concatenate([x, np.zeros(lag)])
        z = self._zeros()
        out = np.empty(len(x))
        for a in range(0, len(x), block):
            out[a:a + block] = self._block(x[a:a + block], z)
        return out[lag:lag + n]

    def response(self, freqs: np.ndarray) -> np.ndarray:
        """Small-signal gain (dB) at `freqs`: every filter and every stage's gain, the clippers at rest."""
        fs = float(SR * self.L)
        h = np.ones(len(freqs), dtype=complex)
        for sos, rate in [(self.pre, SR)] + [(a, fs) for a in self.after] + [(self.stack, fs), (self.post, fs)] + \
                ([(self.cab, SR)] if self.cab is not None else []):
            h *= signal.sosfreqz(sos, worN=freqs, fs=rate)[1]
        g = float(np.prod(self.gains)) * self.power * self.out
        return 20 * np.log10(np.abs(h) * g + 1e-30)


def cabinet_response(freqs=(60, 82, 100, 118, 200, 420, 800, 1250, 2000, 2500, 3700, 5000, 6000, 8000, 10000)) -> dict:
    f = np.asarray(freqs, dtype=float)
    h = signal.sosfreqz(cabinet_sos(), worN=f, fs=SR)[1]
    ref = np.abs(signal.sosfreqz(cabinet_sos(), worN=[800.0], fs=SR)[1][0])
    return {float(a): round(float(20 * np.log10(abs(b) / ref)), 1) for a, b in zip(f, h)}


if __name__ == "__main__":
    print("cabinet, dB re 800 Hz:", cabinet_response())
    for name in SOUNDS:
        a = Amp(name)
        f = np.array([82.0, 110.0, 220.0, 440.0, 880.0, 1760.0, 3520.0, 5000.0])
        print(f"{name}: small-signal gain (dB) at", " ".join(f"{int(x)}:{g:.1f}" for x, g in zip(f, a.response(f))))
