"""The recorder engine: one player per instrument, a monophonic line of tongued, slurred and short notes.

What happens to a recording before it is played (Prepared, once per take and process):
  * one channel    the two microphones are not one picture of these nearly pure tones (README); calibration.json
                   names the channel and the steady window of every take.
  * rumble         zero-phase high-pass at 0.58 x the take's fundamental (0.65 x the lowest note it plays).
  * pitch          the measured pitch curve is removed by reading the file at a varying rate: the take then stands
                   at its equal-tempered pitch at A = 440. 15 % of the movement inside the attack stays (the tongue's
                   small scoop), nothing of the wander after it.
  * level          from the end of the rise on, the K-weighted level (40 ms or 8 periods) is held at the level of the
                   steady window: a held note does not swell or sag by itself; velocity and expr alone move it.
  * layout         attack, then (if the steady window lies later in the file) a phase-aligned crossfade into that
                   window, which loops (whole periods, phase-aligned, linear crossfade) for as long as the note lasts.
What happens when a note is played:
  * tongued        the take from its onset; a new note cuts the previous one (60-140 ms release). A second tongued
                   start per recorded pitch: the recorded staccato's first 85 ms grafted onto the sustain (Graft).
  * slurred        (legato, start within 40 ms of the previous end) no new attack: old and new note crossfade over
                   about one beat period of their fundamentals (15-45 ms), the new one read from its steady window,
                   phase-aligned to the old at the centre, with a small scoop from the old pitch.
  * staccato       a recorded short note, pitch held, or the tongued start of a sustain cut short (a second take and
                   the only one where no usable short note was recorded).
  * dynamics       ONE recorded dynamic. Velocity (and expr) set the level along law_db(); a first-order shelf above
                   1.5 f0 follows it by 0.34 dB per dB (what the recordings' own breath vibrato shows: the upper
                   harmonics move 1.34 dB per dB of the fundamental), loudness-compensated, so velocity is loudness
                   and nothing else. The pitch never follows the level (on the instrument it rises about 3.5 cents
                   per dB: the reason a recorder has so little dynamic range).
  * vibrato        none unless params["vib"] > 0: then the breath vibrato measured on the SusVib takes.
Output is the same signal in both channels (one player, one microphone); the mixer places it.
The variable-rate resampler is a mono copy of core.resample's windowed-sinc kernel taking a read position per sample.
"""
from __future__ import annotations

import numpy as np
from numba import njit
from scipy import signal

from core import SR
from core.dsp import biquad, raised_cosine, release_curve
from core.events import NoteEvent
from core.instrument import Instrument
from core.samples import load_sample
from core.theory import midi_to_hz
from recorders_takes import Take, cal, takes

CTRL = 32                        # control-rate block (samples) for dynamics and vibrato curves
REF_LUFS = -20.0                 # momentary-max loudness of a held note at velocity 96 (CONTRACT 5)
REF_VEL = 96.0
DUAL_MONO_DB = -0.691 + 10 * np.log10(2.0)     # LUFS of a signal in both channels = this + its K-weighted level

# ---- dynamics: level (dB re velocity 96) for the dynamic d = velocity / 127 * expr
KNEE = REF_VEL / 127.0
SLOPE_LO = 22.0                  # dB per unit of d below velocity 96  (velocity 30: -11.4 dB)
SLOPE_HI = 11.0                  # above it: half of that              (velocity 127: +2.7 dB)
NIENTE = 0.08                    # below this d the level also falls with 20 log10(d / NIENTE): expr 0 is silence
TILT_PER_DB = 0.34               # dB of the shelf per dB of level: calibration.json summary.breath, the upper harmonics
                                 # move 1.34 dB per dB of the fundamental inside the recorded breath vibrato
TILT_MIN = -4.0                  # dB
TILT_GRID = np.arange(-4.0, 1.51, 0.25)

# ---- preparation of a take
HP_RATIO = 0.58                  # rumble high-pass corner / the take's fundamental
KEEP_ATTACK = 0.15               # share of the pitch movement left inside a sustain's attack
KEEP_STAC = 0.15                 # and around the mean of a recorded short note
FLAT_MAX_DB = 10.0               # the level flattening moves a take by at most this
SLOW_RISE = 0.07                 # s: a sustain that takes longer from -20 to -3 dB is entered late (LATE_LEAD)
LATE_LEAD = 0.05                 # s before the end of its rise
JUMP_AFTER = 0.25                # s after the end of the rise: where the attack hands over to the steady window
XF_JUMP = 0.06                   # s
XF_LOOP = 0.15                   # s

# ---- playing
RELEASE = 0.14                   # s, when nothing follows (measured: the takes fall 20 dB in 0.05-0.19 s, room included)
RELEASE_SHAPE = 5.0
LEGATO_GAP = 0.04                # contract: a start within 40 ms of the previous end is connected
XF_POWER = 1.4                   # slur crossfade sin^p / cos^p (1 = equal power, 2 = equal amplitude)
SCOOP_FRAC, SCOOP_MAX, SCOOP_TAU = 0.08, 15.0, 0.015     # slur: share of the interval, cents, s
STAC_MAX = 0.5                   # s: longest one-shot
STAC_TAIL_TAU = 0.045            # s: decay laid over a recorded short note's own room tail
STAC_BODY = 0.13                 # s from the read start: the tone body of every short note ends here at the latest
                                 # (the recorded ones last 0.11-0.27 s: left alone, a repeated note limped by 3.7 dB)
