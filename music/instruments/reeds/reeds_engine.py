"""The playing engine of the reeds folder: held notes on reeds that sound as long as the air moves.

One note is one prepared recording ("source") read at the speed that gives the note's pitch:

  source      a take from the libraries (reeds_takes), prepared once per process: its slow pitch drift removed
              where calibration measured one (bagpipe, low harmonica notes), slow level drift flattened
              (the expression curve is then the only thing that shapes a held note), an optional per-partial EQ
              (accordion: the reeds of the TinySOL dataset are put on one smooth envelope along the keyboard),
              rumble under the fundamental removed, level normalised. The recording's own ending is cut away.
  hold        a note longer than the take repeats a long phase-matched loop of the steady part (reeds_dsp).
  tuning      every take is read at its MEASURED pitch (calibration.json), so every note is at A4 = 440.
  air         d(t) = velocity / 127 x expr(t) is the bellows or breath pressure. Level follows a power law
              (LEVEL_EXP: 20 * LEVEL_EXP * log10(d / d96) dB, silent at d = 0), and the partials above
              TILT_FC x f0 move TILT_K dB further per dB of level (pressure changes the colour, measured).
  speaking    a note starts with the take's own first milliseconds; a soft note speaks later (SPEAK_SOFT).
  release     the air stops: an exponential decay with the reed's measured ring-down (calibration), the high
              partials going first.
  lines       a single-line instrument (harmonica, chanter) joins notes that follow each other: the old note
              fades while the new one enters from inside its steady part (no second attack).

Subclasses: reeds_accordion.Accordion, reeds_harmonica.Harmonica, reeds_bagpipe.Bagpipe.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy import signal

from core import SR
from core.events import NoteEvent
from core.instrument import Instrument
from core.paths import library
from core.resample import resample
from core.samples import load_sample
from core.theory import midi_to_hz

import reeds_dsp as D

HERE = Path(__file__).resolve().parent
CAL_PATH = HERE / "calibration.json"
CTRL = 64                       # control-rate block (samples) for pressure, colour and vibrato curves
D_REF = 96.0 / 127.0            # the dynamic of velocity 96: the contract's reference level
REF_RMS_DB = -26.0              # prepared sources are normalised to this RMS; the per-key trim does the rest
PRE_ROLL = 0.003                # s read before the measured onset
LINK_GAP = 0.040                # s: a note this close to the previous note's end belongs to the same line
PREP_VERSION = 4                # bump when prepare() changes (in-process cache key only: nothing is on disk)


@lru_cache(maxsize=4)
def _calibration(mtime: float) -> dict:
    return json.loads(CAL_PATH.read_text(encoding="utf-8"))


def load_calibration() -> dict:
    if not CAL_PATH.exists():
        return {}
    return _calibration(CAL_PATH.stat().st_mtime)


@dataclass
class Source:
    id: str
    key: int                    # nominal key of the recording
    root: float                 # its measured sounding pitch (fractional MIDI)
    x: np.ndarray               # prepared mono audio (float32), cut after the loop end
    start: float                # s: where a newly spoken note starts reading
    full: float                 # s: the tone is fully there (entries inside a line read from after this)
    loop: dict                  # {"ls", "le", "xfade", "rho"} in seconds of x


def flatten(m: np.ndarray, lo: float, hi: float, strength: float, spoken_db: float = -10.0, limit_db: float = 10.0
            ) -> np.ndarray:
    """Divide out the slow level drift of a held recording once it has spoken: the level over [lo, hi] becomes
    the plateau, `strength` of every deviation from it is removed (60 ms RMS, smoothed over ~0.1 s). Up to the
    moment the level first comes within `spoken_db` of the plateau the correction is held constant, so the take's
    own first attack keeps its shape; a slow swell after it is taken out."""
    if strength <= 0:
        return m
    t, e = D.env_db(m, 0.06, 0.005)
    tc = t + 0.03
    if len(e) < 40:
        return m
    e = signal.medfilt(e, 5)
    e = signal.filtfilt(*signal.butter(2, 4.0, fs=200.0), e)
    sel = (tc >= lo) & (tc <= hi)
    if sel.sum() < 4:
        return m
    plateau = float(np.median(e[sel]))
    c = np.clip(strength * (plateau - e), -limit_db, limit_db)
    spoken = np.nonzero(e >= plateau + spoken_db)[0]
    i_sp = int(spoken[0]) if len(spoken) else 0
    c[:i_sp] = c[i_sp]
    c[tc > hi] = c[max(0, int(np.searchsorted(tc, hi)) - 1)]
    g = 10 ** (np.interp(np.arange(len(m)) / SR, tc, c) / 20.0)
    return m * g


@lru_cache(maxsize=256)
def _prepare(lib: str, rel: str, key: int, cents: float, onset: float, full: float, ls: float, le: float,
             xfade: float, rho: float, flat: float, spoken_db: float, eq: tuple, pcurve: tuple, notch: tuple,
             hp: float, version: int) -> Source:
    x = load_sample(library(lib) / rel)
    m = x.mean(axis=1).astype(np.float64)
    for f_n, q_n in notch:     # a whistle that is not part of the tone (found in calibration), taken out
        if 0 < f_n < 0.49 * SR:
            m = signal.filtfilt(*signal.iirnotch(f_n, q_n, fs=SR), m)
    if pcurve:                 # the take's slow pitch drift, measured in calibration: every time below is after it
        m = D.depitch(m, pcurve).astype(np.float64)
    m = flatten(m, ls - xfade, le, flat, spoken_db)
    if eq:
        pts = np.asarray(eq, dtype=float)
        m = D.apply_fir(m, D.eq_kernel(pts[:, 0], pts[:, 1]))
    f0 = midi_to_hz(key + cents / 100.0)
    if hp > 0:
        sos = signal.butter(2, max(20.0, hp * f0), "high", fs=SR, output="sos")
        m = signal.sosfiltfilt(sos, m)
    end = min(len(m), int((le + 0.02) * SR))
    seg = m[int((ls - xfade) * SR): int(le * SR)]
    g = 10 ** (REF_RMS_DB / 20.0) / (np.sqrt(np.mean(seg ** 2)) + 1e-12)
    arr = np.ascontiguousarray((m[:end] * g).astype(np.float32))
    arr.flags.writeable = False
    return Source(id=rel, key=key, root=key + cents / 100.0, x=arr, start=max(0.0, onset - PRE_ROLL), full=full,
                  loop={"ls": ls, "le": le, "xfade": xfade, "rho": rho})


class ReedInstrument(Instrument):
    family = "woodwinds"
    section = ""                 # this instrument's part of calibration.json
    tail = 0.6
    LEVEL_EXP = 1.3              # level = 20 * LEVEL_EXP * log10(d / D_REF) dB
    TILT_K = 0.0                 # extra dB of the high band per dB of level
    TILT_FC = 3.0                # the high band starts here (multiple of f0)
    TILT_LIMIT = (-24.0, 6.0)    # dB limits of that extra gain
    SPEAK_SOFT = 0.0             # s added to the attack fade per 20 dB under the reference level
    ATTACK_FADE = 0.004          # s raised cosine on a spoken note's first samples
    REL_HI = 0.55                # the high band's ring-down time as a share of the low band's
    REL_ONSET = 0.010            # s the release takes to reach its full rate (the valve closing)
    FLATTEN = 1.0                # how much of a take's slow level drift is removed ...
    SPOKEN_DB = -10.0            # ... from the moment the take is this close to its held level
    HP = 0.6                     # high-pass at this multiple of f0 (0 = none)
    JOIN = 0.030                 # s crossfade between two notes of one line
    line = False                 # True: notes following each other are joined (single-line instruments)
    limiter_db = -1.5

    def __init__(self, calibration: dict | None = None, limiter: bool = True, **options):
        super().__init__(**options)
        self.cal = (calibration if calibration is not None else load_calibration()).get(self.section, {})
        self.limiter = limiter
        self.last_gr_db = 0.0

    # ---- sources ----------------------------------------------------------------------------------
    def source(self, take_id: str) -> Source:
        t = self.cal["takes"][take_id]
        lp = t["loop"]
        eq = tuple(tuple(p) for p in t.get("eq", ())) if self.options.get("eq", True) else ()
        return _prepare(t["lib"], t["rel"], int(t["key"]), float(t["cents"]), float(t["onset"]), float(t["full"]),
                        float(lp["ls"]), float(lp["le"]), float(lp["xfade"]), float(lp["rho"]),
                        float(self.options.get("flatten", self.FLATTEN)), float(self.SPOKEN_DB), eq,
                        tuple(tuple(p) for p in t.get("pcurve", ())), tuple(tuple(p) for p in t.get("notch", ())),
                        float(self.HP), PREP_VERSION)

    def trim_db(self, take_id: str) -> float:
        """Closed-loop loudness trim of a take (calibration: its own key at velocity 96 reads -20 LUFS)."""
        if not self.options.get("trims", True):
            return 0.0
        return float(self.cal.get("take_trim_db", {}).get(take_id, 0.0))

    def release_t60(self, pitch: float) -> float:
        tab = self.cal.get("release_t60", {})
        if not tab:
            return 0.25
        ks = sorted(tab, key=float)
        return float(np.interp(pitch, [float(k) for k in ks], [float(tab[k]) for k in ks]))

    # ---- air: level and colour --------------------------------------------------------------------
    @classmethod
    def level_db(cls, d):
        return 20.0 * cls.LEVEL_EXP * np.log10(np.maximum(d, 1e-5) / D_REF)

    def air(self, d: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Pressure curve -> (low-band gain, high-band gain), linear."""
        lv = self.level_db(d)
        hi = np.clip(self.TILT_K * lv, *self.TILT_LIMIT)
        return 10 ** (lv / 20.0), 10 ** ((lv + hi) / 20.0)

    ACCENT_DB = 4.0              # marcato: a pressure accent of this size at the start ...
    ACCENT_TAU = 0.12            # ... dying away with this time constant (s)

    def dyn_curve(self, e: NoteEvent, t_rel: np.ndarray) -> np.ndarray:
        """Pressure d(t) = velocity / 127 x expr(t); marcato adds a short accent on top."""
        d = np.maximum(np.asarray(e.dynamic_at(t_rel), dtype=np.float64), 0.0)
        if e.articulation == "marcato":
            a_db = self.ACCENT_DB * np.exp(-np.maximum(np.asarray(t_rel, dtype=np.float64), 0.0) / self.ACCENT_TAU)
            d = d * 10 ** (a_db / (20.0 * self.LEVEL_EXP))
        return d

    # ---- one note ---------------------------------------------------------------------------------
    def voice(self, src: Source, pitch: float, n_out: int, read_from: float, cents_curve: np.ndarray | None = None
              ) -> np.ndarray:
        """`n_out` samples of the held sound of `src` at `pitch`, read from `read_from` s of the take.
        cents_curve (control rate, optional) bends the pitch in time."""
        base = 2.0 ** ((pitch - src.root) / 12.0)
        if cents_curve is None:
            need = int(read_from * SR + n_out * base) + 64
            held = D.extend(src.x, src.loop, need)
            return resample(held, base, n_out, start=read_from * SR).astype(np.float64)
        ratio = base * 2.0 ** (D.upsample_ctrl(cents_curve, n_out, CTRL) / 1200.0)
        pos = read_from * SR + np.concatenate([[0.0], np.cumsum(ratio[:-1])])
        held = D.extend(src.x, src.loop, int(pos[-1]) + 64)
        return D.vresample(held, pos)

    def shape(self, y: np.ndarray, e: NoteEvent, pitch: float, lead: int, gate: int, t60: float,
              fade_in: float, fade_shape: str = "cos", out_fade: tuple[int, int] | None = None,
              gain_db: float = 0.0, am_db: np.ndarray | None = None, hi_db: float = 0.0) -> np.ndarray:
        """Pressure, colour, attack and release of one note. y starts `lead` samples before the note's start
        (a joined entry); `gate` = samples from the note's start to its end. out_fade = (from, length) replaces
        the release by an equal-power fade (the next note of the line takes over)."""
        n = len(y)
        nc = n // CTRL + 2
        t_rel = (np.arange(nc) * CTRL - lead) / SR
        d = self.dyn_curve(e, np.clip(t_rel, 0.0, e.duration))
        d = D.smooth_ctrl(d, 0.006, SR / CTRL)
        g_lo, g_hi = self.air(d)
        if am_db is not None:
            a = 10 ** (am_db[:nc] / 20.0)
            g_lo, g_hi = g_lo * a, g_hi * a ** 1.5
        g_lo = D.upsample_ctrl(g_lo, n, CTRL)
        g_hi = D.upsample_ctrl(g_hi, n, CTRL)
        k = 10 ** (gain_db / 20.0)
        # the end of the note
        if out_fade is not None:
            a0, ln = out_fade
            u = np.clip((np.arange(n) - a0) / max(ln, 1), 0.0, 1.0)
            w = np.cos(0.5 * np.pi * u)
            g_lo, g_hi = g_lo * w, g_hi * w
        else:
            g0 = lead + gate
            g_lo = g_lo * D.release_gain(n, g0, t60, self.REL_ONSET)
            g_hi = g_hi * D.release_gain(n, g0, max(0.02, t60 * self.REL_HI), self.REL_ONSET)
        # the start of the note
        nf = int(min(max(fade_in, 0.0005) * SR, n))
        if nf > 0:
            u = (np.arange(nf) + 0.5) / nf
            w = np.sin(0.5 * np.pi * u) if fade_shape == "sin" else 0.5 - 0.5 * np.cos(np.pi * u)
            g_lo[:nf] *= w
            g_hi[:nf] *= w
        return D.tilt(y, self.tilt_fc(pitch), g_lo * k, g_hi * (k * 10 ** (hi_db / 20.0)))

    def tilt_fc(self, pitch: float) -> float:
        """Where the high band of the colour shelf starts for a note (Hz)."""
        return float(np.clip(self.TILT_FC * midi_to_hz(pitch), 250.0, 9000.0))

    def spoken_fade(self, e: NoteEvent) -> float:
        d0 = float(self.dyn_curve(e, np.array([0.0]))[0])
        soft = float(np.clip(-self.level_db(d0) / 20.0, 0.0, 1.5))
        return self.ATTACK_FADE + self.SPEAK_SOFT * soft

    # ---- lines ------------------------------------------------------------------------------------
    @staticmethod
    def chains(notes: list[NoteEvent], idx: list[int], always: bool) -> list[list[int]]:
        """Group the notes `idx` (sorted by start) into lines: a note joins the previous one when it starts within
        LINK_GAP of its end and (always, or it is marked legato)."""
        out: list[list[int]] = []
        for i in idx:
            e = notes[i]
            if out:
                p = notes[out[-1][-1]]
                leg = always or e.articulation == "legato" or bool(e.params.get("legato"))
                if leg and abs(e.start - p.end) <= LINK_GAP and e.start > p.start:
                    out[-1].append(i)
                    continue
            out.append([i])
        return out

    def finish(self, out: np.ndarray) -> np.ndarray:
        """Mono mix -> stereo, with the safety limiter (idle unless a chord gets close to full scale)."""
        self.last_gr_db = 0.0
        if self.limiter:
            out, self.last_gr_db = D.safety_limiter(out, self.limiter_db)
        return np.stack([out, out], axis=1)

    def end_fade(self, y: np.ndarray, n_keep: int) -> np.ndarray:
        """Cut a note's buffer at n_keep samples with a last fade to exact zero (the tail always fits)."""
        y = y[:n_keep]
        return D.fade_to_zero(y, len(y), 0.02)
