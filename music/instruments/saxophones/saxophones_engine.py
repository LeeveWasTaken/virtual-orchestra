"""The saxophone engine: one player, one line, built for exposed solo playing.

  * source      one channel of each take (VCSL's widely spaced pair is anything from in phase to in antiphase
                per note; the mixer narrows woodwinds, which would cancel up to 13 dB of a note; the other
                libraries are mono files): the output is a
                centred mono source, the hall gives it its space. Each take is loaded once, the tongue's pitch scoop
                at its start mostly removed along the measured pitch curve, the slow level drift of a sustain
                removed after the attack, and for long notes a phase-aligned loop of its steady part appended.
  * line        a new note stops the previous one, as a player re-tongues. A slurred note (articulation "legato",
                starting within 40 ms of the previous end) is no second attack: old and new note crossfade over
                about one beat period of their fundamentals (20-60 ms), the new one entering its recording in the
                steady tone, phase-aligned to the old one at the middle of the crossfade, with a short pitch glide.
  * dynamics    velocity x expr = d. The level follows d (32 dB per unit up to velocity 96, 55 % of that above),
                the colour follows it too (saxophones_timbre: the measured spectral tilt, continuous over the whole
                range and across the two recorded layers). One take per note: the soft take below the middle
                between the layers, the loud one above; a note whose dynamic moves keeps its take and blends
                filtered versions of it. Every take carries its measured level residual per pitch and colour
                (level_calibration.json), so loudness rises with velocity at every semitone.
  * vibrato     synthetic on the non-vibrato takes, modelled on the library's own vibrato takes (rate, depth by
                register, bloom after the onset, brightness against the pitch): little on short notes, growing on
                long ones, `params.vib` scales it, 0 switches it off. Symmetric about the pitch.
  * staccato    the recorded short notes: body as long as written (at most as recorded), then a quick decay.
  * marcato     a tongued sustain with an accent: level and colour start above the note's dynamic and fall to it.
  * takes       repeated notes cycle through the key's take and its neighbours' (two semitones away at most), all
                filtered onto the played key's envelope: same colour, another performance.

What the saxophones added after the tenor switch on (class attributes; off, the tenor and the saxello render as
they were first committed):
  * sets        an articulation with recordings of its own (the baritone's `subtone`): its takes, its colour model
  * nearest     recordings in more than two dynamics (the baritone's four staccato layers): the layer a colour
                falls to, layers handing over in their recorded order (layer_takes)
  * d_soft, d_loud   where the two recorded sustain dynamics sit on the velocity axis
  * disperse    a take recorded from a hand's breadth is a pulse train (crest up to 17 dB): its partials are spread
                over one period of the note by an all-pass, as a room would (_disperse)
  * bright_cal  a staccato's colour measured on the render (its attack is brighter than its body)
  * steady_cal  the level table measured on the HELD level, and the bump of a tongued attack over it brought to
                one size (Take.att)
  * scoop_cal   the attack's pitch contour measured on the prepared take and taken out (Take.pfix)

The variable-rate resampler is core.resample's windowed-sinc kernel with a read position per sample (as in the
woodwinds folder; core is untouched). The slur (crossfade length, phase alignment) follows the woodwinds engine.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numba import njit
from scipy import signal

from core import SR
from core.analysis import _kweight
from core.dsp import raised_cosine, release_curve
from core.events import NoteEvent
from core.instrument import Instrument
from core.samples import load_sample
from saxophones_calib import hz
from saxophones_timbre import BOOST_MAX, GRID, J_HI, J_LO, NTAP, Colour, Take, kw_gain_at, s_of_d

CTRL = 32                      # control-rate block (samples) for dynamics and vibrato
HELD = ("nv", "sub")           # styles of takes that are held: levelled over their length, looped when too short
LUFS_MONO = 2.32               # a mono signal in both channels reads this much over its own K-weighted level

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
        a = 0.0
        for k in range(lo, hi + 1):
            j = ip + k
            if j < 0 or j >= n:
                continue
            d = abs((k - frac) * cutoff)
            if d >= zc:
                continue
            fi = d * res
            i0 = int(fi)
            a += (table[i0] + (table[i0 + 1] - table[i0]) * (fi - i0)) * x[j]
        out[i] = a * cutoff
    return out


def vresample(x: np.ndarray, pos: np.ndarray) -> np.ndarray:
    """Read mono x at fractional positions `pos` (input samples), band-limited for the fastest step."""
    step = float(np.diff(pos).max()) if len(pos) > 1 else 1.0
    cutoff = min(1.0, 1.0 / max(step, 1e-6))
    return _vres(np.ascontiguousarray(x, dtype=np.float64), np.ascontiguousarray(pos, dtype=np.float64),
                 _TABLE, _ZC, _RES, float(cutoff))


def smoothstep(x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def _smooth_noise(n: int, rate_hz: float, fs: float, rng: np.random.Generator) -> np.ndarray:
    """Band-limited wander in about -1..1 (cosine-interpolated random points), at sample rate fs."""
    k = max(3, int(n * rate_hz / fs) + 3)
    pts = rng.uniform(-1, 1, k)
    x = np.arange(n) * rate_hz / fs
    i = np.minimum(x.astype(int), k - 2)
    w = 0.5 - 0.5 * np.cos(np.pi * (x - i))
    return pts[i] * (1 - w) + pts[i + 1] * w


@dataclass
class Vibrato:
    """The engine's vibrato at amount 1 = the library's vibrato takes (calibration.json, README)."""
    amount: float = 1.0
    rate: float = 4.93                 # Hz
    depth: tuple = ((44, 9.0), (88, 9.0))   # (pitch, cents sine amplitude)
    am_db: float = 0.9                 # level modulation (dB, sine amplitude), in quadrature with the pitch
    bright: float = 0.3                # colour modulation (units of s), against the pitch: brightest at its bottom
    delay: float = 0.15                # s after a note's start before it begins
    ramp: float = 0.6                  # s to full depth: half depth 0.45 s, full 0.75 s after the start
    short: float = 0.25                # a note this short carries none
    long: float = 0.85                 # a note this long carries all of it
    soft: float = 0.6                  # share left at the softest dynamics


# ------------------------------------------------------------------------------------- engine
class SaxEngine(Instrument):
    family = "woodwinds"
    max_polyphony = 1
    tail = 1.0
    SUSTAINED = ("sustain", "legato", "marcato")       # held articulations: they can be slurred to one another
    takes_sus: list[Take] = []
    takes_stac: list[Take] = []
    colour_sus: Colour | None = None
    colour_stac: Colour | None = None
    sets: dict = {}              # articulation -> (takes, colour) for articulations with recordings of their own
                                 # (the baritone's subtone and growl); every other held one plays the sustains
    nearest: tuple = ()          # articulations whose takes come in SEVERAL recorded dynamics: the layer that
                                 # stands nearest to the wanted colour plays (the baritone's four staccato layers)
    d_soft, d_loud = 0.55, 0.80  # where the two recorded dynamics of the sustains sit on d = velocity / 127
    borrow_layer = 0             # semitones: a key that lacks a dynamic (its take was left out) takes it from a
                                 # neighbour this near; 0 = it plays its other dynamic instead
    vibrato = Vibrato()
    # level
    ref_lufs = -20.0             # at velocity 96 (CONTRACT 5)
    dyn_ref = 96.0 / 127.0
    dyn_range_db = 32.0          # per unit of d below the reference velocity
    dyn_top = 0.55               # share of that slope above it (ff is a few dB over f)
    sus_gain_db = 0.0
    stac_gain_db = 0.0           # staccato against the sustain's level at the same velocity
    register_db: tuple = ((0, 0.0), (127, 0.0))      # (pitch, dB): the instrument's balance of registers
    # line
    LEGATO_GAP = 0.04
    release = 0.14               # s, when nothing follows
    release_shape = 5.0
    scoop_frac, scoop_max, scoop_tau = 0.08, 15.0, 0.018     # slur glide: share of the interval, cents, s
    xfade_power = 1.4
    hp_ratio = 0.65              # per-note high-pass at this x f0 (nothing of a reed's tone lies below f0)
    # attack
    pitch_keep = 0.1             # share of a take's recorded attack scoop and drift left in
    ATT_HOLD, ATT_FADE = 0.15, 0.25      # s: a take's measured attack gain (Take.att) holds, then fades out
    scoop_cal = False                    # the attack's pitch contour measured on the prepared take and taken out
                                         # (Take.pfix): a soft baritone attack rises from up to three semitones
                                         # below within 50 ms, more than the 10 ms curve of calibration.json holds
    steady_cal = False                   # level table measured on the HELD level, attack bump on its own (the
                                         # instruments added after the tenor; saxophones_levelcal.py)
    TUNE_HOLD, TUNE_FADE = 0.06, 0.1     # s: a tongued note's measured attack-pitch residual is taken out in full
                                         # for 60 ms, then less and less until 160 ms
    accent_db, accent_s, accent_tau = 4.0, 0.5, 0.10     # marcato: level, colour (units of s), decay (s)
    # staccato
    stac_max = 0.6               # s: a one-shot never lasts longer
    stac_body = 0.14             # s: the tone of a staccato lasts this long at most (every take has that much)
    stac_tail = 0.03             # s: decay constant after the body
    rr_reach = 2                 # semitones: how far away a recording may be to serve as another take
    flat_keep = 0.0              # share of a sustain's slow level drift left in
    bright_cal = False           # staccato brightness measured on renders (level_calibration.json `bright`)
    bright_held = False          # and the sustains' too (an instrument whose second takes are its neighbours' and
                                 # must land on the key's colour by measurement)
    disperse = 0.0               # periods of the note by which a take's partials are spread in time (_disperse);
                                 # 0 = as recorded (every instrument but the close-miked baritone)

    def __init__(self, **options):
        super().__init__(**options)
        self._audio: dict = {}
        self._loop: dict = {}
        self._tracks: dict = {}
        self._curves: dict = {}

    # ---- takes -------------------------------------------------------------------------------------
    def audio(self, t: Take) -> np.ndarray:
        """The take as played: one channel, the attack's pitch scoop reduced, a sustain's level drift removed."""
        hit = self._audio.get(t.rel)
        if hit is not None:
            return hit
        x = load_sample(t.path)[:, t.ch].astype(np.float64)
        if self.disperse > 0:
            x = self._disperse(x, t)
        x = self._depitch(x, t)
        if t.style in HELD:
            x = self._flatten(x, t)
        self._audio[t.rel] = x
        return x

    def _disperse(self, x: np.ndarray, t: Take) -> np.ndarray:
        """An all-pass over the whole take: the higher a partial, the later it arrives, by up to `disperse` periods
        of the note at its 30th harmonic (or 5 kHz) and above. A saxophone recorded from a hand's breadth is a
        train of pulses, every harmonic in phase: the baritone's loud takes peak 12.7 dB over their RMS in the
        median and 17 dB at worst, which at fortissimo is over full scale. A room does this to every instrument
        recorded from a distance (the VCSL tenor: 6 dB); here it is done to the take. The level of every harmonic
        is unchanged (the filter has no magnitude response), so nothing in calibration.json moves."""
        f0 = hz(t.root)
        nfft = 1 << int(np.ceil(np.log2(len(x) + 4096)))
        f = np.fft.rfftfreq(nfft, 1.0 / SR)
        tau = self.disperse / f0 * np.minimum(f / min(30.0 * f0, 5000.0), 1.0)          # group delay, s
        phase = -2.0 * np.pi * np.cumsum(tau) * f[1]
        return np.fft.irfft(np.fft.rfft(x, nfft) * np.exp(1j * phase), nfft)[: len(x)]

    def _depitch(self, x: np.ndarray, t: Take) -> np.ndarray:
        """Read along the inverse of the take's measured pitch curve (variable-rate resampling only): the tongue's
        scoop of the first 0.4 s (10-40 cents on some takes) and a sustain's slow drift after it settle to within
        pitch_keep of what was recorded."""
        pc, ps = np.asarray(t.pcurve, dtype=float), np.asarray(t.pslow, dtype=float)
        if len(t.pfix) and len(pc) >= 3:     # what the attack was still off by once prepared (scoop_cal): all of it
            pc = pc.copy()
            n = min(len(pc), len(t.pfix))
            pc[:n] += t.pfix[:n] / (1.0 - self.pitch_keep)
        if len(pc) < 3 or max(float(np.abs(pc).max()), float(np.abs(ps).max()) if len(ps) else 0.0) < 1.0:
            return x
        tt = t.t20 + np.arange(len(pc)) * 0.01
        dev = pc
        if len(ps):
            tt = np.concatenate([tt[tt < t.t20 + 0.4], t.t20 + 0.4 + np.arange(len(ps)) * 0.05])
            dev = np.concatenate([pc[: len(tt) - len(ps)], ps])
        tt = np.concatenate([[min(0.0, tt[0] - 0.01)], tt, [tt[-1] + 0.05]])
        dev = np.concatenate([[dev[0]], dev, [0.0]])         # back to the take's own pitch 50 ms after the curve
        blk = 48
        nb = min(len(x), int((tt[-1] + 0.1) * SR)) // blk + 2
        pos_b = np.arange(nb, dtype=np.float64) * blk
        for _ in range(4):                                   # the deviation belongs to the file position
            rate = 2.0 ** (-(1.0 - self.pitch_keep) * np.interp(pos_b / SR, tt, dev) / 1200.0)
            pos_b = np.concatenate([[0.0], np.cumsum(rate[:-1] * blk)])
        n_head = (nb - 1) * blk
        pos = np.interp(np.arange(n_head, dtype=np.float64), np.arange(nb, dtype=np.float64) * blk, pos_b)
        pos = pos[pos <= len(x) - 1]
        head = vresample(x, pos)
        cut = int(round(pos[-1])) + 1                        # the rest of the file follows unchanged
        k = min(256, len(x) - cut, len(head))
        if k <= 8:
            return head
        w = np.linspace(0.0, 1.0, k)
        rest = x[cut - k:]
        rest = np.concatenate([head[-k:] * (1 - w) + rest[:k] * w, rest[k:]])
        return np.concatenate([head[:-k], rest])

    def _flatten(self, x: np.ndarray, t: Take) -> np.ndarray:
        """Remove the swell or sag of a held recording once the tongue has spoken (200 ms K-weighted envelope
        against its median over 1.5 s of steady tone, at most +-6 dB, from 50 ms after the tone is up): dynamics
        belong to velocity and expr, and a take that swells after its attack would read louder than it holds."""
        if self.flat_keep >= 1.0:
            return x
        m = _kweight(x)
        hop, win = int(0.025 * SR), int(0.2 * SR)
        c = np.concatenate([[0.0], np.cumsum(m ** 2)])
        idx = np.arange(0, len(m) - win, hop)
        if len(idx) < 16:
            return x
        env = np.sqrt((c[idx + win] - c[idx]) / win + 1e-20)
        tc = (idx + win / 2) / SR
        a, b = t.t3 + 0.05, t.sus_end - 0.2
        sel = (tc >= t.entry + 0.05) & (tc <= t.entry + 1.55)
        if sel.sum() < 3:
            return x
        ref = float(np.median(env[sel]))
        gdb = np.clip(-20 * np.log10(env / ref) * (1.0 - self.flat_keep), -6.0, 6.0)
        gdb = np.where(tc < a, 0.0, gdb) * smoothstep((tc - a) / 0.1)
        last = gdb[tc <= b][-1] if (tc <= b).any() else 0.0
        gdb = np.where(tc > b, last, gdb)
        return x * 10 ** (np.interp(np.arange(len(x)) / SR, tc, gdb) / 20)

    def extended(self, t: Take, need: int) -> np.ndarray:
        """The take usable up to `need` samples: as recorded to the end of its steady tone, then a phase-aligned
        crossfade loop of the steady part (never the recorded end of the breath)."""
        x = self.audio(t)
        b_lim = int((t.sus_end - 0.35) * SR)
        if need <= b_lim or t.style not in HELD:
            return x
        nl = int(np.ceil((need - b_lim) / SR / 2.0)) + 1          # cached in 2 s buckets
        key = (t.rel, nl)
        hit = self._audio.get(key)
        if hit is not None:
            return hit
        a = int(max(t.entry + 0.4, 1.0) * SR)
        b = b_lim
        if b - a < SR:
            a = max(int(t.entry * SR), b - SR)
        xf = int(0.25 * SR)
        L = int(0.05 * SR)
        ref = x[a:a + L]
        best, bi = -2.0, b
        for off in range(-int(0.02 * SR), int(0.02 * SR), 2):       # the loop end in phase with the loop start
            s = b - xf + off
            seg = x[s:s + L]
            if len(seg) < L or s <= a + xf:
                continue
            c = float(np.dot(ref, seg) / (np.linalg.norm(ref) * np.linalg.norm(seg) + 1e-12))
            if c > best:
                best, bi = c, b + off
        b = bi
        self._loop[t.rel] = (b, a + xf, b - a - xf)       # from b on: position i plays a + xf + (i - b) % period
        seg = x[a:b]
        r = np.linspace(0, 1, xf)
        fin, fout = (r, 1 - r) if best > 0.7 else (np.sqrt(r), np.sqrt(1 - r))
        out = x[:b].copy()
        target = need + 2 * xf + int(2.0 * SR)
        while len(out) < target:
            out = np.concatenate([out[:-xf], out[-xf:] * fout + seg[:xf] * fin, seg[xf:]])
        if len(self._audio) > 400:
            for k in [k for k in self._audio if isinstance(k, tuple)]:
                del self._audio[k]
        self._audio[key] = out
        return out

    def tracks(self, t: Take):
        """(times s, power of every harmonic over time) of a sustain take as played: 100 ms windows every 25 ms,
        the power within +-0.3 f0 of each harmonic. What a filtered version of the take will measure, before it is
        filtered. Cached per take."""
        hit = self._tracks.get(t.rel)
        if hit is not None:
            return hit
        x = self.audio(t)
        N, hop, nfft = 4800, 1200, 8192
        w = np.hanning(N)
        idx = np.arange(0, len(x) - N, hop)
        fr = np.lib.stride_tricks.sliding_window_view(x, N)[idx] * w
        sp = np.abs(np.fft.rfft(fr, nfft, axis=1)) ** 2 / (w ** 2).sum() / nfft * 2
        cs = np.concatenate([np.zeros((len(idx), 1)), np.cumsum(sp, axis=1)], axis=1)
        f0, df = hz(t.root), SR / nfft
        k = np.arange(1, len(t.harm) + 1)
        i0 = np.clip(((k - 0.3) * f0 / df).astype(int), 0, sp.shape[1])
        i1 = np.clip(((k + 0.3) * f0 / df).astype(int) + 1, 0, sp.shape[1])
        out = ((idx + N / 2) / SR, cs[:, i1] - cs[:, i0])
        self._tracks[t.rel] = out
        return out

    def level_curve(self, col: Colour, t: Take, pitch: float, j: int):
        """(times, gain dB, level dB) for a sustain take filtered to grid point j at `pitch`: the K-weighted level
        its harmonics will have over time, the gain that holds it at its level of the first 1.5 s of steady tone
        (from 30 ms after the tone is up, at most +-8 dB), and that level. The colour filter weighs the harmonics
        anew and they wander by 2-8 dB inside a take: one gain curve for the whole take would let a brightened or
        darkened note pump (measured up to 6.8 dB). Cached."""
        p = round(pitch * 2.0) / 2.0
        key = (t.rel, p, j)
        hit = self._curves.get(key)
        if hit is not None:
            return hit
        tc, P = self.tracks(t)
        g, _ = col.gains(t, p, j * GRID)
        n = len(g)
        wk = kw_gain_at(p, n) * 10 ** (g / 10)
        lv = 10 * np.log10(P[:, :n] @ wk + 1e-30)
        sel = (tc >= t.entry + 0.05) & (tc <= t.entry + 1.55)
        ref = float(np.median(lv[sel])) if sel.sum() >= 3 else float(np.median(lv))
        a, b = t.t3 + 0.03, t.sus_end - 0.25
        gdb = np.clip(ref - lv, -8.0, 8.0) * smoothstep((tc - a) / 0.1)
        if (tc <= b).any():
            gdb = np.where(tc > b, gdb[tc <= b][-1], gdb)
        if len(self._curves) > 6000:
            self._curves.clear()
        out = (tc, gdb, ref)
        self._curves[key] = out
        return out

    # ---- helpers -----------------------------------------------------------------------------------
    @staticmethod
    def is_legato(e: NoteEvent) -> bool:
        return e.articulation == "legato" or bool(e.params.get("legato"))

    def level_db(self, d):
        """Loudness (dB relative to the reference at velocity 96) of dynamic d."""
        d = np.asarray(d, dtype=float)
        r = self.dyn_range_db
        return r * (np.minimum(d, self.dyn_ref) - self.dyn_ref) + r * self.dyn_top * np.maximum(d - self.dyn_ref, 0.0)

    def s_of(self, d):
        """Colour coordinate of dynamic d (saxophones_timbre.s_of_d with this instrument's layer positions)."""
        return s_of_d(d, self.d_soft, self.d_loud)

    def set_of(self, art: str) -> tuple:
        """(takes, colour model, round-robin tag) of a held articulation."""
        if art in self.sets:
            return (*self.sets[art], art)
        return self.takes_sus, self.colour_sus, "sus"

    def note_gain_db(self, pitch: float) -> float:
        pts = np.asarray(self.register_db, dtype=float)
        return float(np.interp(pitch, pts[:, 0], pts[:, 1]))

    def vib_depth(self, pitch: float) -> float:
        pts = np.asarray(self.vibrato.depth, dtype=float)
        return float(np.interp(pitch, pts[:, 0], pts[:, 1]))

    def _dyn(self, e: NoteEvent, t_rel: np.ndarray) -> np.ndarray:
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            ex = np.interp(np.clip(t_rel, 0.0, e.duration), pts[:, 0], pts[:, 1])
        else:
            ex = np.ones_like(t_rel)
        return np.clip(float(e.velocity) / 127.0 * ex, 0.0, 1.0)

    def fits(self, takes: list[Take], t: Take, pitch: float) -> bool:
        """Whether take t may serve a note at `pitch` as one of its takes (an instrument may refuse a neighbour)."""
        return True

    def reach_of(self, takes: list[Take]) -> float:
        """How far away (semitones) a recording of this set may be to serve as another take."""
        return self.rr_reach

    def pool(self, takes: list[Take], pitch: float, loud: bool) -> list[Take]:
        """The takes a note at `pitch` may use: of the wanted layer where the nearest key has it, the key's own
        (or the nearest) first, then the neighbours within rr_reach semitones, nearest first."""
        dmin = min(abs(t.key - pitch) for t in takes)
        near = [t for t in takes if abs(t.key - pitch) <= dmin + self.borrow_layer + 1e-6]
        want = max(t.s for t in near) if loud else min(t.s for t in near)
        reach = max(self.reach_of(takes), dmin) + 1e-6
        cand = [t for t in takes if t.s == want and abs(t.key - pitch) <= reach and self.fits(takes, t, pitch)]
        if not cand:             # the nearest key has lost this dynamic: the neighbour's
            cand = [t for t in takes if t.s == want and abs(t.key - pitch) <= dmin + self.borrow_layer + 1e-6]
        cand.sort(key=lambda t: (abs(t.key - pitch), t.key, t.rr))
        if len(cand) < 2:        # an end of the range with one recording in reach: its other dynamic is the second
            other = [t for t in takes if t.s != want and abs(t.key - pitch) <= reach]       # take (same colour axis)
            cand += sorted(other, key=lambda t: (abs(t.key - pitch), t.key))[:1]
        return cand

    def is_loud(self, col: Colour, takes: list[Take], pitch: float, s_max: float) -> bool:
        """Whether a note at `pitch` whose colour reaches s_max plays the loud layer."""
        soft = self.pool(takes, pitch, False)[0]
        return soft.s > 0.5 or s_max >= col.switch(soft, pitch)

    def _pick(self, takes, pitch, loud, rr_state: dict, draw: float, tag: str) -> Take:
        """A tongued note's take: repeated notes cycle through pool() and never replay one recording."""
        vs = self.pool(takes, pitch, loud)
        key = (tag, round(pitch, 2), loud)
        idx = rr_state.get(key, int(draw * 1000))
        rr_state[key] = idx + 1
        if len(vs) >= 3 and abs(vs[0].key - pitch) < 0.5 < abs(vs[1].key - pitch):
            return vs[[0, 1, 0, 2][idx % 4]]         # own, lower, own, upper: the key's own take every other time
        return vs[idx % len(vs)]

    def _pick_nearest(self, takes, col: Colour, pitch, s: float, rr_state: dict, draw: float, tag: str) -> Take:
        """Takes in several recorded dynamics: the layer of the nearest key that colour s falls to (layer_takes);
        its takes cycle."""
        vs = self.layer_takes(takes, col, pitch, s)
        key = (tag, round(pitch, 2), vs[0].layer)
        idx = rr_state.get(key, int(draw * 1000))
        rr_state[key] = idx + 1
        return vs[idx % len(vs)]

    @staticmethod
    def layer_takes(takes, col: Colour, pitch, s: float) -> list[Take]:
        dmin = min(abs(t.key - pitch) for t in takes)
        near = [t for t in takes if abs(t.key - pitch) <= dmin + 1e-6]

        layers = sorted({t.layer for t in near})
        pl = [float(np.median([col.place(t, pitch) for t in near if t.layer == lay])) for lay in layers]
        k, bound = 0, -np.inf
        for i in range(len(layers) - 1):
            # a layer hands over to the next half way between where the two stand (earlier if it would have to
            # be brightened beyond BOOST_MAX), and never before the layer under it has: the recorded dynamics
            # follow one another in their order however a key's takes happen to stand
            bound = max(bound, min(0.5 * (pl[i] + pl[i + 1]), pl[i] + BOOST_MAX))
            if s >= bound:
                k = i + 1
        return sorted([t for t in near if t.layer == layers[k]], key=lambda t: (t.key, t.rr))

    def served(self, art: str) -> dict:
        """take.rel -> the pitches at which this articulation can choose it (any dynamic, any round robin):
        what the level calibration has to measure."""
        if art == "staccato":
            takes = self.takes_stac
        else:
            takes = self.set_of(art)[0]
        out: dict = {}
        lo, hi = self.ranges[art]
        for p in range(int(lo), int(hi) + 1):
            if art in self.nearest:
                dmin = min(abs(t.key - p) for t in takes)
                pool = [t for t in takes if abs(t.key - p) <= dmin + 1e-6]
            else:
                pool = self.pool(takes, p, False) + self.pool(takes, p, True)
            for t in pool:
                out.setdefault(t.rel, set()).add(p)
        return out

    def _forced(self, e: NoteEvent, takes: list[Take]) -> Take | None:
        """params._take: play this recording whatever the rules say (level calibration and tests)."""
        name = e.params.get("_take")
        if not name:
            return None
        return next(t for t in takes if t.rel == name)

    def _versions(self, col: Colour, take: Take, pitch: float, seg: np.ndarray, a: int, s_lo: float, s_hi: float):
        """The stretch `seg` of a take (starting at sample `a` of its extended audio) filtered for every grid point
        that the colours s_lo..s_hi need: [(j, audio, gain)], gain = the factor that brings it to a K-weighted level
        of 0 dB (the measured residual included)."""
        j0 = int(np.clip(np.floor(s_lo / GRID + 1e-9), J_LO, J_HI))
        j1 = int(np.clip(np.ceil(s_hi / GRID - 1e-9), J_LO, J_HI))
        res = take.resid.get(int(round(pitch)))
        tf = None
        if take.style in HELD:           # the file time of every sample of the stretch (the loop traced back)
            i = np.arange(a, a + len(seg), dtype=np.float64)
            lp = self._loop.get(take.rel)
            if lp is not None and a + len(seg) > lp[0]:
                i = np.where(i >= lp[0], lp[1] + (i - lp[0]) % lp[2], i)
            tf = i / SR
        out = []
        for j in range(j0, j1 + 1):
            h, kout = col.kernel(take, pitch, j)
            y = seg if h is None else signal.fftconvolve(seg, h, mode="same")
            r = float(res[j - J_LO]) if res is not None else 0.0
            if tf is None:
                out.append((j, y, 10.0 ** ((-take.k_ch - kout + r) / 20.0)))
            else:
                tc, gdb, ref = self.level_curve(col, take, pitch, j)
                out.append((j, y * 10.0 ** (np.interp(tf, tc, gdb) / 20.0), 10.0 ** ((-ref + r) / 20.0)))
        return out

    @staticmethod
    def _blend(vers, s: np.ndarray) -> np.ndarray:
        """Mix the filtered versions (already resampled, gains applied) for the colour curve s (per sample)."""
        if len(vers) == 1:
            return vers[0][1]
        u = np.clip(s / GRID, vers[0][0], vers[-1][0])
        out = np.zeros(len(s))
        for j, y in vers:
            w = np.clip(1.0 - np.abs(u - j), 0.0, 1.0)
            if w.max() > 0:
                out += w * y
        return out

    def _hp(self, buf: np.ndarray, pitch: float) -> np.ndarray:
        if self.hp_ratio <= 0 or len(buf) < 64:
            return buf
        sos = signal.butter(3, self.hp_ratio * hz(pitch), "high", fs=SR, output="sos")
        return signal.sosfiltfilt(sos, buf, padtype="constant")      # zero-phase: timing and slur phases untouched

    # ---- planning ----------------------------------------------------------------------------------
    def plan(self, notes: list[NoteEvent]):
        """One line: the note after each note, and which notes are slurred to their predecessor."""
        N = len(notes)
        nxt = [q + 1 if q + 1 < N else -1 for q in range(N)]
        lprev = [-1] * N
        for q in range(1, N):
            a, b = notes[q - 1], notes[q]
            if self.is_legato(b) and abs(a.end - b.start) < self.LEGATO_GAP \
                    and a.articulation in self.SUSTAINED and b.articulation in self.SUSTAINED:
                lprev[q] = q - 1
        lnext = [-1] * N
        for q in range(N):
            if lprev[q] >= 0:
                lnext[lprev[q]] = q
        return nxt, lprev, lnext

    # ---- rendering ---------------------------------------------------------------------------------
    def render_notes(self, notes, n, rng):
        out = np.zeros(n, dtype=np.float64)
        if notes:
            nxt, lprev, lnext = self.plan(notes)
            draws = rng.random((len(notes), 10))          # every random choice, drawn in note order
            rr_state: dict = {}
            for q, e in enumerate(notes):
                if e.articulation == "staccato":
                    self._render_stac(out, notes, q, draws[q], nxt, rr_state)
                elif lprev[q] < 0:                        # head of a (possibly one-note) slurred chain
                    chain = [q]
                    while lnext[chain[-1]] >= 0:
                        chain.append(lnext[chain[-1]])
                    self._render_chain(out, notes, chain, draws, nxt, rr_state)
        return np.stack([out, out], axis=1)

    @staticmethod
    def _mix(out: np.ndarray, buf: np.ndarray, start: int) -> None:
        a, b = max(0, start), min(len(out), start + len(buf))
        if b > a:
            out[a:b] += buf[a - start:b - start]

    def _release_for(self, notes, q, nxt) -> float:
        k = nxt[q]
        if k >= 0:
            gap = notes[k].start - notes[q].end
            if gap < self.release:
                return float(np.clip(gap + 0.03, 0.03, self.release))
        return self.release

    def _vibrato_curves(self, notes, chain, t0: float, t1: float, draws_head):
        """Vibrato of a slurred chain at control rate: (times, cents, depth-normalised sine, the same in quadrature).
        Each note has its own bloom (a player's vibrato settles at a change of note and grows again)."""
        vb = self.vibrato
        fs = SR / CTRL
        nb = int(np.ceil((t1 - t0) * fs)) + 2
        tb = t0 + np.arange(nb) / fs
        target = np.zeros(nb)
        dref = np.ones(nb)
        rate = np.full(nb, vb.rate)
        for k, q in enumerate(chain):
            e = notes[q]
            a = e.start if k > 0 else t0
            sel = (tb >= a) & (tb < notes[chain[k + 1]].start) if k + 1 < len(chain) else (tb >= a)
            if not sel.any():
                continue
            amt = float(np.clip(float(e.params.get("vib", vb.amount)), 0.0, 1.5))
            d = self._dyn(e, tb[sel] - e.start)
            dyn_f = vb.soft + (1.0 - vb.soft) * smoothstep((d - 0.2) / 0.4)
            dur_f = float(smoothstep((e.duration - vb.short) / (vb.long - vb.short)))
            delay = float(e.params.get("vib_delay", vb.delay))
            bloom = smoothstep((tb[sel] - e.start - delay) / vb.ramp)
            depth = self.vib_depth(e.pitch)
            target[sel] = amt * dyn_f * dur_f * depth * bloom
            dref[sel] = depth
            rate[sel] = float(e.params.get("vib_rate", vb.rate))
        a = np.exp(-1.0 / (0.05 * fs))                    # no step in depth where one note hands over to the next
        target = signal.lfilter([1 - a], [1, -a], target, zi=[target[0] * a])[0]
        rng = np.random.default_rng(int(draws_head[0] * 2 ** 31))
        D = target * (1.0 + 0.12 * _smooth_noise(nb, 0.7, fs, rng))
        phase = 2 * np.pi * (draws_head[1] + np.cumsum(rate * (1.0 + 0.05 * _smooth_noise(nb, 0.5, fs, rng))) / fs)
        dn = D / dref
        return tb, D * np.sin(phase), dn * np.sin(phase), dn * np.cos(phase)

    def _xfade_len(self, a: NoteEvent, b: NoteEvent) -> float:
        """Slur crossfade: about one beat period of the two fundamentals, 20..60 ms."""
        df = abs(hz(b.pitch) - hz(a.pitch))
        return float(np.clip(1.0 / max(df, 1.0), 0.02, 0.06))

    @staticmethod
    def _align_halfwidth(p_old: float, p_new: float) -> int:
        df = abs(hz(p_new) - hz(p_old))
        return int(np.clip(0.25 / max(df, 1.0), 0.0015, 0.006) * SR)

    def _align(self, y, pos, ic, ref, take: Take, p_old: float, p_new: float) -> float:
        """Shift (input samples, within one period of the recording) that puts the new note in phase with the old
        one at the middle of the slur crossfade: no beating notch where both are equally loud."""
        W = self._align_halfwidth(p_old, p_new)
        if ref is None or len(ref) != 2 * W or ic - W < 0 or ic + W > len(pos):
            return 0.0
        period = SR / hz(take.root)
        win = pos[ic - W: ic + W]
        best, bs = -2.0, 0.0
        rn = np.linalg.norm(ref) + 1e-12
        for s in np.arange(-0.5, 0.5, 1 / 24) * period:
            yw = vresample(y, win + s)
            c = float(np.dot(yw, ref) / (np.linalg.norm(yw) * rn + 1e-12))
            if c > best:
                best, bs = c, s
        return float(bs)

    def _render_chain(self, out, notes, chain, draws, nxt, rr_state: dict):
        head, last = notes[chain[0]], notes[chain[-1]]
        t0, t1 = head.start, last.end + self._release_for(notes, chain[-1], nxt)
        vt, vcents, vsin, vcos = self._vibrato_curves(notes, chain, t0 - 0.1, t1 + 0.1, draws[chain[0]])
        vb = self.vibrato
        ref = None                      # the previous note's waveform around the coming junction
        for k, q in enumerate(chain):
            e = notes[q]
            dr = draws[q]
            takes, col, tag = self.set_of(e.articulation)
            conn_in, conn_out = k > 0, k + 1 < len(chain)
            prev = notes[chain[k - 1]] if conn_in else None
            nx = notes[chain[k + 1]] if conn_out else None
            xf_in = self._xfade_len(prev, e) if conn_in else 0.0
            xf_out = self._xfade_len(e, nx) if conn_out else 0.0
            soft = float(e.params.get("attack", 0.0))
            seg_t0 = e.start - xf_in / 2 if conn_in else e.start
            seg_t1 = nx.start + xf_out / 2 if conn_out else e.end + self._release_for(notes, q, nxt)
            n_seg = int(np.ceil((seg_t1 - seg_t0) * SR))
            if n_seg <= 0:
                ref = None
                continue
            nb = n_seg // CTRL + 2
            tb = seg_t0 + np.arange(nb) * CTRL / SR
            ta = np.arange(nb) * float(CTRL)
            ax = np.arange(n_seg, dtype=np.float64)
            d = self._dyn(e, tb - e.start)
            # level and colour
            cal = "_take" in e.params            # level calibration: no chance in the level
            lev = self.level_db(d) + self.sus_gain_db + (0.0 if cal else self.note_gain_db(e.pitch)) \
                + (0.0 if cal else (dr[3] - 0.5) * 0.5) + vb.am_db * np.interp(tb, vt, vcos)
            s_note = self.s_of(d)
            if e.articulation == "marcato" and not conn_in:
                acc = np.exp(-np.maximum(tb - e.start, 0.0) / self.accent_tau)
                adb = float(e.params.get("accent", self.accent_db))
                lev = lev + adb * acc
                s_note = s_note + self.accent_s * (adb / max(self.accent_db, 1e-9)) * acc
            s = np.clip(s_note - vb.bright * np.interp(tb, vt, vsin), J_LO * GRID, J_HI * GRID)
            if "_s" in e.params:                 # level calibration: this colour whatever the dynamic
                s = s_note = np.full(nb, float(e.params["_s"]))
            # pitch
            cents = np.interp(tb, vt, vcents) + float(e.params.get("detune", 0.0)) + (dr[2] - 0.5) * 1.6
            if conn_in:
                iv = e.pitch - prev.pitch
                sc = -np.sign(iv) * min(abs(iv) * 100 * self.scoop_frac, self.scoop_max)
                cents = cents + sc * np.exp(-np.maximum(tb - seg_t0, 0) / self.scoop_tau)
            # the take: by the loudest the note gets (so no note changes its recording under way)
            loud = self.is_loud(col, takes, e.pitch, float(s_note.max()))
            take = self._forced(e, takes)
            if take is None:
                if conn_in or soft > 0:          # no tongue to vary: the nearest take
                    take = self.pool(takes, e.pitch, loud)[0]
                else:
                    take = self._pick(takes, e.pitch, loud, rr_state, dr[5], tag)
            tongued = not conn_in and soft <= 0
            rd = take.start if tongued else take.entry + dr[4] * 0.25
            at = take.att.get(int(round(e.pitch))) if tongued else None
            if at is not None:      # the attack's bump over the held tone, brought to the size all takes share
                lev = lev + float(np.interp(float(s[0]) / GRID, np.arange(J_LO, J_HI + 1), at)) \
                    * (1.0 - smoothstep((tb - e.start - self.ATT_HOLD) / self.ATT_FADE))
            tn = take.tune.get(int(round(e.pitch))) if tongued else None
            if tn is not None:      # what the first tenth of a second of this take, so coloured, was measured to
                off = float(np.interp(float(s[0]) / GRID, np.arange(J_LO, J_HI + 1), tn))      # be off by: taken out
                cents = cents - off * (1.0 - smoothstep((tb - e.start - self.TUNE_HOLD) / self.TUNE_FADE))
            steps = 2.0 ** ((e.pitch - take.root) / 12.0 + np.interp(ax, ta, cents) / 1200.0)
            pos = rd * SR + np.concatenate([[0.0], np.cumsum(steps[:-1])])
            period = SR / hz(take.root)
            x = self.extended(take, int(pos[-1] + period) + NTAP)
            a = max(0, int(pos[0] - period) - NTAP // 2 - 8)
            b = min(len(x), int(pos[-1] + period) + NTAP // 2 + 8)
            vers = self._versions(col, take, e.pitch, x[a:b], a, float(s.min()), float(s.max()))
            pos = pos - a
            ic = int(round(xf_in / 2 * SR))
            if conn_in and ref is not None:
                jn = min(vers, key=lambda v: abs(v[0] * GRID - float(s[0])))
                pos = pos + self._align(jn[1], pos, ic, ref, take, prev.pitch, e.pitch)
            raw = self._blend([(j, vresample(y, pos) * g) for j, y, g in vers], np.interp(ax, ta, s))
            raw *= 10.0 ** ((np.interp(ax, ta, lev) + self.ref_lufs - LUFS_MONO) / 20.0)
            env = np.ones(n_seg)
            pw = self.xfade_power
            if conn_in:
                m = min(n_seg, int(xf_in * SR))
                env[:m] *= np.sin((np.arange(m) + 0.5) / m * np.pi / 2) ** pw
            else:
                fa = soft if soft > 0 else (0.012 if take.slow else 0.004)
                m = min(n_seg, max(1, int(fa * SR)))
                env[:m] *= raised_cosine(m, True)
            if conn_out:
                m = min(n_seg, int(xf_out * SR))
                env[n_seg - m:] *= np.cos((np.arange(m) + 0.5) / m * np.pi / 2) ** pw
                c = int(round((nx.start - seg_t0) * SR))
                W = self._align_halfwidth(e.pitch, nx.pitch)
                ref = raw[max(0, c - W):c + W].copy() if c + W <= n_seg else None
            else:
                g_off = int(round((e.end - seg_t0) * SR))
                if g_off < n_seg:
                    env[g_off:] *= release_curve(n_seg - g_off, self.release_shape)
            self._mix(out, self._hp(raw * env, e.pitch), int(round(seg_t0 * SR)))

    def _render_stac(self, out, notes, q, dr, nxt, rr_state: dict):
        e = notes[q]
        d0 = float(self._dyn(e, np.zeros(1))[0])
        s0 = float(e.params.get("_s", self.s_of(d0)))
        cal = "_take" in e.params
        take = self._forced(e, self.takes_stac)
        if take is None and "staccato" in self.nearest:
            take = self._pick_nearest(self.takes_stac, self.colour_stac, e.pitch, s0, rr_state, dr[5], "stac")
        elif take is None:
            loud = self.is_loud(self.colour_stac, self.takes_stac, e.pitch, s0)
            take = self._pick(self.takes_stac, e.pitch, loud, rr_state, dr[5], "stac")
        cents = float(e.params.get("detune", 0.0)) + (0.0 if cal else (dr[6] - 0.5) * 2.0)
        tn = take.tune.get(int(round(e.pitch)))        # what this take, so coloured, was measured to be off by
        if tn is not None:
            cents -= float(np.interp(s0 / GRID, np.arange(J_LO, J_HI + 1), tn))
        step = 2.0 ** ((e.pitch - take.root) / 12.0 + cents / 1200.0)
        x = self.audio(take)
        n_play = int(min(self.stac_max * SR, (len(x) - take.start * SR) / step - 2))
        k = nxt[q]
        if k >= 0 and notes[k].start < e.start + n_play / SR:          # the next note of the line stops it
            n_play = max(int(0.05 * SR), int((notes[k].start - e.start + 0.02) * SR))
        if n_play <= 64:
            return
        pos = take.start * SR + np.arange(n_play) * step
        a = max(0, int(pos[0]) - NTAP // 2 - 8)
        b = min(len(x), int(pos[-1]) + NTAP // 2 + 8)
        vers = self._versions(self.colour_stac, take, e.pitch, x[a:b], a, s0, s0)
        y = self._blend([(j, vresample(v, pos - a) * g) for j, v, g in vers], np.full(n_play, s0))
        lev = float(self.level_db(d0)) + self.stac_gain_db + (0.0 if cal else self.note_gain_db(e.pitch)) \
            + (0.0 if cal else (dr[7] - 0.5) * 0.6)
        y *= 10.0 ** ((lev + self.ref_lufs - LUFS_MONO) / 20.0)
        # the body: as long as written, at most as recorded; then the tone is stopped (the hall is the mixer's)
        body = min((take.body_end - take.start) / step, max(e.duration, 0.04), self.stac_body)
        env = np.exp(-np.maximum(np.arange(n_play) - body * SR, 0.0) / (self.stac_tail * SR))
        m = max(1, int((0.012 if take.slow else 0.004) * SR))
        env[:m] *= raised_cosine(m, True)
        f = min(n_play // 2, int(0.03 * SR))
        env[n_play - f:] *= raised_cosine(f, False)
        self._mix(out, self._hp(y * env, e.pitch), int(round(e.start * SR)))