TONGUE_TAU = 0.03                # s: decay of a sustain's attack cut to a short note
ATT_TARGET = -1.0                # dB re the steady level: what the first 120 ms of every tongued start are brought
ATT_MAX = 4.0                    # towards (their loudest 100 ms), by at most this; the correction is gone after
                                 # 0.14 s (held until 0.27 s it lifted a slow start's 400 ms loudness by 0.25 dB)
GRAFT_AT, GRAFT_XF = 0.085, 0.05  # s: a recorded short note serves as a held note's second tongued start for
                                 # this long, the last GRAFT_XF of it crossfading into the sustain's steady window
VIB_RATE = 5.42                  # Hz      } the SusVib takes, medians (calibration.json summary.breath): 5.42 Hz,
VIB_DEPTH = 6.0                  # cents   } 7.0 cents, 1.83 dB; "light": vib = 1 is 6 cents
VIB_CENTS_PER_DB = 3.8           # the level follows the pitch, in phase (7.0 cents / 1.83 dB)
VIB_DELAY, VIB_RAMP = 0.15, 0.35

KSOS = np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0, SR), biquad("highpass", 38.0, 0.5, 0.0, SR)])

# ------------------------------------------------------------------------------------- resampling (mono)
_ZC, _RES, _BETA = 32, 512, 9.0     # same kernel as core.resample


def _make_table():
    x = np.arange(_ZC * _RES + 2) / _RES
    win = np.kaiser(2 * len(x) - 1, _BETA)[len(x) - 1:]
    t = np.sinc(x) * win
    t[x >= _ZC] = 0.0
    return t.astype(np.float64)


_TABLE = _make_table()


@njit(cache=True, fastmath=True)
def _vres(x, pos, table, zc, res, cutoff):
    n = len(x)
    m = len(pos)
    out = np.zeros(m, dtype=np.float64)
    half = zc / cutoff
    for i in range(m):
        p = pos[i]
        ip = int(np.floor(p))
        frac = p - ip
        lo = int(np.ceil(frac - half))
        hi = int(np.floor(frac + half))
        acc = 0.0
        for k in range(lo, hi + 1):
            j = ip + k
            if j < 0 or j >= n:
                continue
            d = abs((k - frac) * cutoff)
            if d >= zc:
                continue
            fi = d * res
            i0 = int(fi)
            fr = fi - i0
            acc += (table[i0] + (table[i0 + 1] - table[i0]) * fr) * x[j]
        out[i] = acc * cutoff
    return out


def vresample(x: np.ndarray, pos: np.ndarray) -> np.ndarray:
    """Read mono x at the fractional positions `pos` (input samples), band-limited for the fastest step."""
    step = float(np.diff(pos).max()) if len(pos) > 1 else 1.0
    cutoff = min(1.0, 1.0 / max(step, 1e-6))
    return _vres(np.ascontiguousarray(x, dtype=np.float64), np.ascontiguousarray(pos, dtype=np.float64),
                 _TABLE, _ZC, _RES, float(cutoff))


