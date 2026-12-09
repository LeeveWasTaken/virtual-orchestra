"""The drowned cathedral's pipe organ for the GRAVELUCK orchestra: manuals (`organ`) and pedal (`organ_pedal`).

Samples: VSCO 2 CE Keys/Organ (CC0; sampled by Simon Dalzell / Ivy Audio): the quiet manual registration (a stopped
flute 8'), the open manual registration (principal chorus with mixture) and the loud pedal (16' + 8' + 4' plenum).
Everything else is our own code (organ_prep.py, organ_dsp.py, organ_calib.py, organ_sub32.py):
  * per-file tuning to the mean period of all sounding ranks (YIN), loudness calibrated in closed loop
  * the quiet set denoised (static harmonic comb + sub-fundamental high-pass)
  * long phase-matched loops; slow level swells of beating ranks steadied toward the calibrated held level
  * at note-off a phase-matched crossfade into the pipe's own recorded key release and church decay, level-matched
    per band to the held sound at that moment, with beats in the decay limited to +2 dB
  * a swell box: velocity x expr -> level and a low-pass opening together (a pipe organ has no velocity)
  * registrations soft / full / blends; an optional procedural 32' on the pedal; a look-ahead output leveller
See README.md.

Articulations: sustain, legato (both ids).
params (per note):
  registration  "soft" (default) | "full" | float 0..1 (0 = soft, 1 = full; in between = both registrations drawn)
  legato        bool, same as articulation "legato"
  detune        cents (static)
  sub32         organ_pedal only: float 0..1 (or true = 1) - level of a 32' sub-octave (procedural stopped-pipe
                tone an octave under the 16'); default 0 (off)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(HERE.parents[1]))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
from core.dsp import mix_into, raised_cosine  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.instrument import Instrument  # noqa: E402
from core.resample import resample  # noqa: E402
from core.theory import midi_to_hz  # noqa: E402

import organ_dsp as D  # noqa: E402
import organ_prep as P  # noqa: E402

CAL_PATH = HERE / "calibration.json"
CTRL = 64                     # control-rate block for the swell (samples)

# ---- swell box: d = velocity/127 * expr(t) ---------------------------------------------------------------
SWELL_DB = 18.0               # level from d = 0 (box closed) to d = 1 (open), linear in dB
FC_LO, FC_HI = 220.0, 20000.0  # low-pass cutoff of the closed / open box; fc(d) = FC_LO * (FC_HI/FC_LO) ** d
NIENTE_D = 0.06               # below this the level also fades to silence (a convenience for written fades)
FULL_OFFSET_DB = 3.0          # manuals: the full registration sits this much above the soft one at the same velocity
PEDAL_FULL_OFFSET_DB = 1.5    # pedal: the same (smaller: a 16' plenum's peaks are ~10 dB over its loudness)
BLEND_SPLIT_CENTS = 2.0       # soft and full drawn together (a blend) are this far apart (-1 / +1 cent)
# steadying depth per path (organ_dsp.steadying_gain_db): slow (< 1 Hz) level swells of beating ranks are pulled
# toward the zone's calibrated held level by this fraction (0 = untouched)
STEADY = {"soft": 0.7, "full": 0.6, "pedal_soft": 0.8, "pedal_full": 0.6}
# RMS window of that level (s): a single stopped flute pipe has no natural fast tremolo, so the soft manual path is
# steadied faster (its high pipes carry 5-9 dB dips of 0.1-0.3 s from air movement in the church); a plenum's fast
# beating is its chorus and stays
STEADY_WIN = {"soft": 0.12, "full": 0.4, "pedal_soft": 0.4, "pedal_full": 0.4}
# ---- note assembly -------------------------------------------------------------------------------------
PRE_ROLL = 0.003              # s before the energy start of the pipe's speech
ATTACK_FADE = 0.0015          # s raised cosine on the first samples (removes pre-speech noise steps only)
LEGATO_ATTACK_FADE = 0.006
LEGATO_OVERLAP = 0.035        # s the previous key is held under a slurred note (organ legato: overlap, no gap)
REL_WIN = 0.020               # s template for the phase match at note-off
REL_XFADE = 0.030             # s crossfade from the held sound into the recorded release
REL_SEARCH = (0.10, 0.015)    # search the release source in [rel - 0.10, rel - 0.015] s of the file (just before the key-up)
MIN_GATE = 0.03               # s
TAIL_FADE = 0.15              # s fade before the calibrated end of each recorded release
REL_LEVEL_WIN = 0.15          # s analysis window for the release level match (per band)


def _blend(e: NoteEvent) -> float:
    r = e.params.get("registration", "soft")
    if isinstance(r, str):
        r = r.strip().lower()
        if r in ("soft", "quiet", "flute", "flues"):
            return 0.0
        if r in ("full", "loud", "plenum", "tutti"):
            return 1.0
        try:
            return float(np.clip(float(r), 0.0, 1.0))
        except ValueError:
            return 0.0
    return float(np.clip(float(r), 0.0, 1.0))


def load_calibration() -> dict:
    return json.loads(CAL_PATH.read_text(encoding="utf-8"))


class _OrganBase(Instrument):
    family = "keys"
    tail = 3.0
    sets: tuple = ()

    def __init__(self, **options):
        super().__init__(**options)
        cal = options.get("calibration") or load_calibration()
        self.cal = cal
        self.zones = {s: [z for z in cal["zones"] if z["set"] == s and z.get("use", True)] for s in self.sets}
        self._mono: dict = {}
        self.last_gain_reduction_db = 0.0

    # ---- zones -------------------------------------------------------------------------------------
    def zone_for(self, s: str, pitch: float, e: NoteEvent | None = None, path: str = "") -> dict:
        """Nearest calibrated zone (nominal key); ties go to the zone below (shift up). `path` "soft" on the pedal
        skips zones not usable for the foundation-only registration. params._zone (calibration/test hook) forces a
        file."""
        if e is not None and e.params.get("_zone"):
            return next(z for z in self.cal["zones"] if z["file"] == e.params["_zone"])
        zs = [z for z in self.zones[s] if z.get("use_soft", True)] if path == "soft" else self.zones[s]
        return min(zs, key=lambda z: (abs(z["key"] - pitch), z["key"] > pitch))

    def _x(self, z: dict) -> np.ndarray:
        return P.prepared(z, z["prep"])

    def _xm(self, z: dict) -> np.ndarray:
        k = z["file"]
        if k not in self._mono:
            self._mono[k] = self._x(z).mean(axis=1).astype(np.float32)
        return self._mono[k]

    def _extended(self, z: dict, need: int) -> np.ndarray:
        """The file's held sound, made at least `need` samples long by repeating the calibrated loop
        [ls, le) with a correlation-aware crossfade at the seam. Never contains the key release. Built per call
        (cheap) rather than cached: a 30 s stereo extension is 12 MB per zone."""
        X = self._x(z)
        lp = z["loop"]
        ls, le = int(lp["ls"] * SR), int(lp["le"] * SR)
        lx = int(lp["xfade"] * SR)
        if need <= le - lx:
            return X
        a, b = D.xfade_gains(lx, lp["rho"])
        seam = (X[le - lx: le].astype(np.float64) * a[:, None] + X[ls - lx: ls].astype(np.float64) * b[:, None])
        seam = seam.astype(np.float32)
        body = X[ls: le - lx]
        parts = [X[: le - lx]]
        total = le - lx
        while total < need:
            parts += [seam, body]
            total += len(seam) + len(body)
        return np.concatenate(parts)

    def zone_source(self, z: dict, pitch: float, gate: float, legato_in: bool = False,
                    root: float | None = None) -> np.ndarray:
        """One pipe (zone) played at `pitch` with the key held `gate` s (output time): speech, held sound (looped
        if needed), then at note-off a phase-matched 30 ms crossfade into the file's own key release and room
        decay, faded out over the 0.15 s before the calibrated tail end. Unit gain (calibration and swell come
        later). (n, 2) float64."""
        X = self._x(z)
        step = 2.0 ** ((pitch - (z["root"] if root is None else root)) / 12.0)
        s0 = int(max(0.0, z["onset"] - PRE_ROLL) * SR)
        g_in = max(int(round(max(gate, MIN_GATE) * step * SR)), int(MIN_GATE * SR))
        g = s0 + g_in
        wn, lr = int(REL_WIN * SR), int(REL_XFADE * SR)
        ext = self._extended(z, g + lr + 8)
        tmpl = ext[g - wn: g].mean(axis=1)
        rel = z["rel"]
        r, rho = P.best_match(tmpl, self._xm(z), int((rel - REL_SEARCH[0]) * SR), int((rel - REL_SEARCH[1]) * SR))
        te = min(len(X), int(z["tail_end"] * SR))
        # level match per band: the recorded release starts from the level and balance the pipe has at THIS
        # note-off (a held low note beats by a few dB; a short note may not have reached the level the file has
        # just before its key-up; the soft pedal hears only the low band)
        wl = min(int(REL_LEVEL_WIN * SR), g - s0)
        pad = int(0.2 * SR)
        part2, _ = D.release_band_match(ext[g - wl: g], X[r - wl: r], X[r - pad: te].astype(np.float64),
                                        midi_to_hz(z["root"]), pad)
        tf = min(int(TAIL_FADE * SR), len(part2) - lr - 1)
        part2[-tf:] *= raised_cosine(tf, False)[:, None]
        n_buf = g_in + len(part2)
        buf = np.zeros((n_buf, 2), dtype=np.float64)
        buf[:g_in] = ext[s0:g]
        a, b = D.xfade_gains(lr, rho)
        buf[g_in: g_in + lr] = ext[g: g + lr] * a[:, None] + part2[:lr] * b[:, None]
        buf[g_in + lr:] = part2[lr:]
        n_out = int(np.ceil((n_buf - 1) / step))
        y = resample(buf.astype(np.float32), step, out_len=n_out).astype(np.float64)
        fa = int((LEGATO_ATTACK_FADE if legato_in else ATTACK_FADE) * SR)
        y[:fa] *= raised_cosine(fa, True)[:, None]
        return y

    # ---- dynamics ------------------------------------------------------------------------------------
    @staticmethod
    def dynamic(e: NoteEvent, n: int) -> np.ndarray:
        """d(t) per sample: velocity/127 * expr(t) (expr held at its value at note-off through the release)."""
        nb = n // CTRL + 2
        tb = np.arange(nb) * CTRL / SR
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            ex = np.interp(np.minimum(tb, e.duration), pts[:, 0], pts[:, 1])
        else:
            ex = np.ones(nb)
        d = np.clip(float(e.velocity) / 127.0 * ex, 0.0, 1.0)
        return np.interp(np.arange(n), tb * SR, d)

    @staticmethod
    def swell_gain_db(d: np.ndarray) -> np.ndarray:
        return SWELL_DB * (np.clip(d, 0.0, 1.0) - 1.0)

    @staticmethod
    def swell_cutoff(d: np.ndarray) -> np.ndarray:
        return FC_LO * (FC_HI / FC_LO) ** np.clip(d, 0.0, 1.0)

    def apply_swell(self, y: np.ndarray, e: NoteEvent) -> np.ndarray:
        d = self.dynamic(e, len(y))
        y = D.lowpass_tv(y, self.swell_cutoff(d))
        g = 10.0 ** (self.swell_gain_db(d) / 20.0) * np.clip(d / NIENTE_D, 0.0, 1.0) ** 2
        return y * g[:, None]

    # ---- rendering -----------------------------------------------------------------------------------
    def note_audio(self, e: NoteEvent, gate: float, legato_in: bool) -> np.ndarray:
        raise NotImplementedError

    @staticmethod
    def is_legato(e: NoteEvent) -> bool:
        return e.articulation == "legato" or bool(e.params.get("legato"))

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        ends = np.array([e.end for e in notes]) if notes else np.zeros(0)
        connected = np.zeros(len(notes), dtype=bool)
        extend_prev = np.zeros(len(notes), dtype=bool)
        for i, e in enumerate(notes):
            if self.is_legato(e):
                near = np.nonzero((np.abs(ends - e.start) < 0.04) & (np.arange(len(notes)) != i))[0]
                if len(near):
                    connected[i] = True
                    extend_prev[near] = True
        for i, e in enumerate(notes):
            gate = e.duration + (LEGATO_OVERLAP if extend_prev[i] else 0.0)
            y = self.note_audio(e, gate, bool(connected[i]))
            y = self.apply_swell(y, e)
            y, _ = D.monotone_release(y, int((gate + REL_XFADE) * SR))
            mix_into(out, y, int(round(e.start * SR)))
        out, gr = D.safety_leveller(out)
        self.last_gain_reduction_db = gr
        return out


class Organ(_OrganBase):
    """Manuals: soft (stopped flute 8', the default) and full (principal chorus + mixture) registrations."""
    id = "organ"
    full_offset_db = FULL_OFFSET_DB
    name = "Pipe organ (manuals)"
    ranges = {"sustain": (36, 96), "legato": (36, 96)}
    max_polyphony = 10
    sets = ("soft", "full")

    def note_audio(self, e, gate, legato_in):
        b = _blend(e)
        p = e.pitch + float(e.params.get("detune", 0.0)) / 100.0
        both = 1e-3 < b < 0.999
        y = None
        for s, w in (("soft", np.cos(b * np.pi / 2)), ("full", np.sin(b * np.pi / 2))):
            if w < 1e-3:
                continue
            # two drawn 8' stops are never in exact unison: split them by BLEND_SPLIT_CENTS so their fundamentals
            # beat slowly instead of sitting in one fixed (possibly cancelling) phase relation for seconds
            ps = p + (BLEND_SPLIT_CENTS / 200.0 if s == "full" else -BLEND_SPLIT_CENTS / 200.0) if both else p
            z = self.zone_for(s, e.pitch, e)
            if z["set"] != s:
                continue
            g = w * 10 ** ((z["gain_db"]["main"] + (FULL_OFFSET_DB if s == "full" else 0.0)) / 20)
            a = self.zone_source(z, ps, gate, legato_in)
            if STEADY[s] > 0:
                a *= 10 ** (D.steadying_gain_db(a, z["held_db"], int(gate * SR), depth=STEADY[s], win=STEADY_WIN[s],
                                                smooth=min(0.3, STEADY_WIN[s])) / 20)[:, None]
            a *= g
            if y is None:
                y = a
            else:
                if len(a) > len(y):
                    a, y = y, a
                y[: len(a)] += a
        return y


class OrganPedal(_OrganBase):
    """Pedal: 16' (pitch = the 16' rank's sounding pitch, low C = C1 = 24). Registration soft = the foundation
    (the same pipes with the upper work filtered away: 16' + 8' flue weight), full = the whole pedal plenum."""
    id = "organ_pedal"
    full_offset_db = PEDAL_FULL_OFFSET_DB
    name = "Pipe organ (pedal, 16')"
    ranges = {"sustain": (24, 55), "legato": (24, 55)}
    max_polyphony = 2
    sets = ("pedal",)

    @staticmethod
    def soft_cutoff(pitch: float) -> float:
        return max(120.0, 3.2 * midi_to_hz(pitch))

    def note_audio(self, e, gate, legato_in):
        b = _blend(e)
        p = e.pitch + float(e.params.get("detune", 0.0)) / 100.0
        zs = self.zone_for("pedal", e.pitch, e, "soft")
        zf = self.zone_for("pedal", e.pitch, e)
        fc = self.soft_cutoff(e.pitch)
        if zs is zf:
            # the foundation (soft) and the plenum (full) agree on slightly different pitches (the ranks beat):
            # each registration is tuned to its own measured mean period; a blend interpolates the two
            src = self.zone_source(zf, p, gate, legato_in, root=(1 - b) * zf["root_soft"] + b * zf["root"])
            srcs = {"soft": src, "full": src}
        else:
            srcs = {}
            if b < 0.999:
                srcs["soft"] = self.zone_source(zs, p, gate, legato_in, root=zs["root_soft"])
            if b > 0.001:
                srcs["full"] = self.zone_source(zf, p, gate, legato_in, root=zf["root"])
        n = max(len(v) for v in srcs.values())
        y = np.zeros((n, 2))
        if b < 0.999:
            s = srcs["soft"]
            soft = D.lowpass_static(D.lowpass_static(s, fc, 0.707), fc, 0.707)
            # the foundation alone exposes the slow beating of the two 16' ranks (6-10 dB swells, periods of
            # 1-7 s in these recordings): steady it toward the zone's calibrated held level
            g_db = D.steadying_gain_db(soft, zs["soft_held_db"], int(gate * SR), depth=STEADY["pedal_soft"])
            y[: len(s)] += (1 - b) * 10 ** (zs["gain_db"]["soft"] / 20) * soft * 10 ** (g_db / 20)[:, None]
        if b > 0.001:
            s = srcs["full"]
            g_db = D.steadying_gain_db(s, zf["held_db"], int(gate * SR), depth=STEADY["pedal_full"])
            y[: len(s)] += b * 10 ** ((zf["gain_db"]["full"] + PEDAL_FULL_OFFSET_DB) / 20) * s * 10 ** (g_db / 20)[:, None]
        s32 = e.params.get("sub32", 0.0)
        s32 = 1.0 if s32 is True else float(s32 or 0.0)
        if s32 > 0:
            y = y + self.sub32(e, gate, len(y), zf, s32)
        return y

    def sub32(self, e: NoteEvent, gate: float, n: int, z: dict, level: float) -> np.ndarray:
        """The optional 32' (organ_sub32.py): procedural stopped pipe an octave under the 16', mono."""
        import organ_sub32
        return organ_sub32.sub32(self, e, gate, n, z, level)


INSTRUMENTS = {
    "organ": lambda **kw: Organ(**kw),
    "organ_pedal": lambda **kw: OrganPedal(**kw),
}
