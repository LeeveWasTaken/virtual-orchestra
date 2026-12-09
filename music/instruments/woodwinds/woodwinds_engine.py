"""The woodwind rendering engine: a monophonic-line ("voice") sampler built for exposed solo wind playing.

What it does beyond core.sampler.Sampler (and why it has its own render_notes):
  * voices      every note is assigned to a monophonic line (a2 = at most two). Within a line a new note
                cuts the previous one like a real player re-tongues (short release) instead of smearing.
  * legato      a slurred note is not a second attack: old and new note crossfade over about one beat
                period of their fundamentals (20-60 ms, sin^1.4 / cos^1.4) centred on the boundary; the new
                note enters its recording in the steady part (no tongue), PHASE-ALIGNED to the old note at
                the crossfade centre (no beating notch), with a small pitch scoop from the previous note
                (12 % of the interval, max 25 cents, tau 22 ms).
  * vibrato     synthetic, on non-vibrato samples, continuous across a slurred line: delayed onset (bloom),
                depth by dynamic (soft = still and dark, mf+ = expressive), by note length (fast notes carry
                little) and by register; rate and depth wander; pitch + amplitude + brightness modulation
                (AM in quadrature with the pitch). Targets = measured vibrato of the library's own vibrato
                recordings (README).
  * dynamics    velocity-layer choice with a NARROW equal-power crossfade that only runs while the dynamic
                moves (a steady note plays one take: no phasing), a knee above f (ff is a few dB over f),
                and a continuous brightness tilt (one-pole high shelf) so dynamics change timbre.
  * colour      per-zone, per-semitone shelf + loudness tables (woodwinds_timbre): brightness smooth across
                keys and takes, loud brighter than soft.
  * takes       tongued notes cycle through the key's take and colour-matched neighbouring takes (pseudo
                round robin); an a2 unison never doubles one take.
  * tuning      every sample is played at its measured pitch (calibration.json); staccato pitch scoops are
                flattened along a measured pitch curve.
  * sustain     slow level drift of a recording is flattened; notes longer than it loop a phase-aligned slice.
  * rumble      per-note zero-phase high-pass at 0.65 f0 (soft takes are lifted up to 30 dB by normalisation).
  * dyn_cal     (flute, oboe; v5) the brightness shelf is loudness-compensated (it colours, velocity alone sets the
                loudness); a per-harmonic zero-phase EQ of the take itself puts it on its layer's envelope
                interpolated between the nearest keys and, towards a layer boundary, on the crossover envelope of the
                two layers; every take carries its measured level, attack and morph residuals (level_calibration.json);
                borrowed round robins only where they reach those colours. Clarinet and bassoon keep the v4 path.
  * v7          bass clarinet and English horn, on the dyn_cal path. The English horn is the oboe with `trans` = -7
                (2/3 speed). The bass clarinet has ONE recorded dynamic: instrument.BassClarinet replaces _morph by a
                zero-phase EQ that follows a measured model of a clarinet's dynamics, and lengthens the attack of soft
                notes (soft_attack below). Nothing else of the engine changed; the six older ids render the same
                samples.
  * v6          piccolo and contrabassoon, on the dyn_cal path. Piccolo: its sustains are recorded WITH vibrato; the
                measured pitch curve is removed when a take is loaded (devibrato) and its level modulation flattened,
                so the vibrato above is the only one; the sustains' attacks serve as second staccato takes.
                Contrabassoon: zones with `trans` = -12 play the bassoon's recording of the same fingering at half
                speed (pitch and formants move down an octave together); what is counted in time (onsets, the
                staccato's body, level flattening) is kept in sounding time.
The variable-rate resampler is a copy of core.resample's windowed-sinc kernel taking a per-sample read
position (needed for vibrato and pitch scoops); core is untouched.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numba import njit
from scipy import signal

from core import SR
from core.dsp import mix_into, raised_cosine, release_curve
from core.events import NoteEvent
from core.instrument import Instrument
from core.samples import load_sample
from woodwinds_timbre import _KW, shelf_fc


def _kweight_sos(fs: float) -> np.ndarray:
    """The K-weighting of woodwinds_timbre._KW for a signal at sample rate fs."""
    from core.dsp import biquad
    return np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0, fs), biquad("highpass", 38.0, 0.5, 0.0, fs)])

CTRL = 32                      # control-rate block (samples) for dynamics / vibrato curves

# ------------------------------------------------------------------------------------- resampling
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
    n, ch = x.shape
    m = len(pos)
    out = np.zeros((m, ch), dtype=np.float32)
    half = zc / cutoff
    for i in range(m):
        p = pos[i]
        ip = int(np.floor(p))
        frac = p - ip
        lo = int(np.ceil(frac - half))
        hi = int(np.floor(frac + half))
        a0 = 0.0
        a1 = 0.0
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
            w = table[i0] + (table[i0 + 1] - table[i0]) * fr
            a0 += w * x[j, 0]
            a1 += w * x[j, 1]
        out[i, 0] = a0 * cutoff
        out[i, 1] = a1 * cutoff
    return out


def vresample(x: np.ndarray, pos: np.ndarray) -> np.ndarray:
    """Read stereo x at fractional positions `pos` (input samples), band-limited for the fastest step."""
    step = np.diff(pos).max() if len(pos) > 1 else 1.0
    cutoff = min(1.0, 1.0 / max(step, 1e-6))
    return _vres(np.ascontiguousarray(x, dtype=np.float32), np.ascontiguousarray(pos, dtype=np.float64),
                 _TABLE, _ZC, _RES, float(cutoff))


# ------------------------------------------------------------------------------------- data
@dataclass
class WZone:
    path: Path
    root: float                 # measured sounding pitch of the file (MIDI, fractional)
    lokey: float
    hikey: float
    layer: float                # dynamic position 0..1 (centre of the SFZ velocity range / 127)
    gain_db: float              # loudness normalisation (calibration)
    rr: int = 0
    start: float = 0.0          # s: where a tongued note starts reading (measured onset - 5 ms)
    entry: float = 0.3          # s: start of the steady sustain (legato / breath entries read from here)
    sus_end: float = 5.0        # s: end of the steady sustain (the player has not started to stop yet)
    length: float = 0.0         # s: file length
    name: str = ""
    nominal: float = 0.0        # the SFZ root (key-centre): zone choice compares against this
    shelf_db: float = 0.0       # static timbre correction (brightness normalisation across layers/keys)
    attack_fade: float = 0.004  # s, fade-in on a tongued start (longer when the slow start was trimmed)
    pcurve: np.ndarray | None = None   # (k, 2) file time s, cents: measured pitch curve (staccato)
    pc_mean: float = 0.0        # energy-weighted mean of the curve (= root - nominal, in cents)
    tail_from: float = 0.0      # s (staccato): end of the tone body; the recorded room tail after it is shortened
    tp: np.ndarray | None = None    # timbre tables (woodwinds_timbre): semitones served,
    tg: np.ndarray | None = None    #   shelf gain (dB) that puts the note on the brightness target,
    tc: np.ndarray | None = None    #   gain (dB) that keeps its K-weighted loudness,
    tcen: np.ndarray | None = None  #   and the resulting harmonic centroid (Hz)
    kc: np.ndarray | None = None    # dynamic tables (flute, oboe; woodwinds_timbre.dyn_tables): loudness compensation
                                    #   per semitone of tp x shelf gain of DYN_GAINS
    hdb: np.ndarray | None = None   #   harmonic levels (dB) of the recording (crossover morph)
    snr: np.ndarray | None = None   #   and how far each harmonic stands above the noise between them (dB)
    lr_p: np.ndarray | None = None  # measured level residual (level_calibration.json): semitones,
    lr_db: np.ndarray | None = None  #   dB that put this take on the instrument's loudness curve there
    mr: dict | None = None          #   and of the crossover morph's modelled loudness compensation, half and fully
                                    #   morphed towards its upper / lower layer boundary: up_h, up, dn_h, dn (dB)
    ar_db: np.ndarray | None = None  #   and the gain (dB) that brings its tongued attack's bump over the steady tone
                                    #   to the articulation's median (sustain; on the lr_p grid)
    trans: float = 0.0              # semitones the zone's KEYS sit away from the file's pitch (contrabassoon: -12, the
                                    #   bassoon's recording of the same fingering at half speed); root stays the
                                    #   file's own pitch, so the read step is 2 ** ((pitch - root) / 12)
    vcurve: np.ndarray | None = None  # (k, 2) file s, cents vs root: the recording's own vibrato and pitch drift
                                    #   (piccolo sustains), removed when the take is loaded (devibrato)
    flat_from: float = 0.0          # s (file): where the level flattening starts if not at `entry` (a transposed
                                    #   zone: the same SOUNDING time after the attack as the others)
    dy_d: np.ndarray | None = None    # bass clarinet (v7), the made dynamics: dynamics d at which the take was measured,
    dy_db: np.ndarray | None = None   #   level residual (dB) there, per d and semitone of lr_p (level_calibration.json)

    def timbre(self, pitch: float) -> tuple[float, float]:
        """(shelf dB, loudness compensation dB) for this recording played at `pitch`."""
        if self.tp is None:
            return self.shelf_db, 0.0
        return float(np.interp(pitch, self.tp, self.tg)), float(np.interp(pitch, self.tp, self.tc))

    def _row(self, tab: np.ndarray, pitch: float) -> np.ndarray:
        x = float(np.clip(pitch, self.tp[0], self.tp[-1]))
        i = min(int(np.searchsorted(self.tp, x, side="right")) - 1, len(self.tp) - 2)
        f = (x - self.tp[i]) / (self.tp[i + 1] - self.tp[i])
        return tab[i] * (1 - f) + tab[i + 1] * f

    def comp(self, pitch: float, g_db):
        """Loudness compensation (dB) of this recording at `pitch` through a shelf of g_db (array ok)."""
        from woodwinds_timbre import DYN_GAINS
        return np.interp(g_db, DYN_GAINS, self._row(self.kc, pitch))

    def resid(self, pitch: float) -> float:
        if self.lr_p is None:
            return 0.0
        return float(np.interp(pitch, self.lr_p, self.lr_db))

    def aresid(self, pitch: float) -> float:
        if self.lr_p is None or self.ar_db is None:
            return 0.0
        return float(np.interp(pitch, self.lr_p, self.ar_db))

    def mresid(self, pitch: float, up: bool, amt: np.ndarray, attack: bool = False) -> np.ndarray:
        """Measured residual (dB) of the morph's loudness compensation at morph amount(s) amt (0 at the take's
        own layer, 0.5 half way, 1 at the boundary); attack: of the tongued attack's bump instead."""
        s = ("a" if attack else "") + ("up" if up else "dn")
        if self.lr_p is None or not self.mr or s not in self.mr:
            return np.zeros_like(amt)
        rh, r1 = (float(np.interp(pitch, self.lr_p, self.mr[k])) for k in (s + "_h", s))
        return np.interp(amt, [0.0, 0.5, 1.0], [0.0, rh, r1])

    def covers(self, p: float) -> bool:
        return self.lokey <= p <= self.hikey


