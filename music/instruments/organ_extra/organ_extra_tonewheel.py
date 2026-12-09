"""organ_drawbar: the sound-making parts, each a small model of one part of a tonewheel organ and its speaker.

  wheels       91 tonewheels on the published gear ratios (so the tuning is the instrument's: within 0.7 cents of
               equal temperament in the lower 84 wheels, +1.3 to +2.0 cents in the top seven), each a sine with a
               little 2nd and 3rd harmonic, and the leak from the wheel that shares its compartment
  wiring       which wheel a key and a drawbar reach, with the foldback of the bottom and top octaves
  contacts     nine contacts per key closing at slightly different instants, some bouncing: band-limited steps
               (the key click), and a quiet, staggered opening at key-up
  render       sums key x drawbar x wheel into a bus (numba)
  scanner      the vibrato line: nine fixed delay taps and a scanner that crossfades along them and back
  rotary       a two-way rotating speaker: crossover, horn and drum with Doppler, directivity, a cabinet
               reflection, two microphones, speeds that take time to change

Everything is band-limited by construction: the wheels are sums of at most three sines below 18 kHz, the contact
steps come from a windowed-sinc table (nothing above 15 kHz), the delays are read with windowed-sinc interpolation
and nothing shapes the waveform (no overdrive). test_organ_extra.py measures it. See README.md for the sources of
each number and for what is an estimate.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
from numba import njit
from scipy import signal

HERE = Path(__file__).resolve().parent
if str(HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(HERE.parents[1]))

from core import SR  # noqa: E402

# ============================================================================================ the generator
MAIN_SHAFT_HZ = 20.0          # the synchronous motor turns the main shaft 20 times a second (1200 rpm at 60 Hz)
# driving : driven gear teeth for the twelve pitch classes C .. B (the published table of the tonewheel generator)
GEARS = ((85, 104), (71, 82), (67, 73), (105, 108), (103, 100), (84, 77), (74, 64), (98, 80), (96, 74), (88, 64),
         (67, 46), (108, 70))
N_WHEELS = 91
FIRST_MANUAL_WHEEL = 13       # wheels 1-12 feed the pedals only: the manuals fold the 16' of the lowest octave back
DRAWBAR_FEET = ("16'", "5 1/3'", "8'", "4'", "2 2/3'", "2'", "1 3/5'", "1 1/3'", "1'")
DRAWBAR_SEMITONES = (-12, 7, 0, 12, 19, 24, 28, 31, 36)   # wheel offset of each drawbar above the key's 8' wheel
INSTRUMENT_SEED = 1935        # the instrument's own tolerances (wheel levels, harmonics, leak): fixed, not the render seed
TABLE_N = 8192                # points per wheel table (linear interpolation error of a 3rd harmonic: -123 dB)


def wheel_hz(w: int) -> float:
    """Frequency of tonewheel w (1..91). Wheels 1-84: 2, 4, .. 128 teeth per octave on the twelve gear ratios.
    Wheels 85-91 (the top seven) have 192 teeth and run on the gears of F .. B, a fifth below their pitch."""
    pc, octv = (w - 1) % 12, (w - 1) // 12
    if w <= 84:
        a, b = GEARS[pc]
        return MAIN_SHAFT_HZ * a / b * 2 ** (octv + 1)
    a, b = GEARS[pc + 5]
    return MAIN_SHAFT_HZ * a / b * 192


def wheel_for(pitch: int, semitones: int) -> int:
    """The wheel a key (MIDI pitch 36..96 = the manual's 61 keys) reaches through a drawbar: the key's 8' wheel is
    pitch - 23 (low C = wheel 13). Below wheel 13 the 16' repeats its second octave; above wheel 91 everything
    drops an octave, twice if needed (the top octaves of the high drawbars)."""
    w = int(pitch) - 23 + semitones
    if w < FIRST_MANUAL_WHEEL:
        w += 12
    while w > N_WHEELS:
        w -= 12
    return w


def partner(w: int) -> int:
    """The wheel in the same compartment (same shaft, four octaves apart, exactly 16 : 1), or 0. Wheels 44-48
    share their compartments with blanks."""
    if w + 48 <= N_WHEELS:
        return w + 48
    if w - 48 >= 1:
        return w - 48
    return 0


class Generator:
    """The 91 wheels as built: frequency, level, harmonic content and leak of each. Fixed for the instrument."""

    def __init__(self):
        rng = np.random.default_rng(INSTRUMENT_SEED)
        w = np.arange(1, N_WHEELS + 1)
        self.hz = np.array([wheel_hz(int(k)) for k in w])
        self.inc = self.hz / SR                                    # cycles per sample
        # level: flat up to wheel 55, then 0.2 dB less per wheel (the generator's treble taper, an estimate),
        # and +-0.4 dB of calibration tolerance per wheel
        self.level_db = -0.2 * np.clip(w - 55, 0, None) + rng.uniform(-0.4, 0.4, N_WHEELS)
        # harmonics: the lower wheels (13-48, a capacitor each) keep more of their 2nd and 3rd harmonic than the
        # upper ones (49-91, each behind a tuned filter). Estimates, +-2 dB per wheel
        h2 = np.where(w <= 48, -36.0 - 10.0 * np.clip(w - 13, 0, 35) / 35.0, -50.0) + rng.uniform(-2, 2, N_WHEELS)
        h3 = h2 - 6.0 + rng.uniform(-2, 2, N_WHEELS)
        self.h2_db, self.h3_db = h2, h3
        ph2, ph3 = rng.random(N_WHEELS), rng.random(N_WHEELS)
        # leak from the compartment partner: -42 dB +-4 dB (an estimate)
        self.leak_db = -42.0 + rng.uniform(-4, 4, N_WHEELS)
        t = np.arange(TABLE_N + 1) / TABLE_N
        tabs = np.empty((N_WHEELS, TABLE_N + 1))
        for i in range(N_WHEELS):
            a2, a3 = 10 ** (h2[i] / 20), 10 ** (h3[i] / 20)
            tabs[i] = (np.sin(2 * np.pi * t) + a2 * np.sin(2 * np.pi * (2 * t + ph2[i]))
                       + a3 * np.sin(2 * np.pi * (3 * t + ph3[i]))) * 10 ** (self.level_db[i] / 20)
        self.tables = tabs

    def partials(self, w: int, with_leak: bool = True) -> list[tuple[float, float]]:
        """(frequency Hz, level dB re the wheel's fundamental) of everything wheel w puts out: itself, its 2nd and
        3rd harmonic and, if asked, the same three of its compartment partner."""
        i = w - 1
        out = [(self.hz[i], 0.0), (2 * self.hz[i], self.h2_db[i]), (3 * self.hz[i], self.h3_db[i])]
        p = partner(w)
        if with_leak and p:
            j = p - 1
            d = self.leak_db[i] + self.level_db[j] - self.level_db[i]
            out += [(self.hz[j], d), (2 * self.hz[j], d + self.h2_db[j]), (3 * self.hz[j], d + self.h3_db[j])]
        return out


# ============================================================================================ contacts
STEP_HW = 16                  # half width of the band-limited step, samples
STEP_OS = 64                  # table points per sample
STEP_FC = 10000.0             # Hz, -6 dB point of the step's low-pass (stop band from about 14.3 kHz, -90 dB)
EDGE_K = 512                  # samples of detailed gate shape at each end of a note (10.7 ms)
EDGE_PRE = 24                 # samples before the key instant where the detailed shape begins


def _make_step() -> np.ndarray:
    n = 2 * STEP_HW * STEP_OS + 1
    x = (np.arange(n) - STEP_HW * STEP_OS) / STEP_OS                   # samples
    h = np.sinc(2 * STEP_FC / SR * x) * np.kaiser(n, 9.0)
    s = np.cumsum(h)
    return s / s[-1]


_STEP = _make_step()


def bl_step(x: np.ndarray) -> np.ndarray:
    """Band-limited unit step at 0, evaluated at x (samples, any shape)."""
    p = (np.clip(x, -STEP_HW, STEP_HW) + STEP_HW) * STEP_OS
    i = np.minimum(p.astype(np.int64), len(_STEP) - 2)
    f = p - i
    return _STEP[i] + (_STEP[i + 1] - _STEP[i]) * f


def contact_edges(t_on: float, t_off: float, click: float, u: np.ndarray, n_contacts: int
                  ) -> tuple[int, int, np.ndarray, np.ndarray]:
    """Gate of each of a key's contacts around key-down and key-up.

    t_on, t_off in samples (fractional). click 0..1. u: at least 5 * n_contacts uniform random numbers.
    Key-down: contact i closes d_i = 0..2.5 ms after the key (the nine busbar contacts of a key never close
    together), 60 % of them bounce once (open again after 0.15-0.5 ms for 0.1-0.4 ms). Each edge is a band-limited
    step, so the tone starts wherever its wheel happens to be: that is the click. `click` blends these hard gates
    with a 4 ms raised-cosine ramp (click = 0: no click at all).
    Key-up: every contact opens within 3 ms through a 1.5 ms raised cosine: a quick, clean release (the key-up
    click of the real instrument is left out: CONTRACT section 5 asks for clean note-offs).
    Returns (first sample of the on-window, first sample of the off-window, on[n_contacts, EDGE_K], off[...])."""
    s0 = int(math.floor(t_on)) - EDGE_PRE
    e0 = int(math.floor(t_off)) - EDGE_PRE
    k = np.arange(EDGE_K, dtype=np.float64)
    u = u.reshape(5, -1)[:, :n_contacts]
    d = u[0] * 0.0025 * SR
    bounce = u[1] < 0.6
    b0 = d + (0.00015 + 0.00035 * u[2]) * SR
    b1 = b0 + (0.0001 + 0.0003 * u[3]) * SR
    x = (s0 + k)[None, :] - t_on
    hard = bl_step(x - d[:, None])
    hard -= np.where(bounce[:, None], bl_step(x - b0[:, None]) - bl_step(x - b1[:, None]), 0.0)
    ramp = 0.004 * SR
    soft = 0.5 - 0.5 * np.cos(np.pi * np.clip(x / ramp, 0.0, 1.0))
    on = click * hard + (1.0 - click) * soft
    xo = (e0 + k)[None, :] - t_off
    do = u[4] * 0.0015 * SR
    rl = 0.0015 * SR
    off = 0.5 + 0.5 * np.cos(np.pi * np.clip((xo - do[:, None]) / rl, 0.0, 1.0))
    return s0, e0, on, off


# ============================================================================================ voices
@njit(cache=True, fastmath=True)
def render_voices(out, s0, length, env, edge_on, edge_off, v_inc, v_ph, v_amp, v_contact, v_wheel, tables):
    """Adds one note's voices to the mono bus `out`. A voice is one wheel heard through one contact:
    out[s0 + i] += amp * gate(i) * env[i] * table(phase). gate = edge_on for the first K samples, edge_off for the
    last K, 1 between. Phases are those of wheels that never stop: v_ph is the wheel's phase at sample 0 of the
    render, so two keys on the same wheel are in phase and a key's click depends on when it is pressed."""
    n = out.shape[0]
    K = edge_on.shape[1]
    tn = tables.shape[1] - 1
    i_lo = 0 if s0 >= 0 else -s0
    i_hi = length if s0 + length <= n else n - s0
    for v in range(v_inc.shape[0]):
        inc = v_inc[v]
        ph0 = v_ph[v] + inc * s0
        ph0 -= math.floor(ph0)
        a = v_amp[v]
        ci = v_contact[v]
        tab = tables[v_wheel[v]]
        for i in range(i_lo, i_hi):
            if i < K:
                g = edge_on[ci, i]
            elif i >= length - K:
                g = edge_off[ci, i - (length - K)]
            else:
                g = 1.0
            ph = ph0 + inc * i
            ph -= math.floor(ph)
            x = ph * tn
            j = int(x)
            fr = x - j
            out[s0 + i] += a * g * env[i] * (tab[j] + (tab[j + 1] - tab[j]) * fr)


# ============================================================================================ scanner vibrato
SCANNER_HZ = 6.87             # the scanner turns with the run motor: about 412 turns a minute
N_TAPS = 9
# total delay swept by the scanner, ms (the whole line is about 1 ms; V1 and V2 use the first part of it): estimates
VIBRATO_MS = {"v1": 0.35, "v2": 0.65, "v3": 1.0}
FD_HW = 12                    # half width of the fractional-delay kernels (24 taps)
# chorus = straight + vibrato signal. In the bass the two are in phase (they add to twice the level), in the treble
# they are not (they add in power): 0.61 keeps chorus on and off within 1.8 dB of each other over the keyboard
CHORUS_GAIN = 0.61


def _fd_kernel(frac: float) -> np.ndarray:
    """Windowed-sinc kernel k[j], j = -FD_HW+1 .. FD_HW, so that sum_j x[i - j] k[j] = x(i - frac), 0 <= frac < 1."""
    j = np.arange(-FD_HW + 1, FD_HW + 1)
    win = np.kaiser(2 * FD_HW * 64 + 1, 9.0)
    pos = (j - frac) / FD_HW                                           # -1 .. 1 over the window
    w = np.interp(pos, np.linspace(-1, 1, len(win)), win)
    k = np.sinc(j - frac) * w
    return k / k.sum()


@njit(cache=True, fastmath=True)
def _scan(x, kern, dint, pos, out):
    n = x.shape[0]
    hw = kern.shape[1] // 2
    for i in range(n):
        p = pos[i]
        k0 = int(p)
        if k0 > kern.shape[0] - 2:
            k0 = kern.shape[0] - 2
        fr = p - k0
        acc = 0.0
        for t in range(2):
            k = k0 + t
            wgt = fr if t == 1 else 1.0 - fr
            if wgt == 0.0:
                continue
            base = i - dint[k]
            s = 0.0
            for jj in range(kern.shape[1]):
                idx = base - (jj - hw + 1)
                if 0 <= idx < n:
                    s += x[idx] * kern[k, jj]
            acc += wgt * s
        out[i] = acc


def scanner_vibrato(x: np.ndarray, mode: str, phase0: float) -> np.ndarray:
    """The vibrato of a tonewheel organ: the signal runs down a delay line with nine taps, and a scanner turning
    6.87 times a second moves along the taps and back, crossfading from each to the next. The pitch therefore
    swings between two values (the delay is a triangle), which is the instrument's vibrato and no other's.
    mode: v1 v2 v3 (vibrato only) or c1 c2 c3 (chorus: the straight signal mixed with the vibrato signal).
    Every tap is a fixed windowed-sinc delay and the scanner only crossfades: nothing here can alias."""
    mode = mode.lower()
    depth = VIBRATO_MS["v" + mode[1]] * 1e-3 * SR                    # samples, tap 0 .. tap 8
    d = depth * np.arange(N_TAPS) / (N_TAPS - 1)
    dint = np.floor(d).astype(np.int64)
    kern = np.stack([_fd_kernel(float(f)) for f in (d - dint)])
    t = np.arange(len(x)) / SR
    u = SCANNER_HZ * t + phase0
    pos = (N_TAPS - 1) * (1.0 - np.abs(2.0 * (u - np.floor(u)) - 1.0))
    y = np.empty(len(x))
    _scan(np.ascontiguousarray(x, dtype=np.float64), kern, dint, pos, y)
    if mode[0] == "c":
        return CHORUS_GAIN * (x + y)
    return y


def vibrato_cents(mode: str) -> float:
    """Peak pitch deviation of a vibrato mode: the delay is a triangle of depth D at SCANNER_HZ, so the pitch
    sits at +-2 D f for half a turn each."""
    return 1200.0 * math.log2(1.0 + 2.0 * VIBRATO_MS["v" + mode[1]] * 1e-3 * SCANNER_HZ)


# ============================================================================================ rotary speaker
SPEED_OF_SOUND = 343.0
XOVER_HZ = 800.0              # the cabinet's crossover: horn above, bass rotor below
HORN_HZ = {"slow": 0.80, "fast": 6.75, "stop": 0.0}     # about 48 and 405 turns a minute
DRUM_HZ = {"slow": 0.67, "fast": 5.70, "stop": 0.0}     # about 40 and 342 turns a minute
# time constants of the speed changes (the speed approaches its target exponentially). The light horn is quick,
# the heavy drum slow: horn 90 % of the way up in about 1.0 s, down in 1.6 s; drum up in 4.6 s, down in 3.7 s
HORN_TAU = (0.45, 0.70)       # s (speeding up, slowing down)
DRUM_TAU = (2.0, 1.6)
HORN_RADIUS = 0.19            # m, mouth of the horn from the axis
DRUM_RADIUS = 0.08            # m, effective (the drum is a turning baffle under a fixed woofer)
MIC_ANGLE = math.radians(45)  # the two microphones stand at -45 and +45 degrees
HORN_REAR = 0.35              # level of the horn heard from behind (-9 dB), broadband
HORN_DARK = 0.7               # share of the horn's sound that is low-passed (2 kHz) when heard from behind
REFLECT_GAIN = 0.30           # the cabinet wall opposite the horn mouth
REFLECT_DELAY = 0.0022        # s
DRUM_AM = 0.28                # +-2.4 dB
HORN_LP_HZ = 7000.0           # the horn driver's upper limit (2nd order)
ROT_HW = 12                   # half width of the delay-line interpolation kernel (24 taps)
ROT_RES = 256                 # table points per zero crossing


def _make_sinc_table() -> np.ndarray:
    x = np.arange(ROT_HW * ROT_RES + 2) / ROT_RES
    win = np.kaiser(2 * len(x) - 1, 9.0)[len(x) - 1:]
    t = np.sinc(x) * win
    t[x >= ROT_HW] = 0.0
    return t


_SINC = _make_sinc_table()


def rotor_speeds(n: int, changes: list[tuple[float, str]], table: dict, tau: tuple[float, float], phase0: float
                 ) -> tuple[np.ndarray, np.ndarray]:
    """Angle (turns) and speed (Hz) of one rotor per sample. changes: [(time s, "slow" | "fast" | "stop"), ...],
    sorted; the rotor already runs at the first one's speed when the render begins."""
    target = np.empty(n)
    idx = [min(n, max(0, int(round(t * SR)))) for t, _ in changes] + [n]
    target[: idx[0]] = table[changes[0][1]]
    for k, (_, m) in enumerate(changes):
        target[idx[k]: idx[k + 1]] = table[m]
    speed = _lag(target, 1.0 - math.exp(-1.0 / (tau[0] * SR)), 1.0 - math.exp(-1.0 / (tau[1] * SR)),
                 float(table[changes[0][1]]))
    angle = phase0 + np.cumsum(speed) / SR
    return angle, speed


@njit(cache=True)
def _lag(target, c_up, c_down, start):
    out = np.empty_like(target)
    s = start
    for i in range(len(target)):
        v = target[i]
        s += (c_up if v > s else c_down) * (v - s)
        out[i] = s
    return out


@njit(cache=True, fastmath=True)
def _read(x, pos, table, hw, res):
    """x at fractional position pos (windowed sinc, 2 * hw taps)."""
    ip = int(math.floor(pos))
    fr = pos - ip
    acc = 0.0
    n = x.shape[0]
    for k in range(-hw + 1, hw + 1):
        j = ip + k
        if j < 0 or j >= n:
            continue
        d = abs(k - fr) * res
        i0 = int(d)
        w = table[i0] + (table[i0 + 1] - table[i0]) * (d - i0)
        acc += w * x[j]
    return acc


@njit(cache=True, fastmath=True)
def _rotary(hi, hi_dark, lo, ang_h, ang_d, out, table, hw, res, horn_swing, drum_swing, mic, rear, dark, refl_gain,
            refl_delay, drum_am):
    n = hi.shape[0]
    two_pi = 2.0 * math.pi
    for i in range(n):
        ah = two_pi * ang_h[i]
        ad = two_pi * ang_d[i]
        for ch in range(2):
            m = -mic if ch == 0 else mic
            # horn, direct: the mouth is at angle ah; the microphone at m
            c = math.cos(ah - m)
            dly = 0.5 * horn_swing * (1.0 - c)                 # 0 when the mouth faces the microphone
            front = 0.5 + 0.5 * c                              # 1 facing, 0 from behind
            g = rear + (1.0 - rear) * front
            dk = dark * (1.0 - front)
            pos = i - dly
            a = _read(hi, pos, table, hw, res)
            b = _read(hi_dark, pos, table, hw, res)
            v = g * ((1.0 - dk) * a + dk * b)
            # horn, by way of the cabinet wall opposite the mouth: half a turn later, darker, delayed
            c2 = -c
            dly2 = 0.5 * horn_swing * (1.0 - c2) + refl_delay
            v += refl_gain * _read(hi_dark, i - dly2, table, hw, res)
            # drum
            cd = math.cos(ad - m)
            dd = 0.5 * drum_swing * (1.0 - cd)
            v += (1.0 + drum_am * cd) * _read(lo, i - dd, table, hw, res)
            out[i, ch] = v


def rotary(x: np.ndarray, changes: list[tuple[float, str]], phases: tuple[float, float]) -> tuple[np.ndarray, dict]:
    """Mono in, stereo out: the cabinet. Returns (y, {"horn_hz": per-sample speed, "drum_hz": ...})."""
    n = len(x)
    x = np.ascontiguousarray(x, dtype=np.float64)
    lp = signal.butter(2, XOVER_HZ, "low", fs=SR, output="sos")
    hp = signal.butter(2, XOVER_HZ, "high", fs=SR, output="sos")
    lo = signal.sosfilt(lp, signal.sosfilt(lp, x))                      # Linkwitz-Riley, 24 dB per octave
    hi = signal.sosfilt(hp, signal.sosfilt(hp, x))
    hi = signal.sosfilt(signal.butter(2, HORN_LP_HZ, "low", fs=SR, output="sos"), hi)
    hi_dark = signal.sosfilt(signal.butter(1, 2000.0, "low", fs=SR, output="sos"), hi)
    ang_h, sp_h = rotor_speeds(n, changes, HORN_HZ, HORN_TAU, phases[0])
    ang_d, sp_d = rotor_speeds(n, changes, DRUM_HZ, DRUM_TAU, phases[1])
    out = np.empty((n, 2))
    _rotary(hi, hi_dark, lo, ang_h, ang_d, out, _SINC, ROT_HW, ROT_RES,
            2.0 * HORN_RADIUS / SPEED_OF_SOUND * SR, 2.0 * DRUM_RADIUS / SPEED_OF_SOUND * SR, MIC_ANGLE, HORN_REAR,
            HORN_DARK, REFLECT_GAIN, REFLECT_DELAY * SR, DRUM_AM)
    return out, {"horn_hz": sp_h, "drum_hz": sp_d}
