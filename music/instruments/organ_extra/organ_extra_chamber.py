"""organ_chamber: a small pipe organ for chamber and early music, from the VCSL "Renaissance Organ" recordings
(CC0): a stopped 8' flute, a 4' flute and the full organ (8' + 4' + 2'), 27 notes each, one take per note.

What our code adds (organ_extra_prep.py, organ_extra_calibrate.py, this file):
  * every recording tuned to equal temperament at A4 = 440 (measured per file; the Full's ranks are not always
    in tune with each other: the worst recordings are left out, the others tuned to a weighted mean)
  * loudness calibrated in closed loop; the two microphones brought into phase; rumble removed
  * a held note lasts as long as the key: a loop inside the recording, found by correlation
  * the three weakest 8' recordings (the top keys) are replaced by the 4' rank an octave lower in key
  * at note-off a phase-matched crossfade into the recording's own key release (the pipe emptying and the small
    room), started from the level the pipe has at that moment and kept falling (the key's return thump, 40-60 dB
    under the note in some files, is turned down)
  * velocity x expr = level only (a chamber organ has no swell box and no touch): its dynamics are its stops

Articulations: sustain, legato.
params (per note):
  registration  "8" (default) | "4" | "8+4" | "full"
  legato        bool, same as articulation "legato"
  detune        cents (static)
See README.md.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
for _p in (str(HERE.parents[1]), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import SR  # noqa: E402
from core.dsp import mix_into, raised_cosine  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.instrument import Instrument  # noqa: E402
from core.resample import resample  # noqa: E402

import organ_extra_common as C  # noqa: E402
import organ_extra_prep as P  # noqa: E402

CAL_PATH = HERE / "calibration.json"

# ---- registrations ---------------------------------------------------------------------------------------
STOPS = ("8", "4", "full")
REGISTRATIONS = {"8": ("8",), "4": ("4",), "8+4": ("8", "4"), "full": ("full",)}
ALIASES = {"8'": "8", "flute8": "8", "gedackt": "8", "soft": "8",
           "4'": "4", "flute4": "4",
           "8'+4'": "8+4", "84": "8+4", "8 4": "8+4", "4+8": "8+4",
           "tutti": "full", "plenum": "full", "loud": "full"}
DEFAULT_REGISTRATION = "8"
STOP_OFFSET = {"8": 0, "4": 12, "full": 0}        # sounding pitch of the stop's lowest rank above the key
# level of one note at velocity 96 per stop (momentary max, LUFS): the 8' is the reference of CONTRACT section 5;
# the others keep roughly the distance they have in the recordings (median held level 4': -3 dB, Full: +4 dB)
STOP_LUFS = {"8": -20.0, "4": -23.0, "full": -17.0}
# ---- dynamics --------------------------------------------------------------------------------------------
SWELL_DB = 21.0               # level change from d = 0 to d = 1 (d = velocity/127 * expr), linear in dB
NIENTE_D = 0.06               # below this the level also fades to silence (written fades to nothing)
CTRL = 64                     # control-rate block of the level curve (samples)
# ---- note assembly ---------------------------------------------------------------------------------------
PRE_ROLL = 0.003              # s before the start of the pipe's speech
ATTACK_FADE = 0.0015          # s raised cosine on the very first samples (the chiff itself is never faded)
LEGATO_ATTACK_FADE = 0.006
LEGATO_OVERLAP = 0.035        # s the previous key stays down under a slurred note (organ legato = overlap)
REL_WIN = 0.020               # s template for the phase match at note-off
REL_XFADE = 0.030             # s crossfade from the held sound into the recorded release
REL_SEARCH = (0.10, 0.015)    # the release source is searched in [rel - 0.10, rel - 0.015] s of the file
REL_LEVEL_WIN = 0.05          # s window for the level match of the release
MIN_GATE = 0.03               # s
TAIL_FADE = 0.15              # s fade before the end of each recorded release (several files are cut early)


def load_calibration() -> dict:
    return json.loads(CAL_PATH.read_text(encoding="utf-8"))


def registration_of(e: NoteEvent) -> str:
    r = (e.params or {}).get("registration", DEFAULT_REGISTRATION)
    r = str(r).strip().lower().replace(" ", "")
    r = ALIASES.get(r, r)
    if r not in REGISTRATIONS:
        raise ValueError(f"organ_chamber: unknown registration {r!r} (have {sorted(REGISTRATIONS)})")
    return r


class OrganChamber(Instrument):
    """A positive organ with three stops. `pitch` is the sounding pitch of the lowest rank drawn: the key for
    "8", "8+4" and "full"; for "4" alone the note that sounds (the key an octave lower is pressed for you)."""
    id = "organ_chamber"
    name = "Chamber organ (Renaissance positive)"
    family = "keys"
    ranges = {"sustain": (36, 88), "legato": (36, 88)}
    RANGE_4 = (48, 100)       # registration "4" alone, sounding pitch
    max_polyphony = 10
    tail = 1.0

    def __init__(self, **options):
        super().__init__(**options)
        cal = options.get("calibration") or load_calibration()
        if cal.get("prep_version") != P.PREP_VERSION:
            raise RuntimeError("organ_extra/calibration.json was measured with another organ_extra_prep.py "
                               f"(version {cal.get('prep_version')}, now {P.PREP_VERSION}): run "
                               "python music/instruments/organ_extra/organ_extra_calibrate.py chamber")
        self.cal = cal
        self.zones = {s: sorted([z for z in cal["zones"] if z["stop"] == s and z.get("use", True)],
                                key=lambda z: z["nominal"]) for s in STOPS}
        self._mono: dict = {}
        self.last_gain_reduction_db = 0.0

    # ---- playability ---------------------------------------------------------------------------------
    def range_for(self, e: NoteEvent) -> tuple[float, float]:
        try:
            reg = registration_of(e)
        except ValueError:
            reg = DEFAULT_REGISTRATION
        return self.RANGE_4 if reg == "4" else self.ranges.get(e.articulation, self.ranges["sustain"])

    def problems(self, notes: list[NoteEvent]) -> list[str]:
        """The base check with one difference: the range of a note depends on its registration ("4" alone is
        written at sounding pitch, an octave above its keys). An unknown registration is a problem too."""
        widest = (min(self.ranges["sustain"][0], self.RANGE_4[0]), max(self.ranges["sustain"][1], self.RANGE_4[1]))
        saved = self.ranges
        try:
            self.ranges = {a: widest for a in saved}                  # the base class checks everything else
            out = super().problems(notes)
        finally:
            self.ranges = saved
        out = [p for p in out if " outside " not in p or " range " not in p]   # ranges are judged below
        for e in notes:
            if e.articulation not in self.ranges:
                continue
            try:
                reg = registration_of(e)
            except ValueError as ex:
                out.append(f"{ex} at t={e.start:.2f}")
                continue
            lo, hi = self.range_for(e)
            if not (lo <= e.pitch <= hi):
                out.append(f"{self.id}: pitch {e.pitch} outside the range {lo}..{hi} of registration "
                           f"'{reg}' at t={e.start:.2f}")
        return out

    def describe(self) -> dict:
        d = super().describe()
        d["registrations"] = {r: list(self.RANGE_4 if r == "4" else self.ranges["sustain"]) for r in REGISTRATIONS}
        return d

    # ---- zones ---------------------------------------------------------------------------------------
    def zone_for(self, stop: str, sounding: float, e: NoteEvent | None = None) -> dict:
        """Nearest recording of the stop (by the pitch its rank sounds); ties go to the one below (played up).
        params._zone (calibration and test hook) forces a zone id."""
        if e is not None and (e.params or {}).get("_zone"):
            return next(z for z in self.cal["zones"] if z["id"] == e.params["_zone"])
        return min(self.zones[stop], key=lambda z: (abs(z["nominal"] - sounding), z["nominal"] > sounding))

    def _x(self, z: dict) -> np.ndarray:
        return P.prepared(z)

    def _xm(self, z: dict) -> np.ndarray:
        k = z["file"]
        if k not in self._mono:
            self._mono[k] = self._x(z).mean(axis=1).astype(np.float32)
        return self._mono[k]

    def _extended(self, z: dict, need: int) -> np.ndarray:
        """The held sound, at least `need` samples long: the calibrated loop [ls, le) repeated with a
        correlation-aware crossfade at the seam. Never contains the key release."""
        X = self._x(z)
        lp = z["loop"]
        ls, le = int(lp["ls"] * SR), int(lp["le"] * SR)
        lx = int(lp["xfade"] * SR)
        if need <= le - lx:
            return X
        a, b = C.xfade_gains(lx, lp["rho"])
        seam = (X[le - lx: le].astype(np.float64) * a[:, None] + X[ls - lx: ls].astype(np.float64) * b[:, None])
        seam = seam.astype(np.float32)
        body = X[ls: le - lx]
        parts = [X[: le - lx]]
        total = le - lx
        while total < need:
            parts += [seam, body]
            total += len(seam) + len(body)
        return np.concatenate(parts)

    def zone_source(self, z: dict, sounding: float, gate: float, legato_in: bool = False) -> np.ndarray:
        """One pipe (zone) sounding `sounding` (MIDI) with the key held `gate` s of output time: speech, held
        sound (looped if needed), then a phase-matched 30 ms crossfade into the file's own key release, which
        starts from the level the pipe has at that moment and is faded out before the file ends. Unit gain.
        (n, 2) float64."""
        X = self._x(z)
        step = 2.0 ** ((sounding - z["sound"]) / 12.0)
        s0 = int(max(0.0, z["onset"] - PRE_ROLL) * SR)
        g_in = max(int(round(max(gate, MIN_GATE) * step * SR)), int(MIN_GATE * SR))
        g = s0 + g_in
        wn, lr = int(REL_WIN * SR), int(REL_XFADE * SR)
        ext = self._extended(z, g + lr + 8)
        tmpl = ext[g - wn: g].mean(axis=1)
        rel = z["rel"]
        r, rho = C.best_match(tmpl, self._xm(z), int((rel - REL_SEARCH[0]) * SR), int((rel - REL_SEARCH[1]) * SR))
        te = min(len(X), int(z["end"] * SR))
        wl = max(wn, min(int(REL_LEVEL_WIN * SR), g - s0))
        a = float(np.sqrt(np.mean(ext[g - wl: g].astype(np.float64) ** 2)) + 1e-12)
        b = float(np.sqrt(np.mean(X[r - wl: r].astype(np.float64) ** 2)) + 1e-12)
        part2 = X[r: te].astype(np.float64) * float(np.clip(a / b, 10 ** (-30 / 20), 10 ** (3 / 20)))
        tf = max(1, min(int(TAIL_FADE * SR), len(part2) - lr - 1))
        part2[-tf:] *= raised_cosine(tf, False)[:, None]
        n_buf = g_in + len(part2)
        buf = np.zeros((n_buf, 2), dtype=np.float64)
        buf[:g_in] = ext[s0:g]
        fa, fb = C.xfade_gains(lr, rho)
        buf[g_in: g_in + lr] = ext[g: g + lr] * fa[:, None] + part2[:lr] * fb[:, None]
        buf[g_in + lr:] = part2[lr:]
        n_out = int(np.ceil((n_buf - 1) / step))
        y = resample(buf.astype(np.float32), step, out_len=n_out).astype(np.float64)
        nf = int((LEGATO_ATTACK_FADE if legato_in else ATTACK_FADE) * SR)
        y[:nf] *= raised_cosine(nf, True)[:, None]
        return y

    # ---- dynamics ------------------------------------------------------------------------------------
    @staticmethod
    def dynamic(e: NoteEvent, n: int) -> np.ndarray:
        """d(t) per sample: velocity/127 * expr(t), expr held at its note-off value through the release."""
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
    def level_gain(d: np.ndarray) -> np.ndarray:
        return 10.0 ** (SWELL_DB * (d - C.REF_DYN) / 20.0) * np.clip(d / NIENTE_D, 0.0, 1.0) ** 2

    # ---- rendering -----------------------------------------------------------------------------------
    def note_audio(self, e: NoteEvent, gate: float, legato_in: bool, calibrated: bool = True) -> np.ndarray:
        reg = registration_of(e)
        stops = REGISTRATIONS[reg]
        key = e.pitch - (12 if reg == "4" else 0)
        det = float((e.params or {}).get("detune", 0.0)) / 100.0
        y = None
        for s in stops:
            sounding = key + STOP_OFFSET[s]
            z = self.zone_for(s, sounding, e)
            a = self.zone_source(z, sounding + det, gate, legato_in)
            if calibrated:
                a *= 10 ** (z["gain_db"] / 20)
            if y is None:
                y = a
            else:
                if len(a) > len(y):
                    a, y = y, a
                y[: len(a)] += a
        return y

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        connected, extend = C.legato_links(notes)
        for i, e in enumerate(notes):
            gate = e.duration + (LEGATO_OVERLAP if extend[i] else 0.0)
            y = self.note_audio(e, gate, bool(connected[i]), calibrated=not self.options.get("uncalibrated"))
            y *= self.level_gain(self.dynamic(e, len(y)))[:, None]
            y, _ = C.monotone_release(y, int((gate + REL_XFADE) * SR))
            mix_into(out, y, int(round(e.start * SR)))
        out, gr = C.safety_leveller(out)
        self.last_gain_reduction_db = gr
        return out