@dataclass
class WArt:
    zones: list[WZone]
    kind: str = "sus"                  # "sus" (held, legato-capable) or "stac" (one-shot)
    dyn_range_db: float = 26.0         # level from d = 0 to d = 1
    gain_db: float = 0.0               # articulation trim (calibrates the -20 LUFS reference)
    vel_curve: float = 1.0
    xfade_half: float = 0.06           # half width (in d units) of the equal-power layer crossfade
    tilt_db: float = 4.0               # brightness tilt at +-tilt_span from a layer's own dynamic
    tilt_span: float = 0.25
    # brightness shelf corner: woodwinds_timbre.shelf_fc (max(1.5 f0, 600 Hz))
    dyn_knee: float = 0.75             # above this dynamic the level rises slower (ff is only a few dB over f)
    dyn_top: float = 0.6               # slope factor above the knee
    tail_tau: float = 0.04             # s, extra decay of a staccato sample's recorded room tail
    release: float = 0.22              # s, natural release when nothing follows
    release_shape: float = 5.0
    attack: float = 0.004              # s, fade-in on a tongued (sample) attack
    max_len: float = 0.8               # s, staccato one-shot cap
    stac_body: float = 0.0             # s (output time): the tone body of a one-shot ends here at the latest, the
                                       # tail decays from it (0 = as recorded). The contrabassoon plays the bassoon's
                                       # staccatos at half speed: their 0.2-0.5 s bodies would last 0.4-1 s


@dataclass
class Vibrato:
    amount: float = 1.0                # default amount (0 = straight tone, e.g. classical clarinet)
    rate: float = 5.2                  # Hz
    depth: tuple = ((60, 8.0), (96, 8.0))   # (pitch, cents sine amplitude) at full amount
    am_db: float = 1.5                 # amplitude modulation (dB, sine amplitude) at full depth
    bright_db: float = 1.0             # brightness modulation of the shelf (dB) at full depth
    delay: float = 0.22                # s before vibrato starts on a fresh (tongued) note
    ramp: float = 0.45                 # s to bloom to full depth
    dyn_lo: float = 0.28               # d below which there is no vibrato (soft = still)
    dyn_hi: float = 0.62               # d above which vibrato is full