# ------------------------------------------------------------------------------------- helpers
def smoothstep(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def law_db(d):
    """Level (dB re velocity 96) of the dynamic d (velocity / 127 * expr): rises with d everywhere."""
    d = np.asarray(d, dtype=float)
    db = SLOPE_LO * (np.minimum(d, KNEE) - KNEE) + SLOPE_HI * (np.maximum(d, KNEE) - KNEE)
    return db + 20 * np.log10(np.minimum(np.maximum(d, 1e-5) / NIENTE, 1.0))


def tilt_db(d):
    """Shelf gain (dB) of the dynamic d: the colour's small share of the dynamics."""
    return np.clip(TILT_PER_DB * law_db(d), TILT_MIN, 3.0)


def shelf_fc(pitch: float) -> float:
    return max(1.5 * midi_to_hz(pitch), 600.0)


def _k_power(f: np.ndarray) -> np.ndarray:
    """|K-weighting|^2 at the frequencies f (Hz)."""
    _, h = signal.sosfreqz(KSOS, worN=np.clip(f, 1.0, SR / 2 - 1.0), fs=SR)
    return np.abs(h) ** 2


def _shelf_power(f: np.ndarray, fc: float, tl: float) -> np.ndarray:
    """|response|^2 of the tilt (lowpass + tl x the rest, one pole at fc) at the frequencies f."""
    alp = np.exp(-2 * np.pi * fc / SR)
    lp = (1 - alp) / (1 - alp * np.exp(-2j * np.pi * np.clip(f, 0.0, SR / 2) / SR))
    return np.abs(tl + (1 - tl) * lp) ** 2


def _xfade_append(out: np.ndarray, seg: np.ndarray, xf: int, linear: bool = True) -> np.ndarray:
    r = (np.arange(xf) + 0.5) / xf
    fi, fo = (r, 1 - r) if linear else (np.sqrt(r), np.sqrt(1 - r))
    return np.concatenate([out[:-xf], out[-xf:] * fo + seg[:xf] * fi, seg[xf:]])


def _best_start(y: np.ndarray, ref: np.ndarray, centre: int, per: float) -> tuple[int, float]:
    """The start s within half a period of `centre` where y[s:s+len(ref)] matches ref best: (s, correlation)."""
    L = len(ref)
    rn = np.linalg.norm(ref) + 1e-20
    best, bs = -2.0, centre
    h = int(np.ceil(per / 2))
    for s in range(max(0, centre - h), min(len(y) - L, centre + h) + 1):
        seg = y[s:s + L]
        c = float(np.dot(seg, ref) / (np.linalg.norm(seg) * rn + 1e-20))
        if c > best:
            best, bs = c, s
    return bs, best


def unbend(x: np.ndarray, t_curve: np.ndarray, cents: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """x with the pitch deviation `cents` (given at the FILE times t_curve) removed: read at 2 ** (-cents / 1200)
    of the speed. Returns (audio, the file position of every output sample)."""
    n = len(x)
    blk = 48                                           # the read rate is set per millisecond
    nb = int(n * 1.03) // blk + 2
    pos_b = np.arange(nb, dtype=np.float64) * blk
    for _ in range(4):                                 # the deviation belongs to the file position: fixed point
        rate = 2.0 ** (-np.interp(pos_b / SR, t_curve, cents) / 1200.0)
        pos_b = np.concatenate([[0.0], np.cumsum(rate[:-1] * blk)])
    pos = np.interp(np.arange(nb * blk, dtype=np.float64), np.arange(nb, dtype=np.float64) * blk, pos_b)
    pos = pos[pos <= n - 1]
    return vresample(x, pos), pos


def _attack_db(x: np.ndarray, base_db: float) -> float:
    """What the first 120 ms of a tongued start weigh: their loudest 100 ms (K-weighted) against the steady level."""
    k2 = signal.sosfilt(KSOS, x[: int(0.25 * SR)]) ** 2
    cs = np.concatenate([[0.0], np.cumsum(k2)])
    w, n = int(0.1 * SR), int(0.12 * SR)
    return float(10 * np.log10((cs[w:n + 1] - cs[:n + 1 - w]).max() / w + 1e-30) - base_db)


def _psd(seg: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(frequencies, power per bin) of seg: the bins sum to its mean square."""
    nper = min(8192, len(seg))
    f, p = signal.welch(seg, SR, nperseg=nper, noverlap=nper // 2, window="hann", scaling="density")
    return f, p * (f[1] - f[0])


class _Loud:
    """K-weighted level of a source played at any pitch through any tilt: the level of its reference part, measured
    in the time domain at its own pitch, moved by what the spectrum of that part says a shift and a shelf do."""

    root: float

    def _set_reference(self, seg: np.ndarray, level_db: float) -> None:
        self._f, self._p = _psd(seg)
        self._base = level_db
        self._tab: dict = {}
        self._zero = float(np.interp(0.0, TILT_GRID, self._table(self.root)))

    def _table(self, pitch: float) -> np.ndarray:
        key = round(float(pitch), 3)
        if key not in self._tab:
            f = self._f * 2.0 ** ((pitch - self.root) / 12.0)
            kp = self._p * _k_power(f)
            fc = shelf_fc(pitch)
            self._tab[key] = np.array([10 * np.log10((kp * _shelf_power(f, fc, 10 ** (g / 20))).sum() + 1e-30)
                                       for g in TILT_GRID])
        return self._tab[key]

    def level_k(self, pitch: float, tilt):
        """K-weighted level (dB, mean square) of the reference part played at `pitch` through a shelf of `tilt` dB."""
        return self._base + np.interp(tilt, TILT_GRID, self._table(pitch)) - self._zero


# ------------------------------------------------------------------------------------- takes, ready to play
class Sustain(_Loud):
    """A held take: one channel, pitch and level standing still, attack + looping steady window."""

    def __init__(self, take: Take, pitch_fix: bool = True, level_fix: bool = True, window: bool = True):
        """pitch_fix / level_fix / window = False switch one step off (the README's before / after numbers): the
        take then keeps its own pitch movement (tuned by its mean over the whole note), its own level movement,
        or plays straight through and loops everything after the attack."""
        c = cal(take)
        self.take, self.name, self.root = take, take.key, float(take.pitch)
        f0 = midi_to_hz(take.pitch)
        self.per = SR / f0
        x = np.asarray(load_sample(take.path), dtype=np.float64)[:, c["ch"]]
        x = signal.sosfiltfilt(signal.butter(3, HP_RATIO * f0, "high", fs=SR, output="sos"), x)
        # ---- pitch: everything after the attack goes, 15 % of the attack's own movement stays
        curve = np.asarray(c["curve"], dtype=np.float64) / 10.0
        tc = np.arange(len(curve)) * 0.01
        keep = KEEP_ATTACK * (1.0 - smoothstep((tc - (c["t3"] + 0.05)) / 0.10))
        if pitch_fix:
            y, pos = unbend(x, tc, curve - keep * (curve - c["cents"]))
        else:
            y, pos = x, np.arange(len(x), dtype=np.float64)
            self.root += c["cents_whole_note"][0] / 100.0
        win = c["win"] if window else [c["t3"] + 0.4, c["last"] - 0.15]

        def at(t_file: float) -> float:              # file time -> time in y
            return float(np.searchsorted(pos, t_file * SR)) / SR
        t20, t3, last = at(c["t20"]), at(c["t3"]), at(c["last"])
        wa, wb = at(win[0]), at(win[1])
        # ---- level: held at the steady window's from the end of the rise on
        w = int(round(max(1.0, round(max(0.04 * SR, 8 * self.per) / self.per)) * self.per))
        k2 = signal.sosfilt(KSOS, y) ** 2
        cs = np.concatenate([[0.0], np.cumsum(k2)])
        hop = 120
        idx = np.arange(0, len(y) - w, hop)
        env = np.sqrt((cs[idx + w] - cs[idx]) / w + 1e-30)
        te = (idx + w / 2) / SR
        ref = float(np.median(env[(te >= wa) & (te <= wb)]))
        gdb = np.clip(20 * np.log10(ref / env), -FLAT_MAX_DB, FLAT_MAX_DB)
        gdb = np.where(te > last, np.interp(last, te, gdb), gdb)           # the player's own stop is left alone
        gdb *= smoothstep((te - (t3 - 0.01)) / 0.03)
        if level_fix:
            y = y * 10 ** (np.interp(np.arange(len(y)) / SR, te, gdb) / 20)
        self.rise = t3 - t20
        if self.rise > SLOW_RISE:          # a slow breath-in: enter 50 ms before full level instead of waiting for it
            self.start, self.fade = max(0.0, t3 - LATE_LEAD), 0.015
        else:
            self.start, self.fade = max(0.0, t20 - 0.010), 0.004
        self.t3 = t3
        # ---- layout: attack, (jump into) the steady window, loop
        per = self.per
        ia, ib = int(wa * SR), int(wb * SR)
        j = int((t3 + JUMP_AFTER) * SR)
        xfj = int(XF_JUMP * SR)
        L = int(0.03 * SR)
        if ia > j + int(0.10 * SR):
            s1, _ = _best_start(y, y[j - xfj: j - xfj + L], ia, per)
            comp = _xfade_append(y[:j], y[s1:ib], xfj)
            off = (j - xfj) - s1
            la = s1 + xfj
        else:
            comp, off, la = y[:ib], 0, max(ia, int((t3 + 0.2) * SR))
        xfl = int(min(XF_LOOP, 0.25 * (ib - la) / SR) * SR)
        e0 = ib - xfl - L - 2
        e = la + int(round(np.floor((e0 - per / 2 - la) / per) * per))       # whole periods after the loop start
        e, corr = _best_start(y, y[la: la + L], e, per)
        self._xfl, self._lin = xfl, corr > 0.7
        self._comp = comp[: e + xfl + off].copy()
        self._loop = y[la: e + xfl].copy()
        self.loop_start = (la + off) / SR                  # s in the composed take: start of the steady window
        self.loop_len = (e - la) / SR
        self._ext: dict = {}
        self._set_reference(y[la:e], 20 * np.log10(ref))
        self.att = _attack_db(self._comp[int(self.start * SR):], self._base)

    def extended(self, need: int) -> np.ndarray:
        """The composed take, at least `need` samples long (the steady window repeats)."""
        if need <= len(self._comp):
            return self._comp
        unit = len(self._loop) - self._xfl
        reps = int(np.ceil((need - len(self._comp)) / unit / 4.0)) * 4      # cached in steps of four repeats
        if reps not in self._ext:
            out = self._comp
            for _ in range(reps):
                out = _xfade_append(out, self._loop, self._xfl, self._lin)
            if len(self._ext) > 6:
                self._ext.clear()
            self._ext[reps] = out
        return self._ext[reps]


class Shot(_Loud):
    """A short note: a recorded staccato, or the tongued start of a sustain cut short (`sus` given)."""

    def __init__(self, take: Take, sus: Sustain | None = None, pitch_fix: bool = True, body: float = 0.0):
        """pitch_fix = False: the recorded short note keeps its pitch movement (tuned by its mean); body > 0
        replaces STAC_BODY (99 = as recorded)."""
        self.take, self.root = take, float(take.pitch)
        body = body or STAC_BODY
        f0 = midi_to_hz(take.pitch)
        if sus is not None:
            self.name, self.kind = take.key + "#tongue", "tongue"
            i0 = int(sus.start * SR)
            self.body = min(body, STAC_BODY)
            self.tau, self.fade = TONGUE_TAU, sus.fade
            self.x = sus.extended(i0 + int((self.body + STAC_MAX) * SR) + 64)[i0:]
        else:
            c = cal(take)
            self.name, self.kind = take.key, "stac"
            x = np.asarray(load_sample(take.path), dtype=np.float64)[:, c["ch"]]
            x = signal.sosfiltfilt(signal.butter(3, HP_RATIO * f0, "high", fs=SR, output="sos"), x)
            curve = np.asarray(c["curve"], dtype=np.float64) / 10.0
            tc = np.arange(len(curve)) * 0.01
            if pitch_fix:
                y, pos = unbend(x, tc, curve - KEEP_STAC * (curve - c["cents"]))
            else:
                y, pos = x, np.arange(len(x), dtype=np.float64)
                self.root += c["cents"] / 100.0
            i0 = max(0, int(np.searchsorted(pos, (c["t20"] - 0.008) * SR)))
            self.body = min(body, float(np.searchsorted(pos, c["last"] * SR) - i0) / SR)
            self.tau, self.fade = STAC_TAIL_TAU, 0.003
            self.x = y[i0:]
        # reference part: the loudest 100 ms (K-weighted) of the note as it is played at its own pitch
        n = min(len(self.x), int(STAC_MAX * SR))
        env = np.ones(n)
        tt = np.arange(n) - self.body * SR
        env *= np.exp(-np.maximum(tt, 0.0) / (self.tau * SR))
        z = self.x[:n] * env
        k2 = signal.sosfilt(KSOS, z) ** 2
        w = int(0.1 * SR)
        cs = np.concatenate([[0.0], np.cumsum(k2)])
        i = int(np.argmax(cs[w:] - cs[:-w])) if n > w else 0
        self._set_reference(z[i:i + w], 10 * np.log10((cs[min(n, i + w)] - cs[i]) / w + 1e-30))


class Graft:
    """A second tongued start for a held note: the recorded staccato of the same pitch (or of the note a semitone
    away, moved to it) for its first GRAFT_AT seconds, then, in a phase-aligned crossfade, the sustain's steady
    window (which loops as before). Both stand at the same pitch, so the join is one tone; the staccato is brought
    to the sustain's level first."""

    def __init__(self, sus: Sustain, shot: Shot):
        self.sus, self.root, self.per, self.name = sus, sus.root, sus.per, shot.name + "#graft"
        self.level_k = sus.level_k
        n, xf = int(GRAFT_AT * SR), int(GRAFT_XF * SR)
        head = shot.x if shot.root == sus.root else vresample(shot.x, np.arange(n) * 2.0 ** ((sus.root - shot.root) / 12.0))
        self._head = head[:n] * 10 ** ((sus._base - float(shot.level_k(sus.root, 0.0))) / 20)
        ls = int(sus.loop_start * SR)
        base = sus.extended(ls + n + 4096)
        self._s1, corr = _best_start(base, self._head[n - xf: n - xf + int(0.03 * SR)], ls, sus.per)
        self._xf, self._lin = xf, corr > 0.5
        self.start, self.fade = 0.0, shot.fade
        self.loop_start = (n - xf + max(0, ls - self._s1) + xf) / SR
        self.loop_len = sus.loop_len
        self._ext: dict = {}
        self.att = _attack_db(self.extended(int(0.3 * SR)), sus._base)

    def extended(self, need: int) -> np.ndarray:
        base = self.sus.extended(need + self._s1)
        if len(base) not in self._ext:
            if len(self._ext) > 6:
                self._ext.clear()
            self._ext[len(base)] = _xfade_append(self._head, base[self._s1:], self._xf, self._lin)
        return self._ext[len(base)]


# ------------------------------------------------------------------------------------- the instrument
class Recorder(Instrument):
    family = "woodwinds"
    max_polyphony = 1            # one player
    tail = 0.6
    size = ""                    # soprano | alto | tenor | bass
    MAX_SHIFT = 2.0              # semitones a take may be moved

    def __init__(self, **options):
        super().__init__(**options)
        self._sus_takes = [t for t in takes(self.size, "sus") if "exclude" not in cal(t)]
        self._stac_takes = [t for t in takes(self.size, "stac") if "exclude" not in cal(t)]
        self._prep: dict = {}

    # ---- takes ------------------------------------------------------------------------------------
    def sustain(self, take: Take) -> Sustain:
        k = ("sus", take.key)
        if k not in self._prep:
            o = self.options      # measurement switches (README): create("recorder_alto", pitch_fix=False) ...
            self._prep[k] = Sustain(take, bool(o.get("pitch_fix", True)), bool(o.get("level_fix", True)),
                                    bool(o.get("window", True)))
        return self._prep[k]

    def shot(self, take: Take) -> Shot:
        k = ("shot", take.key)
        if k not in self._prep:
            o = self.options
            self._prep[k] = Shot(take, self.sustain(take) if take.art == "sus" else None,
                                 bool(o.get("pitch_fix", True)), float(o.get("stac_body", 0.0)))
        return self._prep[k]

    def graft(self, take: Take) -> Graft | None:
        """The second tongued start of sustain `take`: the recorded staccato of its pitch, else of the semitone below
        or above it, if there is a usable one."""
        k = ("graft", take.key)
        if k not in self._prep:
            st = sorted([t for t in self._stac_takes if abs(t.pitch - take.pitch) <= 1],
                        key=lambda t: (abs(t.pitch - take.pitch), t.pitch))
            ok = st and self.options.get("graft", True)
            self._prep[k] = Graft(self.sustain(take), self.shot(st[0])) if ok else None
        return self._prep[k]

    def tongued(self, pitch: float) -> list:
        """The sources a tongued held note at `pitch` cycles through: the nearest sustain (the lower one where two
        are equally near) and its graft. ONE recording carries a semitone's held tone: neighbouring recordings differ
        too much in colour to take turns on a repeated note (their harmonic centroids up to 2.7 times apart)."""
        t = self.sustain_takes(pitch)[0]
        return [self.sustain(t)] + ([self.graft(t)] if self.graft(t) is not None else [])

    @staticmethod
    def _nearest(ts: list[Take], pitch: float) -> list[Take]:
        """The takes closest to `pitch` (two when it lies between two), the lower one first."""
        d = min(abs(t.pitch - pitch) for t in ts)
        return sorted([t for t in ts if abs(t.pitch - pitch) <= d + 1e-6], key=lambda t: t.pitch)

    def sustain_takes(self, pitch: float) -> list[Take]:
        return self._nearest(self._sus_takes, pitch)

    def shot_takes(self, pitch: float) -> list[Take]:
        """What a short note at `pitch` cycles through: the nearest recorded staccato and the tongued start of the
        nearest sustain cut short (the lower one where two are equally near: one recording of each kind per
        semitone, as for held notes); whatever lies further away than MAX_SHIFT is left out."""
        out = self._nearest(self._stac_takes, pitch)[:1] + self._nearest(self._sus_takes, pitch)[:1]
        near = [t for t in out if abs(t.pitch - pitch) <= self.MAX_SHIFT + 1e-6]
        return near or [min(out, key=lambda t: abs(t.pitch - pitch))]

    def stretch(self) -> dict:
        """For every semitone and articulation: the takes that play it and how far each is moved (semitones)."""
        out: dict = {}
        for art, fn in (("sustain", lambda p: self.sustain_takes(p)[:1]), ("staccato", self.shot_takes)):
            lo, hi = self.ranges[art]
            out[art] = {p: [(t.key, p - t.pitch) for t in fn(p)] for p in range(int(lo), int(hi) + 1)}
        lo, hi = self.ranges["sustain"]
        out["tongued"] = {p: [(v.name, p - int(v.root)) for v in self.tongued(p)] for p in range(int(lo), int(hi) + 1)}
        return out

    # ---- helpers ----------------------------------------------------------------------------------
    @staticmethod
    def is_legato(e: NoteEvent) -> bool:
        return e.articulation == "legato" or bool(e.params.get("legato"))

    @staticmethod
    def _dyn(e: NoteEvent, t_rel: np.ndarray) -> np.ndarray:
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            ex = np.interp(np.clip(t_rel, 0.0, e.duration), pts[:, 0], pts[:, 1])
        else:
            ex = np.ones_like(t_rel)
        return np.clip(float(e.velocity) / 127.0 * ex, 0.0, 1.0)

    @staticmethod
    def _release_for(notes, q: int) -> float:
        if q + 1 < len(notes):
            gap = notes[q + 1].start - notes[q].end
            if gap < RELEASE:
                return float(np.clip(gap + 0.06, 0.06, RELEASE))
        return RELEASE

    @staticmethod
    def _xfade_len(a: NoteEvent, b: NoteEvent) -> float:
        df = abs(midi_to_hz(b.pitch) - midi_to_hz(a.pitch))
        return float(np.clip(1.0 / max(df, 1.0), 0.015, 0.045))

    @staticmethod
    def _align_halfwidth(p_old: float, p_new: float) -> int:
        df = abs(midi_to_hz(p_new) - midi_to_hz(p_old))
        return int(np.clip(0.25 / max(df, 1.0), 0.0015, 0.006) * SR)

    # ---- rendering --------------------------------------------------------------------------------
    def render_notes(self, notes, n, rng):
        out = np.zeros(n, dtype=np.float64)
        if notes:
            draws = rng.random((len(notes), 8))        # every random choice, drawn in note order
            N = len(notes)
            linked = [False] * N                       # slurred from the previous note
            for q in range(1, N):
                a, b = notes[q - 1], notes[q]
                linked[q] = (self.is_legato(b) and abs(a.end - b.start) < LEGATO_GAP
                             and a.articulation != "staccato" and b.articulation != "staccato")
            rr: dict = {}
            q = 0
            while q < N:
                if notes[q].articulation == "staccato":
                    self._render_shot(out, notes, q, draws[q], rr)
                    q += 1
                    continue
                chain = [q]
                while chain[-1] + 1 < N and linked[chain[-1] + 1]:
                    chain.append(chain[-1] + 1)
                self._render_chain(out, notes, chain, draws, rr)
                q = chain[-1] + 1
        return np.stack([out, out], axis=1)

    def _vibrato(self, notes, chain, t0: float, t1: float, dr) -> tuple | None:
        """Chain-wide breath vibrato at control rate: (times, cents, level dB), or None when no note asks for it."""
        amt = [float(np.clip(float(notes[q].params.get("vib", 0.0)), 0.0, 1.5)) for q in chain]
        if max(amt) <= 0:
            return None
        fs = SR / CTRL
        nb = int(np.ceil((t1 - t0) * fs)) + 2
        tb = t0 + np.arange(nb) / fs
        target = np.zeros(nb)
        for k, q in enumerate(chain):
            a = notes[q].start if k > 0 else t0
            sel = (tb >= a) & (tb < notes[chain[k + 1]].start) if k + 1 < len(chain) else (tb >= a)
            target[sel] = amt[k] * VIB_DEPTH * float(smoothstep((notes[q].duration - 0.16) / 0.4))
        al = np.exp(-1.0 / (0.12 * fs))
        target = signal.lfilter([1 - al], [1, -al], target, zi=[target[0] * al])[0]
        g = np.random.default_rng(int(dr[6] * 2 ** 31))
        pts = g.uniform(-1, 1, (2, nb // int(fs) + 3))
        wander = [np.interp(np.arange(nb) / fs, np.arange(pts.shape[1]), p) for p in pts]
        depth = target * smoothstep((tb - notes[chain[0]].start - VIB_DELAY) / VIB_RAMP) * (1 + 0.10 * wander[0])
        phase = 2 * np.pi * (dr[7] + np.cumsum(VIB_RATE * (1 + 0.04 * wander[1])) / fs)
        cents = depth * np.sin(phase)
        am = cents / VIB_CENTS_PER_DB
        # louder while sharp: the loudness-weighted pitch reads sharp by depth^2 * ln10 / (20 * cents per dB), the
        # plain mean does not; half of it is taken off, so both stay within half a cent
        return tb, cents - 0.5 * depth ** 2 * np.log(10) / (20 * VIB_CENTS_PER_DB), am

    def _pick_sustain(self, pitch: float, tongued: bool, rr: dict, draw: float):
        """The source of a held note: slurred and breathed entries read the nearest sustain's steady window; a
        tongued note takes the next of tongued(): a repeated note is not one attack replayed."""
        if not tongued:
            return self.sustain(self.sustain_takes(pitch)[0])
        vs = self.tongued(pitch)
        key = ("sus", round(pitch, 2))
        i = rr.get(key, int(draw * 1000))
        rr[key] = i + 1
        return vs[i % len(vs)]

    def _render_chain(self, out, notes, chain, draws, rr: dict) -> None:
        head, last = notes[chain[0]], notes[chain[-1]]
        vib = self._vibrato(notes, chain, head.start - 0.1, last.end + RELEASE + 0.1, draws[chain[0]])
        ref = None                      # the previous note's waveform around the coming junction
        for k, q in enumerate(chain):
            e = notes[q]
            dr = draws[q]
            conn_in, conn_out = k > 0, k + 1 < len(chain)
            prev = notes[chain[k - 1]] if conn_in else None
            nx = notes[chain[k + 1]] if conn_out else None
            xf_in = self._xfade_len(prev, e) if conn_in else 0.0
            xf_out = self._xfade_len(e, nx) if conn_out else 0.0
            soft = float(e.params.get("attack", 0.0))
            seg_t0 = e.start - xf_in / 2 if conn_in else e.start
            seg_t1 = nx.start + xf_out / 2 if conn_out else e.end + self._release_for(notes, q)
            n_seg = int(np.ceil((seg_t1 - seg_t0) * SR))
            if n_seg <= 8:
                ref = None
                continue
            nb = n_seg // CTRL + 2
            tb = seg_t0 + np.arange(nb) * CTRL / SR
            ti = (tb - seg_t0) * SR
            d = self._dyn(e, tb - e.start)
            cents = np.full(nb, float(e.params.get("detune", 0.0)) + (dr[2] - 0.5) * 1.6)
            level = law_db(d) + (dr[3] - 0.5) * 0.3
            if vib is not None:
                cents = cents + np.interp(tb, vib[0], vib[1])
                level = level + np.interp(tb, vib[0], vib[2])
            if conn_in:
                iv = e.pitch - prev.pitch
                sc = -np.sign(iv) * min(abs(iv) * 100 * SCOOP_FRAC, SCOOP_MAX)
                cents = cents + sc * np.exp(-np.maximum(tb - seg_t0, 0) / SCOOP_TAU)
            src = self._pick_sustain(e.pitch, not conn_in and soft <= 0, rr, dr[5])
            if not conn_in and soft <= 0 and self.options.get("att_fix", True):
                # every tongued start weighs the same (the takes' own attacks differ by up to 3 dB, and a slow
                # sustain entered late starts softer than a grafted staccato: a repeated note would limp)
                level = level + float(np.clip(ATT_TARGET - src.att, -ATT_MAX, ATT_MAX)) * (1.0 - smoothstep((tb - e.start - 0.08) / 0.06))
            steps = 2.0 ** ((e.pitch - src.root) / 12.0 + np.interp(np.arange(n_seg), ti, cents) / 1200.0)
            rd = src.loop_start + dr[4] * min(0.3, 0.5 * src.loop_len) if (conn_in or soft > 0) else src.start
            pos = rd * SR + np.concatenate([[0.0], np.cumsum(steps[:-1])])
            x = src.extended(int(pos[-1]) + 4096)
            ic = int(round(xf_in / 2 * SR))
            if conn_in and ref is not None and self.options.get("align", True):
                pos = pos + self._align(x, pos, ic, ref, src, prev.pitch, e.pitch)
            y = vresample(x, pos)
            tl = tilt_db(d)
            g = level + REF_LUFS - DUAL_MONO_DB - src.level_k(e.pitch, tl)
            alp = np.exp(-2 * np.pi * shelf_fc(e.pitch) / SR)
            lp = signal.lfilter([1 - alp], [1, -alp], y)
            idx = np.arange(n_seg)
            raw = (lp + (y - lp) * 10 ** (np.interp(idx, ti, tl) / 20)) * 10 ** (np.interp(idx, ti, g) / 20)
            env = np.ones(n_seg)
            if conn_in:
                m = min(n_seg, int(xf_in * SR))
                env[:m] *= np.sin((np.arange(m) + 0.5) / m * np.pi / 2) ** XF_POWER
            else:
                fa = soft if soft > 0 else (max(0.025, src.fade) if self.is_legato(e) else src.fade)
                m = min(n_seg, max(1, int(fa * SR)))
                env[:m] *= raised_cosine(m, True)
            if conn_out:
                m = min(n_seg, int(xf_out * SR))
                env[n_seg - m:] *= np.cos((np.arange(m) + 0.5) / m * np.pi / 2) ** XF_POWER
                c = int(round((nx.start - seg_t0) * SR))
                W = self._align_halfwidth(e.pitch, nx.pitch)
                ref = raw[c - W:c + W] if 0 <= c - W and c + W <= n_seg else None
            else:
                g_off = int(round((e.end - seg_t0) * SR))
                if g_off < n_seg:
                    env[g_off:] *= release_curve(n_seg - g_off, RELEASE_SHAPE)
            self._mix(out, raw * env, int(round(seg_t0 * SR)))

    def _align(self, x, pos, ic: int, ref, src, p_old: float, p_new: float) -> float:
        """Shift (input samples, within one period of the take) that puts the new note in phase with the old one at
        the middle of the slur crossfade: no notch where both are equally loud."""
        W = self._align_halfwidth(p_old, p_new)
        if ref is None or len(ref) != 2 * W or ic - W < 0 or ic + W > len(pos):
            return 0.0
        win = pos[ic - W: ic + W]
        rn = np.linalg.norm(ref) + 1e-12
        best, bs = -2.0, 0.0
        for s in np.arange(-0.5, 0.5, 1 / 24) * src.per:
            yw = vresample(x, win + s)
            c = float(np.dot(yw, ref) / (np.linalg.norm(yw) * rn + 1e-12))
            if c > best:
                best, bs = c, float(s)
        return bs

    def _render_shot(self, out, notes, q: int, dr, rr: dict) -> None:
        e = notes[q]
        ts = self.shot_takes(e.pitch)
        key = ("shot", round(e.pitch))
        i = rr.get(key, int(dr[5] * 1000))
        rr[key] = i + 1
        src = self.shot(ts[i % len(ts)])
        d = float(self._dyn(e, np.zeros(1))[0])
        cents = float(e.params.get("detune", 0.0)) + (dr[2] - 0.5) * 2.4
        step = 2.0 ** ((e.pitch - src.root) / 12.0 + cents / 1200.0)
        n_play = int(min(STAC_MAX * SR, (len(src.x) - 8) / step))
        if q + 1 < len(notes) and notes[q + 1].start < e.start + n_play / SR:      # the next note of the line stops it
            n_play = max(int(0.06 * SR), int((notes[q + 1].start - e.start + 0.03) * SR))
        if n_play <= 64:
            return
        y = vresample(src.x, np.arange(n_play) * step)
        tl = float(tilt_db(d))
        g = float(law_db(d)) + (dr[3] - 0.5) * 0.4 + REF_LUFS - DUAL_MONO_DB - float(src.level_k(e.pitch, tl))
        alp = np.exp(-2 * np.pi * shelf_fc(e.pitch) / SR)
        lp = signal.lfilter([1 - alp], [1, -alp], y)
        y = (lp + (y - lp) * 10 ** (tl / 20)) * 10 ** (g / 20)
        env = np.exp(-np.maximum(np.arange(n_play) - src.body * SR / step, 0.0) / (src.tau * SR))
        a = max(1, int(src.fade * SR))
        env[:a] *= raised_cosine(a, True)
        f = min(n_play // 2, int(0.03 * SR))
        env[n_play - f:] *= raised_cosine(f, False)
        self._mix(out, y * env, int(round(e.start * SR)))

    @staticmethod
    def _mix(out: np.ndarray, buf: np.ndarray, start: int) -> None:
        if start >= len(out) or start + len(buf) <= 0:
            return
        s0 = max(0, start)
        b0 = s0 - start
        n = min(len(buf) - b0, len(out) - s0)
        out[s0:s0 + n] += buf[b0:b0 + n]