def smoothstep(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def _eq_kernel(f_k: np.ndarray, c_db: np.ndarray, n: int = 4095) -> np.ndarray:
    """Zero-phase FIR (odd length n, centred) of the crossover morph: a gain of c_db[k] in a narrow band around
    each harmonic f_k (Gaussian in dB, sigma 0.15 f0: wide enough for vibrato and slur scoops), 0 dB between the
    harmonics. Measured: a broadband version (dB interpolated between harmonics) also lifted the breath and reed
    noise between them and made boosted notes 1.6-3.9 dB louder than its model predicted (README v5)."""
    nf = 16384
    fq = np.fft.rfftfreq(nf, 1 / SR)
    f0 = float(f_k[0])
    sig = 0.15 * f0
    db = np.zeros_like(fq)
    for fk, ck in zip(f_k, c_db):
        sel = np.abs(fq - fk) < 4 * sig
        db[sel] += ck * np.exp(-0.5 * ((fq[sel] - fk) / sig) ** 2)
    h = np.roll(np.fft.irfft(10 ** (db / 20), nf), n // 2)[:n] * np.hanning(n)
    return h


def devibrato(x: np.ndarray, curve: np.ndarray, keep: float = 0.0) -> np.ndarray:
    """The recording with its own pitch movement removed: read along the inverse of its measured pitch curve
    (curve: (k, 2) file seconds, cents relative to the pitch the take is to have), so a recorded vibrato or drift
    becomes a steady tone at that pitch. Variable-rate resampling only (no pitch shifter): the time axis moves by
    the integral of the deviation, under 1 % in rate. keep: share of the movement left in."""
    n = len(x)
    blk = 48                                           # the read rate is set per millisecond
    nb = n // blk + 2
    pos_b = np.arange(nb, dtype=np.float64) * blk
    for _ in range(4):                                 # the deviation belongs to the FILE position: fixed point
        dev = np.interp(pos_b / SR, curve[:, 0], curve[:, 1])
        rate = 2.0 ** (-(1.0 - keep) * dev / 1200.0)
        pos_b = np.concatenate([[0.0], np.cumsum(rate[:-1] * blk)])
    pos = np.interp(np.arange(n, dtype=np.float64), np.arange(nb, dtype=np.float64) * blk, pos_b)
    pos = pos[pos <= n - 1]
    return vresample(x, pos)


def _smooth_noise(n: int, rate_hz: float, fs: float, rng: np.random.Generator) -> np.ndarray:
    """Band-limited wander in about -1..1 (cosine-interpolated random points), at sample rate fs."""
    k = max(3, int(n * rate_hz / fs) + 3)
    pts = rng.uniform(-1, 1, k)
    x = np.arange(n) * rate_hz / fs
    i = np.minimum(x.astype(int), k - 2)
    f = x - i
    w = 0.5 - 0.5 * np.cos(np.pi * f)
    return pts[i] * (1 - w) + pts[i + 1] * w


# ------------------------------------------------------------------------------------- engine
class WindInstrument(Instrument):
    family = "woodwinds"
    max_polyphony = 2
    tail = 1.0
    arts: dict[str, WArt] = {}
    vibrato = Vibrato()
    register_db: tuple = ((0, 0.0), (127, 0.0))   # (pitch, dB) natural register balance
    scoop_frac = 0.12            # legato pitch scoop as a fraction of the interval
    scoop_max = 25.0             # cents
    scoop_tau = 0.022            # s
    xfade_power = 1.4            # slur crossfade sin^p / cos^p: p=1 equal power, 2 = equal amplitude;
                                 # 1.4 = -1.2 dB for unrelated phases, +1.8 dB when in phase
    unison_detune = 4.0          # cents between the two players of an a2 unison
    hp_ratio = 0.65              # per-note rumble filter: zero-phase Butterworth high-pass (6th-order
                                 # magnitude) at hp_ratio x f0
                                 # (a wind note has nothing below its fundamental; what is there is room
                                 # rumble, lifted up to 30 dB by the normalisation of soft recordings)
    LEGATO_GAP = 0.04            # contract: start within 40 ms of the previous end = connected
    ATT_HOLD, ATT_FADE = 0.25, 0.2   # dyn_cal: the attack normalisation holds 0.25 s, then fades out over 0.2 s
    loop_whole_bucket = False    # bass clarinet, English horn (v7): extended() builds a loop buffer as long as its
                                 # 2 s bucket. Built only as long as the FIRST note that asks (the older six), a
                                 # later, longer note of the same take and bucket reads past its end: with loop
                                 # segments under 2 s (the bass clarinet's 0.75-1 s) the same note then rendered
                                 # differently after a shorter one (README v7; the six are left as they are)
    soft_attack = False          # bass clarinet (v7): the attack of a tongued note is slowed, more the softer it is
                                 # (_soften_attack, _attack_time; one recorded dynamic: the ff attack is all there is)
    dyn_cal = False              # flute, oboe (v5): the dynamic tilt is loudness-compensated, crosses the layer
                                 # boundaries on one colour, and every take carries its measured level residual
                                 # (clarinet and bassoon keep the v4 path: The Tithe's outputs are golden-hashed)

    def __init__(self, **options):
        super().__init__(**options)
        self._ext_cache: dict = {}

    # ---- helpers -------------------------------------------------------------------------------
    @staticmethod
    def is_legato(e: NoteEvent) -> bool:
        return e.articulation == "legato" or bool(e.params.get("legato"))

    @staticmethod
    def dyn_db(d, art: WArt):
        """Level (dB) for dynamic d: dyn_range_db per unit of d up to the knee, dyn_top of that above it;
        0 dB at the knee (the art's gain_db then sets the absolute level)."""
        d = np.asarray(d, dtype=float)
        k = art.dyn_knee
        return art.dyn_range_db * (np.minimum(d, k) - k) + art.dyn_range_db * art.dyn_top * (np.maximum(d, k) - k)

    @staticmethod
    def shelf_fc(pitch: float, art: WArt) -> float:
        return shelf_fc(440.0 * 2 ** ((pitch - 69) / 12))

    def note_gain_db(self, pitch: float) -> float:
        pts = np.asarray(self.register_db, dtype=float)
        return float(np.interp(pitch, pts[:, 0], pts[:, 1]))

    def vib_depth(self, pitch: float) -> float:
        pts = np.asarray(self.vibrato.depth, dtype=float)
        return float(np.interp(pitch, pts[:, 0], pts[:, 1]))

    def candidates(self, art: WArt, pitch: float) -> list[WZone]:
        zs = [z for z in art.zones if z.covers(pitch)]
        if not zs:
            dmin = min(abs(z.nominal - pitch) for z in art.zones)
            zs = [z for z in art.zones if abs(z.nominal - pitch) <= dmin + 0.51]
        return zs

    @staticmethod
    def layers(zs) -> list[float]:
        return sorted({round(z.layer, 4) for z in zs})

    @staticmethod
    def layer_weights(d: np.ndarray, levels: list[float], half: float) -> list[np.ndarray]:
        """Equal-power crossfade only within +-half of the midpoint between adjacent layers."""
        k = len(levels)
        if k == 1:
            return [np.ones_like(d)]
        ws = []
        bounds = [(levels[j] + levels[j + 1]) / 2 for j in range(k - 1)]
        # position u_j = 0 below boundary j, 1 above it
        us = [np.clip((d - b + half) / (2 * half), 0.0, 1.0) for b in bounds]
        for j in range(k):
            w = np.ones_like(d)
            if j > 0:
                w = w * np.sin(us[j - 1] * np.pi / 2)
            if j < k - 1:
                w = w * np.cos(us[j] * np.pi / 2)
            ws.append(w)
        return ws

    def _dyn_tilt(self, z: WZone, lv: float, levels: list[float], d: np.ndarray, pitch: float,
                  art: WArt) -> np.ndarray:
        """Brightness shelf (dB) of take z (layer lv) for dynamic d, dyn_cal path: the static colour shelf zg between
        the take's layer boundaries (towards a neighbouring layer the colour moves by the crossover morph instead,
        _morph), the v4 slope (tilt_db per tilt_span) beyond the outermost layers."""
        zg = z.timbre(pitch)[0]
        t = zg + art.tilt_db * np.clip((d - lv) / art.tilt_span, -1.0, 1.0)
        if any(v > lv + 1e-6 for v in levels):
            t = np.where(d > lv, zg, t)
        if any(v < lv - 1e-6 for v in levels):
            t = np.where(d < lv, zg, t)
        return np.clip(t, -12.0, 12.0)

    @staticmethod
    def _key_layer(zs, layer: float, pitch: float) -> list[WZone]:
        """The played key's own takes of one layer (round robins pooled)."""
        pool = [c for c in zs if round(c.layer, 4) == layer]
        if not pool:
            return []
        best = min(abs(c.nominal - pitch) for c in pool)
        return [c for c in pool if abs(c.nominal - pitch) <= best + 1e-6]

    def _layer_env(self, art: WArt, zs, layer: float, pitch: float) -> list:
        """Target (list of (takes, weight), woodwinds_timbre.morph_spec) of one layer's harmonic envelope at `pitch`.
        Sustain: interpolated between the two nearest keys that have the layer (weights by distance), so the colour
        moves smoothly from key to key instead of switching recordings at a zone boundary. Staccato: the played
        key's takes."""
        if art.kind != "sus":
            tk = self._key_layer(zs, layer, pitch)
            return [(tk, 1.0)] if tk else []
        ks = sorted({c.nominal for c in art.zones if abs(c.layer - layer) < 0.05})
        if not ks:
            return []

        def takes(k):
            return [c for c in art.zones if c.nominal == k and abs(c.layer - layer) < 0.05]
        if pitch <= ks[0] or pitch >= ks[-1]:
            return [(takes(ks[0] if pitch <= ks[0] else ks[-1]), 1.0)]
        k1, k2 = max(k for k in ks if k <= pitch), min(k for k in ks if k >= pitch)
        if k1 == k2:
            return [(takes(k1), 1.0)]
        w = (pitch - k1) / (k2 - k1)
        return [(takes(k1), 1.0 - w), (takes(k2), w)]

    def _morph_tab(self, z: WZone, art: WArt, zs, lv: float, nb: float | None, pitch: float):
        """Colour corrections of take z (layer lv) at `pitch` (woodwinds_timbre.morph_spec + EQ kernels): to its
        base envelope (sustain: the layer's envelope between the nearest keys; staccato: none) and, if nb is given,
        to the crossover envelope with the neighbouring layer nb. None if z has no harmonic data. Cached."""
        from woodwinds_timbre import morph_spec
        key = ("morph", z.name, lv, nb, round(pitch, 3))
        if key not in self._ext_cache:
            if z.hdb is None:
                self._ext_cache[key] = None
            else:
                base = (self._layer_env(art, zs, lv, pitch) if art.kind == "sus" else []) or [([z], 1.0)]
                sa = sb = None
                if nb is not None:
                    sa, sb = self._layer_env(art, zs, lv, pitch), self._layer_env(art, zs, nb, pitch)
                    if not sa or not sb:
                        sa = sb = None
                own = (self._key_layer(zs, lv, pitch), self._key_layer(zs, nb, pitch)) if nb is not None else ([], [])
                m = morph_spec(z, base, sa, sb, pitch, *own)
                m["hB"] = _eq_kernel(m["f"], m["cB"]) if np.any(m["cB"]) else None
                m["hT"] = _eq_kernel(m["f"], m["cT"]) if sa else None
                self._ext_cache[key] = m
        return self._ext_cache[key]

    def _morph(self, y: np.ndarray, z: WZone, zs, lv: float, levels: list[float], d: np.ndarray, pitch: float,
               art: WArt, t_idx: np.ndarray | None) -> tuple[np.ndarray, np.ndarray]:
        """Colour morph (dyn_cal), zero-phase per-harmonic EQs of the take itself:
          * base: a sustain take is put on its layer's envelope interpolated between the nearest keys (neighbouring
            notes do not jump in colour at a zone boundary; a borrowed round robin is colour-matched);
          * crossover: as the dynamic d leaves the take's own layer towards a neighbouring layer, the mix moves to
            the crossover envelope (mean of the two layers' envelopes): amount 0 at its own layer, 1 at the
            boundary, where the take on the other side arrives on the same envelope.
        Returns (audio, loudness compensation dB at control rate: the model's + the measured residuals)."""
        from woodwinds_timbre import MORPH_A
        self._att_morph = np.zeros_like(d)     # the attack residual of the morph (read by the caller)
        base = self._morph_tab(z, art, zs, lv, None, pitch)
        if base is None:
            return y, np.zeros_like(d)
        yb = y if base["hB"] is None else signal.fftconvolve(y, base["hB"][:, None], mode="same", axes=0)
        out = yb
        comp = np.full_like(d, base["g"][0])
        for nb, up in ((min([v for v in levels if v > lv + 1e-6], default=None), True),
                       (max([v for v in levels if v < lv - 1e-6], default=None), False)):
            if nb is None:
                continue
            b = 0.5 * (lv + nb)
            amt = np.clip((d - lv) / (b - lv), 0.0, 1.0)
            if amt.max() < 1e-3:
                continue
            tab = self._morph_tab(z, art, zs, lv, nb, pitch)
            if tab is None or tab["hT"] is None:
                continue
            wet = signal.fftconvolve(y, tab["hT"][:, None], mode="same", axes=0)
            if t_idx is None:                    # one-shot (staccato): one amount for the whole note
                out = out + (wet - yb) * float(amt[0])
            else:
                out = out + (wet - yb) * np.interp(np.arange(len(y)), t_idx, amt)[:, None]
            comp = comp + np.interp(amt, MORPH_A, tab["g"]) - tab["g"][0] + z.mresid(pitch, up, amt)
            self._att_morph = self._att_morph + z.mresid(pitch, up, amt, attack=True)
        return out, comp

    xover_reach = 1.12           # dyn_cal: a borrowed take must morph to within x1.12 of the colours it must play
    rr_env_rms = 8.0             # dyn_cal: and its envelope must be within 8 dB rms of the key's (a borrowed oboe take
                                 # 20 dB apart on harmonics 1-2 drifted 3 dB in level over the note, README v5)

    def _reaches(self, v: WZone, art: WArt, zs, lv: float, levels: list[float], d: np.ndarray, pitch: float) -> bool:
        """Whether a borrowed take v can be put on the colours this note needs: its base colour (the key's envelope;
        a take whose missing harmonics cannot be boosted stays apart: oboe C5 at f borrowed a take 1.42x off its
        neighbour, README v5; and one whose envelope is more than rr_env_rms away is another sound) and, where this note's dynamic moves towards a layer boundary, the crossover colour
        (oboe Bb5 borrowing the F5 take stayed 1.26x brighter than the crossover)."""
        tab = self._morph_tab(v, art, zs, lv, None, pitch)
        if tab is not None and (abs(np.log(tab["cbm"] / tab["cbt"])) > np.log(self.xover_reach)
                                or tab["brms"] > self.rr_env_rms):
            return False
        for nb in (min([u for u in levels if u > lv + 1e-6], default=None),
                   max([u for u in levels if u < lv - 1e-6], default=None)):
            if nb is None:
                continue
            b = 0.5 * (lv + nb)
            if float(np.clip((d - lv) / (b - lv), 0.0, 1.0).max()) < 1e-3:
                continue
            tab = self._morph_tab(v, art, zs, lv, nb, pitch)
            if tab is not None and abs(np.log(tab["cm"] / tab["ct"])) > np.log(self.xover_reach):
                return False
        return True

    flatten = 0.8                # share of a recording's slow level drift removed after the attack
    flatten_am = 0.0             # share of the recording's FAST level movement removed after the attack, measured
    am_win = 0.04                # in windows of am_win s of the file (whole periods of the take). Piccolo: the
                                 # amplitude modulation of the library's vibrato (its pitch: devibrato).
                                 # Contrabassoon (0.1 s): the unsteady start of the soft bassoon takes, +-3 dB
                                 # at 2.8 Hz, which half speed stretches over the first two seconds of a note
    rr_colour_tol = 1.2          # a borrowed take's harmonic centroid within x1.2 of the key's own take
    rr_reach = 4.0               # semitones: how far away a recording may be to serve as a round-robin take

    def flattened(self, z: WZone) -> np.ndarray:
        """The recording with its slow level drift (the player's swell or sag over 6-12 s, up to 5 dB)
        mostly removed after the attack: dynamics belong to velocity and expr. 300 ms K-weighted RMS envelope,
        (reference / envelope) ** flatten, reference = median level of the first 1.5 s of the sustain,
        +-6 dB max, faded in over 0.2 s after the steady entry. Cached per recording."""
        key = ("flat", str(z.path))
        if key in self._ext_cache:
            return self._ext_cache[key]
        x = load_sample(z.path)
        if z.vcurve is not None:
            x = devibrato(x, z.vcurve)
            if self.flatten <= 0:
                self._ext_cache[key] = x
        if self.flatten <= 0:
            return x
        m = x.astype(np.float64)
        g0 = z.timbre(z.nominal)[0]       # measure through the zone's own timbre shelf (it is played that way)
        # a transposed zone is heard at 2 ** (trans / 12) of the file's speed: the filters that stand for the
        # listener (shelf, K-weighting) are designed for the file as a signal at that sample rate
        fs = SR * 2.0 ** (z.trans / 12.0)
        if abs(g0) > 0.05:
            alp = np.exp(-2 * np.pi * shelf_fc(440.0 * 2 ** ((z.nominal - 69) / 12)) / fs)
            lp = signal.lfilter([1 - alp], [1, -alp], m, axis=0)
            m = lp + (m - lp) * 10 ** (g0 / 20)
        # K-weighted power summed over both channels, as BS.1770 meters do (the mono sum of these spaced-mic
        # stereo recordings drifts against the channel powers by up to 3 dB)
        kw = _KW if z.trans == 0 else _kweight_sos(fs)
        m = np.sqrt((signal.sosfilt(kw, m, axis=0) ** 2).sum(axis=1))
        hop, win = int(0.05 * SR), int(0.3 * SR)
        c = np.concatenate([[0.0], np.cumsum(m ** 2)])
        idx = np.arange(0, len(m) - win, hop)
        env = np.sqrt((c[idx + win] - c[idx]) / win + 1e-20)
        tc = (idx + win / 2) / SR
        a, b = (z.flat_from or z.entry), z.sus_end
        rmp = 0.2 * 2.0 ** (z.trans / 12.0)          # 0.2 s of sounding time
        sel = (tc >= a) & (tc <= b)
        if sel.sum() < 4:
            return x
        ref = float(np.median(env[(tc >= a) & (tc <= a + 1.5)]))
        gdb = np.clip(-20 * np.log10(env / ref) * self.flatten, -6.0, 6.0)
        gdb = np.where(tc < a, 0.0, gdb)
        gdb = np.where(tc > b, gdb[sel][-1], gdb)
        ramp = smoothstep((tc - a) / rmp)
        gdb = gdb * ramp
        g = 10 ** (np.interp(np.arange(len(m)) / SR, tc, gdb) / 20)
        if self.flatten_am > 0:
            # the fast level movement: a short envelope (whole periods, so a steady tone reads flat) against the
            # 300 ms one, removed after the attack (piccolo: the engine's own vibrato then sets pitch, level and
            # brightness together, and follows the dynamic)
            per = SR / (440.0 * 2.0 ** ((z.root - 69) / 12.0))
            hop2, win2 = int(0.01 * SR), int(self.am_win * SR)
            if win2 < 20 * per:
                win2 = int(round(max(2, round(win2 / per)) * per))
            idx2 = np.arange(0, len(m) - win2, hop2)
            env2 = np.sqrt((c[idx2 + win2] - c[idx2]) / win2 + 1e-20)
            tc2 = (idx2 + win2 / 2) / SR
            am = 20 * np.log10(env2 / np.interp(tc2, tc, env))
            gam = np.clip(-am * self.flatten_am, -6.0, 6.0) * smoothstep((tc2 - a) / 0.2)
            gam = np.where(tc2 > b, 0.0, gam)
            g = g * 10 ** (np.interp(np.arange(len(m)) / SR, tc2, gam) / 20)
        y = (x * g[:, None]).astype(np.float32)
        self._ext_cache[key] = y
        return y

    def extended(self, z: WZone, need: int) -> np.ndarray:
        """The sample, usable up to `need` samples: original up to the loop end, then a phase-aligned
        crossfade loop of the steady part (never the recorded stop of the breath)."""
        x = self.flattened(z)
        b_lim = int(z.sus_end * SR)
        if need <= b_lim:
            return x
        nl = int(np.ceil((need - b_lim) / SR / 2.0)) + 1       # cache by 2 s buckets
        key = (str(z.path), nl)
        if key in self._ext_cache:
            return self._ext_cache[key]
        a = int(max(z.entry + 0.4, 1.0) * SR)
        b = b_lim
        if b - a < int(1.0 * SR):
            a = max(int(z.start * SR) + int(0.1 * SR), b - int(1.0 * SR))
        xf = int(0.25 * SR)
        # phase-align the loop end to the loop start (search +-20 ms for the best correlation)
        m = x[:, 0].astype(np.float64) + x[:, 1]
        L = int(0.05 * SR)
        ref = m[a:a + L]
        best, bi = -2.0, b
        for off in range(-int(0.02 * SR), int(0.02 * SR), 2):
            s = b - xf + off
            seg = m[s:s + L]
            if len(seg) < L or s <= a + xf:
                continue
            c = float(np.dot(ref, seg) / (np.linalg.norm(ref) * np.linalg.norm(seg) + 1e-12))
            if c > best:
                best, bi = c, b + off
        b = bi
        seg = x[a:b].astype(np.float64)
        lin = best > 0.7
        r = np.linspace(0, 1, xf)[:, None]
        fin, fout = (r, 1 - r) if lin else (np.sqrt(r), np.sqrt(1 - r))
        out = x[:b].astype(np.float64)
        target = need + 2 * xf
        if self.loop_whole_bucket:      # as long as the longest note that can ask for this bucket
            target = b_lim + (nl - 1) * 2 * SR + 2 * xf
        while len(out) < target:
            tail = out[-xf:] * fout + seg[:xf] * fin
            out = np.concatenate([out[:-xf], tail, seg[xf:]])
        out = out.astype(np.float32)
        if len(self._ext_cache) > 160:
            self._ext_cache.clear()
        self._ext_cache[key] = out
        return out

    # ---- planning --------------------------------------------------------------------------------
    def plan(self, notes: list[NoteEvent]):
        """Voices (monophonic lines), legato links, the next note of each line, a2 unison flags."""
        N = len(notes)
        voice = [-1] * N
        last: list[int] = []
        i = 0
        while i < N:
            j = i
            while j + 1 < N and abs(notes[j + 1].start - notes[i].start) < 0.005:
                j += 1
            group = list(range(i, j + 1))
            t = notes[i].start
            free = [v for v, k in enumerate(last) if notes[k].end <= t + self.LEGATO_GAP]
            # match new notes (by pitch) to free lines: prefer the same track, then lines ending closest
            # to this start, then voice-leading by pitch order
            group_sorted = sorted(group, key=lambda q: notes[q].pitch)
            if len(free) >= len(group):
                def end_gap(v):
                    return abs(notes[last[v]].end - t)
                cand = sorted(free, key=end_gap)[: len(group)] if len(free) > len(group) else free
                if any(notes[q].track for q in group):
                    for q in group_sorted:
                        same = [v for v in cand if notes[last[v]].track == notes[q].track]
                        pool = same or cand
                        v = min(pool, key=lambda v: (end_gap(v), abs(notes[last[v]].pitch - notes[q].pitch)))
                        voice[q] = v
                        cand = [c for c in cand if c != v]
                else:
                    cand = sorted(cand, key=lambda v: notes[last[v]].pitch)
                    for q, v in zip(group_sorted, cand):
                        voice[q] = v
            else:
                fs = sorted(free, key=lambda v: notes[last[v]].pitch)
                for k, q in enumerate(group_sorted):
                    if k < len(fs):
                        voice[q] = fs[k]
                    else:
                        voice[q] = len(last)
                        last.append(q)
            for q in group:
                if voice[q] < len(last):
                    last[voice[q]] = q
            i = j + 1
        prev_in_voice = [-1] * N
        next_in_voice = [-1] * N
        lastv: dict[int, int] = {}
        for q in range(N):
            v = voice[q]
            if v in lastv:
                prev_in_voice[q] = lastv[v]
                next_in_voice[lastv[v]] = q
            lastv[v] = q
        linked_prev = [-1] * N
        for q in range(N):
            p = prev_in_voice[q]
            if p >= 0 and self.is_legato(notes[q]) and abs(notes[p].end - notes[q].start) < self.LEGATO_GAP \
                    and self.arts[notes[p].articulation].kind == "sus" and self.arts[notes[q].articulation].kind == "sus":
                linked_prev[q] = p
        linked_next = [-1] * N
        for q in range(N):
            if linked_prev[q] >= 0:
                linked_next[linked_prev[q]] = q
        unison = [False] * N
        for q in range(N):
            for p in range(q):
                if voice[p] != voice[q] and abs(notes[p].pitch - notes[q].pitch) < 0.01 \
                        and notes[p].start < notes[q].end and notes[q].start < notes[p].end:
                    unison[q] = True
                    break
        return voice, next_in_voice, linked_prev, linked_next, unison

    # ---- rendering -------------------------------------------------------------------------------
    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        if not notes:
            return out
        voice, nxt, lprev, lnext, unison = self.plan(notes)
        draws = rng.random((len(notes), 12))           # every random choice, drawn in note order
        rr_state = {}
        for q, e in enumerate(notes):
            art = self.arts[e.articulation]
            if art.kind == "stac":
                self._render_stac(out, notes, q, art, draws[q], nxt, unison[q], rr_state)
            elif lprev[q] < 0:                              # head of a (possibly one-note) slurred chain
                chain = [q]
                while lnext[chain[-1]] >= 0:
                    chain.append(lnext[chain[-1]])
                self._render_chain(out, notes, chain, draws, nxt, unison, rr_state)
        return out

    def _hp(self, buf: np.ndarray, pitch: float) -> np.ndarray:
        if self.hp_ratio <= 0:
            return buf
        f = self.hp_ratio * 440.0 * 2 ** ((pitch - 69) / 12)
        sos = signal.butter(3, f, "high", fs=SR, output="sos")
        if len(buf) < 64:
            return buf
        # zero-phase (forward-backward = 6th-order magnitude): no group delay on the attack, so note timing
        # and the phase alignment of slurs are untouched; the buffer starts and ends at zero (fades)
        return signal.sosfiltfilt(sos, buf, axis=0, padtype="constant")

    def _dyn(self, e: NoteEvent, art: WArt, t_rel: np.ndarray) -> np.ndarray:
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            ex = np.interp(np.clip(t_rel, 0.0, e.duration), pts[:, 0], pts[:, 1])
        else:
            ex = np.ones_like(t_rel)
        return np.clip((float(e.velocity) / 127.0) ** art.vel_curve * ex, 0.0, 1.0)

    def _vibrato_curves(self, notes, chain, t0: float, t1: float, draws_head) -> tuple:
        """Chain-wide vibrato at control rate: (times, cents, normalised depth, phase-shifted wave)."""
        vb = self.vibrato
        fs = SR / CTRL
        nb = int(np.ceil((t1 - t0) * fs)) + 2
        tb = t0 + np.arange(nb) / fs
        target = np.zeros(nb)
        dref = np.zeros(nb)
        for k, q in enumerate(chain):
            e = notes[q]
            a = e.start if k > 0 else t0
            b = notes[chain[k + 1]].start if k + 1 < len(chain) else t1
            sel = (tb >= a) & (tb < b) if k + 1 < len(chain) else (tb >= a)
            if not sel.any():
                continue
            art = self.arts[e.articulation]
            amt = float(np.clip(float(e.params.get("vib", vb.amount)), 0.0, 1.5))
            d = self._dyn(e, art, tb[sel] - e.start)
            dyn_f = smoothstep((d - vb.dyn_lo) / (vb.dyn_hi - vb.dyn_lo))
            dur_f = float(smoothstep((e.duration - 0.16) / 0.4))
            depth = self.vib_depth(e.pitch)
            target[sel] = amt * dyn_f * dur_f * depth
            dref[sel] = depth
        # smooth depth changes between notes (tau 120 ms), then the onset bloom of the line
        a = np.exp(-1.0 / (0.12 * fs))
        target = signal.lfilter([1 - a], [1, -a], target, zi=[target[0] * a])[0]
        bloom = smoothstep((tb - t0 - vb.delay) / vb.ramp)
        rng = np.random.default_rng(int(draws_head[0] * 2 ** 31))
        jit_d = 1.0 + 0.12 * _smooth_noise(nb, 0.7, fs, rng)
        jit_r = 1.0 + 0.05 * _smooth_noise(nb, 0.5, fs, rng)
        D = target * bloom * jit_d
        phase = 2 * np.pi * (draws_head[1] + np.cumsum(vb.rate * jit_r) / fs)
        cents = D * np.sin(phase)
        dn = np.where(dref > 0, D / np.maximum(dref, 1e-9), 0.0)
        wave = np.cos(phase)                 # amplitude/brightness in quadrature with the pitch: no
                                             # loudness-weighted pitch bias (in phase gave +1.5 cents)
        return tb, cents, dn * wave

    def _attack_time(self, d0: float, art: WArt) -> float:
        """Fade-in (s) of a tongued SHORT note at dynamic d0 (soft_attack; the instrument overrides it)."""
        return 0.0

    def _soften_attack(self, env: np.ndarray, d0: float, art: WArt) -> None:
        """Shape the start of a tongued held note's envelope, in place (soft_attack; the instrument overrides it)."""

    def _release_for(self, notes, q, nxt, art: WArt) -> float:
        k = nxt[q]
        if k >= 0:
            gap = notes[k].start - notes[q].end
            if gap < art.release:
                return float(np.clip(gap + 0.05, 0.05, art.release))
        return art.release

    def _render_chain(self, out, notes, chain, draws, nxt, unison, rr_state: dict):
        head = notes[chain[0]]
        last = notes[chain[-1]]
        art_last = self.arts[last.articulation]
        rel_last = self._release_for(notes, chain[-1], nxt, art_last)
        t0, t1 = head.start, last.end + rel_last
        vt, vcents, vmod = self._vibrato_curves(notes, chain, t0 - 0.1, t1 + 0.1, draws[chain[0]])
        vb = self.vibrato
        ref = None                      # raw waveform of the previous note around the coming junction
        for k, q in enumerate(chain):
            e = notes[q]
            art = self.arts[e.articulation]
            dr = draws[q]
            conn_in = k > 0
            conn_out = k + 1 < len(chain)
            prev = notes[chain[k - 1]] if conn_in else None
            nx = notes[chain[k + 1]] if conn_out else None
            xf_in = self._xfade_len(prev, e) if conn_in else 0.0
            xf_out = self._xfade_len(e, nx) if conn_out else 0.0
            soft = float(e.params.get("attack", 0.0))
            seg_t0 = e.start - xf_in / 2 if conn_in else e.start
            if conn_out:
                seg_t1 = nx.start + xf_out / 2
            else:
                seg_t1 = e.end + self._release_for(notes, q, nxt, art)
            n_seg = int(np.ceil((seg_t1 - seg_t0) * SR))
            if n_seg <= 0:
                ref = None
                continue
            # control-rate curves for this segment
            nb = n_seg // CTRL + 2
            tb = seg_t0 + np.arange(nb) * CTRL / SR
            ta_idx = (tb - seg_t0) * SR
            d = self._dyn(e, art, tb - e.start)
            cents = np.interp(tb, vt, vcents)
            mod = np.interp(tb, vt, vmod)
            detune = float(e.params.get("detune", 0.0)) + (dr[2] - 0.5) * 1.6
            if unison[q]:
                detune += self.unison_detune
            cents = cents + detune
            if conn_in:
                iv = e.pitch - prev.pitch
                sc = -np.sign(iv) * min(abs(iv) * 100 * self.scoop_frac, self.scoop_max)
                cents = cents + sc * np.exp(-np.maximum(tb - seg_t0, 0) / self.scoop_tau)
            level_db = (self.dyn_db(d, art) + art.gain_db + self.note_gain_db(e.pitch)
                        + (dr[3] - 0.5) * 0.6 + vb.am_db * mod)
            zs = self.candidates(art, e.pitch)
            levels = self.layers(zs)
            weights = self.layer_weights(d, levels, art.xfade_half)
            if len(levels) > 1 and float(d.max() - d.min()) < 0.02:
                # a steady dynamic inside a crossfade band would mix two takes for the whole note (their
                # phases drift: +-2-3 dB of slow beating); a steady note plays ONE take, the shelf tilt
                # bridges the colour. Takes mix only while the dynamic actually moves (crescendo, expr).
                k = int(np.argmax([float(np.mean(w)) for w in weights]))
                weights = [np.ones_like(d) if j == k else np.zeros_like(d) for j in range(len(levels))]
            fc = self.shelf_fc(e.pitch, art)
            alp = np.exp(-2 * np.pi * fc / SR)
            raw = np.zeros((n_seg, 2), dtype=np.float64)
            cents_a = np.interp(np.arange(n_seg), ta_idx, cents)
            fade_att = art.attack
            ic = int(round(xf_in / 2 * SR))
            for li, lv in enumerate(levels):
                w = weights[li]
                if w.max() < 1e-3:
                    continue
                if conn_in:      # slurred: the key's own take (the second player of a unison: a neighbour's)
                    z = self._pick(zs, lv, e.pitch, unison[q], art)
                else:
                    keep = (lambda v, lv=lv: self._reaches(v, art, zs, lv, levels, d, e.pitch)) if self.dyn_cal else None
                    z = self._pick_rr(zs, lv, e.pitch, art, rr_state, dr[5], keep)
                fade_att = max(fade_att, z.attack_fade)
                rd = z.entry + dr[4] * 0.25 if (conn_in or soft > 0) else z.start
                steps = 2.0 ** ((e.pitch - z.root) / 12.0 + cents_a / 1200.0)
                pos = rd * SR + np.concatenate([[0.0], np.cumsum(steps[:-1])])
                x = self.extended(z, int(pos[-1]) + 4096)
                if conn_in and ref is not None:
                    pos = pos + self._align(x, pos, ic, ref, z, prev.pitch, e.pitch)
                y = vresample(x, pos).astype(np.float64)
                zg, zc = z.timbre(e.pitch)
                if self.dyn_cal:      # the shelf colours, it does not change the loudness (README v5)
                    td = self._dyn_tilt(z, lv, levels, d, e.pitch, art)
                    y, mc = self._morph(y, z, zs, lv, levels, d, e.pitch, art, ta_idx)
                    tilt = td + vb.bright_db * mod
                    att = 0.0
                    if not conn_in and soft <= 0:     # a tongued attack: its bump over the tone, normalised
                        att = (z.aresid(e.pitch) + self._att_morph)                             * (1.0 - smoothstep((tb - e.start - self.ATT_HOLD) / self.ATT_FADE))
                    g = 10.0 ** ((level_db + z.gain_db + z.comp(e.pitch, td) + mc + z.resid(e.pitch) + att) / 20.0) * w
                else:
                    tilt = np.clip(art.tilt_db * np.clip((d - lv) / art.tilt_span, -1.0, 1.0) + zg, -12.0, 12.0) \
                        + vb.bright_db * mod
                    g = 10.0 ** ((level_db + z.gain_db + zc) / 20.0) * w
                lp = signal.lfilter([1 - alp], [1, -alp], y, axis=0)
                ga = np.interp(np.arange(n_seg), ta_idx, g)
                tl = 10.0 ** (np.interp(np.arange(n_seg), ta_idx, tilt) / 20.0)
                raw += (lp + (y - lp) * tl[:, None]) * ga[:, None]
            env = np.ones(n_seg)
            pw = self.xfade_power
            if conn_in:
                m = min(n_seg, int(xf_in * SR))
                u = (np.arange(m) + 0.5) / m
                env[:m] *= np.sin(u * np.pi / 2) ** pw
            else:
                fa = soft if soft > 0 else (max(0.025, fade_att) if self.is_legato(e) else fade_att)
                m = min(n_seg, max(1, int(fa * SR)))
                env[:m] *= raised_cosine(m, True)
                if self.soft_attack and soft <= 0:
                    self._soften_attack(env, float(d[0]), art)
            if conn_out:
                m = min(n_seg, int(xf_out * SR))
                u = (np.arange(m) + 0.5) / m
                env[n_seg - m:] *= np.cos(u * np.pi / 2) ** pw
                c = int(round((nx.start - seg_t0) * SR))
                W = self._align_halfwidth(e.pitch, nx.pitch)
                ref = raw[max(0, c - W):c + W].sum(axis=1) if c + W <= n_seg else None
            else:
                g_off = int(round((e.end - seg_t0) * SR))
                if g_off < n_seg:
                    env[g_off:] *= release_curve(n_seg - g_off, art.release_shape)
            mix_into(out, self._hp(raw * env[:, None], e.pitch), int(round(seg_t0 * SR)))

    @staticmethod
    def _align_halfwidth(p_old: float, p_new: float) -> int:
        df = abs(440.0 * (2 ** ((p_new - 69) / 12) - 2 ** ((p_old - 69) / 12)))
        return int(np.clip(0.25 / max(df, 1.0), 0.0015, 0.006) * SR)

    def _align(self, x, pos, ic, ref, z: WZone, p_old: float, p_new: float) -> float:
        """Shift (input samples, within one period of the recording) that puts the new note in phase with
        the old one at the middle of the slur crossfade: no beating notch where both are equally loud."""
        W = self._align_halfwidth(p_old, p_new)
        if ref is None or len(ref) != 2 * W or ic - W < 0 or ic + W > len(pos):
            return 0.0
        period = SR / (440.0 * 2 ** ((z.root - 69) / 12))
        win = pos[ic - W: ic + W]
        best, bs = -2.0, 0.0
        rn = np.linalg.norm(ref) + 1e-12
        for s in np.arange(-0.5, 0.5, 1 / 24) * period:
            yw = vresample(x, win + s).sum(axis=1).astype(np.float64)
            c = float(np.dot(yw, ref) / (np.linalg.norm(yw) * rn + 1e-12))
            if c > best:
                best, bs = c, s
        return float(bs)

    def _xfade_len(self, a: NoteEvent, b: NoteEvent) -> float:
        """Slur crossfade: about one beat period of the two fundamentals (in phase at the centre, the
        notch of the beating falls at the ends where one note is already faint), 20..60 ms."""
        df = abs(440.0 * (2 ** ((b.pitch - 69) / 12) - 2 ** ((a.pitch - 69) / 12)))
        return float(np.clip(1.0 / max(df, 1.0), 0.02, 0.06))

    def _pick(self, zs, layer, pitch, alt: bool, art: WArt) -> WZone:
        pool = [z for z in zs if round(z.layer, 4) == layer]
        if alt:   # a2 unison: the second player uses the neighbouring recording (another "instrument")
            used = {p.path for p in pool}
            others = sorted([z for z in art.zones if round(z.layer, 4) == layer and z.path not in used
                             and abs(z.nominal - pitch) <= 6], key=lambda z: abs(z.nominal - pitch))
            if others:
                return others[0]
        best = min(abs(z.nominal - pitch) for z in pool)
        pool = [z for z in pool if abs(z.nominal - pitch) <= best + 1e-6]
        return sorted(pool, key=lambda z: z.rr)[0]

    def variants(self, zs, layer, pitch, art: WArt) -> list[WZone]:
        """Pseudo round robin for sustained notes (VSCO has one take per key and layer): the key's own
        recording, then the neighbouring recordings of the same layer within 4 semitones (another take of
        the same instrument, slightly different formant position), nearest first, at most 3."""
        own = self._pick(zs, layer, pitch, False, art)
        cands = [z for z in art.zones if z.path != own.path and abs(z.layer - layer) < 0.05
                 and abs(z.nominal - pitch) <= self.rr_reach and z.rr == own.rr]
        if own.tcen is not None:    # only takes of a similar colour (never across the clarinet's break)
            c0 = float(np.interp(pitch, own.tp, own.tcen))
            cands = [z for z in cands if z.tcen is not None
                     and abs(np.log(float(np.interp(pitch, z.tp, z.tcen)) / c0)) < np.log(self.rr_colour_tol)]
        cands.sort(key=lambda z: (abs(z.nominal - pitch), z.nominal))
        return [own] + cands[:2]

    def _pick_rr(self, zs, layer, pitch, art: WArt, rr_state: dict, draw: float, keep=None) -> WZone:
        """Tongued notes cycle through variants(): repeated notes (and a2 unisons) never replay one take.
        keep (dyn_cal): a filter on the borrowed takes (the key's own take always stays)."""
        vs = self.variants(zs, layer, pitch, art)
        if keep is not None:
            vs = vs[:1] + [v for v in vs[1:] if keep(v)]
        key = ("sus", round(pitch, 2), layer)
        idx = rr_state.get(key, int(draw * 1000))
        rr_state[key] = idx + 1
        if len(vs) >= 3:      # own, lower/upper neighbour, own, ... : the key's own take every other time
            order = [0, 1, 0, 2]
            return vs[order[idx % 4]]
        return vs[idx % len(vs)]

    @staticmethod
    def _stac_take(pool: list[WZone], idx: int) -> WZone:
        return pool[idx % len(pool)]

    def _stac_pool(self, zs, lv: float, pitch: float) -> list[WZone]:
        """The one-shot takes a staccato note cycles through: the nearest key's round robins."""
        pool = [z for z in zs if round(z.layer, 4) == lv]
        best = min(abs(z.nominal - pitch) for z in pool)
        return sorted([z for z in pool if abs(z.nominal - pitch) <= best + 1e-6], key=lambda z: z.rr)

    def _render_stac(self, out, notes, q, art: WArt, dr, nxt, alt: bool, rr_state: dict):
        e = notes[q]
        d0 = float(self._dyn(e, art, np.zeros(1))[0])
        zs = self.candidates(art, e.pitch)
        levels = self.layers(zs)
        lv = min(levels, key=lambda v: abs(v - d0))
        pool = self._stac_pool(zs, lv, e.pitch)
        key = (round(e.pitch), lv)
        idx = rr_state.get(key, int(dr[5] * 1000)) + (1 if alt else 0)
        rr_state[key] = idx + 1
        z = self._stac_take(pool, idx)
        detune = float(e.params.get("detune", 0.0)) + (dr[6] - 0.5) * 3.0 + (self.unison_detune if alt else 0.0)
        step0 = 2.0 ** ((e.pitch - z.root) / 12.0 + detune / 1200.0)
        x = load_sample(z.path)
        avail = (len(x) - z.start * SR) / step0
        n_play = int(min(art.max_len * SR, avail))
        k = nxt[q]
        if k >= 0 and notes[k].start < e.start + n_play / SR:      # the next note of this line stops it
            n_play = max(int(0.06 * SR), int((notes[k].start - e.start + 0.03) * SR))
        if n_play <= 64:
            return
        if z.pcurve is not None:
            # flatten the tongued pitch scoop: follow the measured curve, keep 10 % of its movement
            tf = z.start + np.arange(n_play) * step0 / SR
            dev = np.interp(tf, z.pcurve[:, 0], z.pcurve[:, 1]) - z.pc_mean
            steps = step0 * 2.0 ** (-0.9 * dev / 1200.0)
            pos = z.start * SR + np.concatenate([[0.0], np.cumsum(steps[:-1])])
        else:
            pos = z.start * SR + np.arange(n_play) * step0
        y = vresample(x, pos).astype(np.float64)
        zg, zc = z.timbre(e.pitch)
        if self.dyn_cal:
            tilt = float(self._dyn_tilt(z, lv, levels, np.array([d0]), e.pitch, art)[0])
            y, mc = self._morph(y, z, zs, lv, levels, np.array([d0]), e.pitch, art, None)
            level = float(self.dyn_db(d0, art)) + art.gain_db + self.note_gain_db(e.pitch) + z.gain_db \
                + float(z.comp(e.pitch, tilt)) + float(mc[0]) + z.resid(e.pitch) + (dr[7] - 0.5) * 0.8
        else:
            level = float(self.dyn_db(d0, art)) + art.gain_db + self.note_gain_db(e.pitch) + z.gain_db + zc + (dr[7] - 0.5) * 0.8
            tilt = float(np.clip(art.tilt_db * np.clip((d0 - lv) / art.tilt_span, -1.0, 1.0) + zg, -12.0, 12.0))
        fc = self.shelf_fc(e.pitch, art)
        alp = np.exp(-2 * np.pi * fc / SR)
        lp = signal.lfilter([1 - alp], [1, -alp], y, axis=0)
        y = (lp + (y - lp) * 10 ** (tilt / 20)) * 10 ** (level / 20)
        env = np.ones(n_play)
        if z.tail_from > 0:     # shorten the recorded room tail (the hall is added by the mixer)
            tb_out = (z.tail_from - z.start) * SR / step0
            if art.stac_body > 0:
                tb_out = min(tb_out, art.stac_body * SR)
            tt = np.arange(n_play) - tb_out
            env *= np.exp(-np.maximum(tt, 0.0) / (art.tail_tau * SR))
        a = max(1, int(max(art.attack, z.attack_fade) * SR))
        if self.soft_attack:
            a = min(max(a, int(self._attack_time(d0, art) * SR)), n_play // 2)
        env[:a] = raised_cosine(a, True)
        f = min(n_play // 2, int(0.04 * SR))
        env[n_play - f:] *= raised_cosine(f, False)
        y *= env[:, None]
        mix_into(out, self._hp(y, e.pitch), int(round(e.start * SR)))
