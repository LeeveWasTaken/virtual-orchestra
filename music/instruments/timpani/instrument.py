"""Timpani: a set of pedal timpani, D2..A3, built on the VCSL "Timpani 2" hits (CC0).

Articulations (see README.md for the full story)
  hit     single stroke. The drum rings for the event's duration and is then hand-damped (duration = time
          until damping; params["damp"] = damping time, s, default 0.3, up to 2.3 for "let it ring").
  roll    single-stroke roll lasting the event duration, built stroke by stroke from the same hit samples
          (so a roll crescendo into a hit is the same drum). Dynamics follow velocity * expr(t): the strokes
          get harder and brighter (velocity layers change per stroke). Ends with the drum's own ring, damped
          over params["damp"] (default 0.6 s).
  swell   a roll with a built-in crescendo that peaks at the event end (pp -> velocity), unless expr is given.
  choke   hit, then damped almost at once (secco): rings min(duration, 0.3 s), 60 ms damping.

Per-sample tuning (principal (1,1) mode) and loudness come from calibration.json (timpani_calib.py).
"""
from __future__ import annotations

import json
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numba import njit
from scipy import signal

from core import SR
from core.dsp import biquad, mix_into, raised_cosine, release_curve
from core.events import NoteEvent
from core.instrument import Instrument
from core.paths import library
from core.resample import resample
from core.samples import load_sample
from timpani_dsp import deglide_positions, resample_var

HERE = Path(__file__).resolve().parent
CAL_PATH = HERE / "calibration.json"

LO, HI = 38, 57                       # D2 .. A3
REF_LUFS = -21.0                      # momentary max of a velocity-96 hit (CONTRACT 5 allows -20 +-2; see README)
VEL_SLOPE_DB = 36.0                   # level(v) = REF + VEL_SLOPE_DB * log10(v / 96) up to v = 96 ...
TOP_DB = 2.5                          # ... then only +2.5 dB more from 96 to 127 (fff is timbre, not level)
# gentle output EQ (v3): a little more 50-120 Hz body, a little less 250-500 Hz box ("power without mud")
EQ = (("lowshelf", 120.0, 0.7, 3.0), ("peak", 330.0, 0.9, -3.0))
LIMIT_DB = -3.3                       # safety peak limiter on the instrument output (only ff strokes reach it)
LAYERS = ("v2", "v3", "v5")
LAYER_NATURAL_VEL = (39.0, 70.0, 118.0)  # where each recorded layer sits on our velocity scale
LAYER_SPLITS = (52.0, 91.0)           # velocity boundaries (geometric means of the natural velocities)
SPLIT_DITHER = 8.0                    # +- velocity units around a split where the layer is chosen at random
SHELF_HZ = 300.0                      # brightness shelf: a layer played below its natural dynamic gets darker,
SHELF_PER_DB = 1.8                    # above it brighter: k * 36*log10(v / natural v) dB, so neighbouring
SHELF_RANGE = (-12.0, 8.0)            # layers meet in brightness at their split instead of jumping; the
                                      # shelf's loudness change is compensated per zone (calibration)
MAX_RING = 12.0                       # s of a sample ever used
DAMP_DEFAULT = {"hit": 0.3, "roll": 0.6, "swell": 0.6, "choke": 0.06}
DAMP_MAX = 2.3
CHOKE_RING = 0.3
ROLL_BONUS_DB = 4.0                   # a fff roll is louder than a fff single stroke (sustained energy)
DEGLIDE = True                        # v3: partially undo the flat settling of loud low strokes (README)
ROLL_TAU = 0.30                       # s: while a roll runs, the mallets touching the head damp its ring (amplitude
                                      # time constant); after the last stroke the drum rings on freely


_TOP_K = TOP_DB / np.log10(127.0 / 96.0)


def level_db(v: float) -> float:
    """Target momentary-max loudness (LUFS) of a single stroke at velocity v."""
    v = max(float(v), 1.0)
    if v <= 96.0:
        return REF_LUFS + VEL_SLOPE_DB * np.log10(v / 96.0)
    return REF_LUFS + _TOP_K * np.log10(v / 96.0)


def vel_of_level(L: float) -> float:
    if L <= REF_LUFS:
        return 96.0 * 10 ** ((L - REF_LUFS) / VEL_SLOPE_DB)
    return 96.0 * 10 ** ((L - REF_LUFS) / _TOP_K)


@njit(cache=True)
def _release_hold(g, alpha):
    """y[n] = min(g[n], y[n-1] + (1 - y[n-1]) * alpha): gain may drop at once, recovers smoothly."""
    y = np.empty_like(g)
    prev = 1.0
    for i in range(len(g)):
        r = prev + (1.0 - prev) * alpha
        prev = g[i] if g[i] < r else r
        y[i] = prev
    return y


def peak_limit(x: np.ndarray, ceiling_db: float = LIMIT_DB, look: float = 0.003, release: float = 0.06) -> np.ndarray:
    """Look-ahead peak limiter: never exceeds the ceiling, gain falls over ~3 ms before a peak and recovers
    with a 60 ms time constant. Does nothing (bit-exact) when the signal stays below the ceiling."""
    c = 10.0 ** (ceiling_db / 20.0)
    a = np.abs(x).max(axis=1)
    if a.max() <= c:
        return x
    from scipy.ndimage import minimum_filter1d
    g = np.minimum(1.0, c / np.maximum(a, 1e-12))
    la = max(3, int(look * SR))
    gm = minimum_filter1d(g, size=2 * la + 1, mode="nearest")
    w = la // 2 * 2 + 1
    win = np.hanning(w + 2)[1:-1]
    gs = np.convolve(gm, win / win.sum(), mode="same")
    gs = _release_hold(np.minimum(gs, g), float(1.0 - np.exp(-1.0 / (release * SR))))
    return x * gs[:, None]


@dataclass
class Zone:
    idx: int
    path: Path
    group: str
    layer: int
    rr: int
    root: float
    start: float          # s (onset - pre-roll)
    lufs_m: float
    seconds: float
    crest_trim: float     # dB: zones whose attack sticks out more than their layer's median are turned down by half the excess
    late_ok: bool         # principal stays the dominant line near f1 while ringing (used for rolls)
    notches: tuple        # ((ratio to f1, depth dB), ...): lines near the principal that ring on (see calibration)
    shelf_loss: tuple     # loudness change through the brightness shelf at SHELF_GAINS (calibration)
    bright_db: float      # shelf offset that puts this zone on its layer's brightness curve (calibration)
    name: str             # file name (key of the closed-loop tuning table)
    deglide: float        # cents the ring is raised (smoothstep 0.2 -> 0.8 s) so a loud stroke settles in tune


class Timpani(Instrument):
    id = "timpani"
    name = "Timpani (pedal timpani, D2-A3)"
    family = "percussion"
    ranges = {"hit": (LO, HI), "roll": (LO, HI), "swell": (LO, HI), "choke": (LO, HI)}
    max_polyphony = 2
    tail = 2.5
    unpitched = False

    def __init__(self, **options):
        super().__init__(**options)
        cal = json.loads(CAL_PATH.read_text(encoding="utf-8"))
        root = library("vcsl")
        self.zones: list[Zone] = []
        used = [z for z in cal["zones"] if z["use"]]
        med = {L: float(np.median([z["crest_db"] for z in used if z["layer"] == L])) for L in LAYERS}
        for z in used:
            self.zones.append(Zone(len(self.zones), root.joinpath(*z["file"].split("/")), z["group"],
                                   LAYERS.index(z["layer"]), z["rr"], float(z["root"]), float(z["onset_s"]),
                                   float(z["lufs_m"]), float(z["seconds"]),
                                   -0.5 * max(0.0, float(z["crest_db"]) - med[z["layer"]]), bool(z["late_ok"]),
                                   tuple((float(i["ratio"]), float(np.clip(i["excess_db"] + 12.0, 6.0, 24.0)))
                                         for i in z.get("intruders", [])),
                                   tuple(z.get("shelf_loss_db", [0.0] * len(cal.get("shelf_gains_db", [0.0])))),
                                   float(z.get("bright_db", 0.0)), z["file"].split("/")[-1],
                                   float(z.get("deglide_cents", 0.0)) if DEGLIDE else 0.0))
        self.tune_fix = {kind: {k: {int(p): float(c) for p, c in v.items()} for k, v in tab.items()}
                         for kind, tab in cal.get("tune_fix_cents", {}).items()}
        self.level_fix = {k: {int(p): float(c) for p, c in v.items()} for k, v in cal.get("level_fix_db", {}).items()}
        self.shelf_gains = np.asarray(cal.get("shelf_gains_db", [0.0]), dtype=float)
        self.roll_cents = {int(k): float(v) for k, v in cal.get("roll_cents", {}).items()}
        self.roll_trim = {int(k): float(v) for k, v in cal.get("roll_trim_db", {}).items()}
        self.hit_trim = {int(k): float(v) for k, v in cal.get("hit_trim_db", {}).items()}
        self._cache: OrderedDict = OrderedDict()
        self._last: dict = {}
        self.trace: list = []           # (pitch, layer, zone index, group, rr) of every stroke of the last render

    # ---- playability ------------------------------------------------------------------------------
    def problems(self, notes):
        out = super().problems(notes)
        # a roll needs both mallets: nothing else may sound a stroke while it runs (40 ms tolerance so a
        # humanized roll that ends into a hit still counts as ending into it)
        rolls = [e for e in notes if e.articulation in ("roll", "swell")]
        for r in rolls:
            for e in notes:
                if e is r:
                    continue
                if r.start - 0.04 < e.start < r.end - 0.04:
                    out.append(f"{self.id}: stroke at t={e.start:.2f} during a roll ({r.start:.2f}..{r.end:.2f}) - both mallets are busy")
                    break
        return out

    # ---- samples ----------------------------------------------------------------------------------
    def _shifted(self, z: Zone, pitch: float, cents: float = 0.0, fix: str | None = "hit") -> np.ndarray:
        if fix:     # closed-loop residual of this zone at this pitch (pitch shift scales the glide in time);
            # roll strokes use the 'ring' table (tuned where a roll's ring-out is heard)
            cents += self.tune_fix.get(fix, {}).get(z.name, {}).get(int(round(pitch)), 0.0)
        key = (z.idx, round(pitch + cents / 100.0, 4))
        y = self._cache.get(key)
        if y is not None:
            self._cache.move_to_end(key)
            return y
        x = load_sample(z.path)
        step = 2.0 ** ((pitch + cents / 100.0 - z.root) / 12.0)
        start = z.start * SR
        avail = (len(x) - start) / (step * 2.0 ** (max(z.deglide, 0.0) / 1200.0))
        n_out = max(int(min(avail, MAX_RING * SR)) - 64, 1024)
        if z.deglide > 0:
            # ramp in the zone's own time (0.2 -> 0.8 s), so a shifted stroke keeps it where its glide is
            pos, mx = deglide_positions(n_out, start, step, z.deglide, SR, 0.2 / step, 0.8 / step)
            y = resample_var(x, pos, mx)
        else:
            y = resample(x, step, out_len=n_out, start=start)
        if z.notches:   # remove sympathetic / (0,1) lines that would blur the pitch while the drum rings
            f1 = 440.0 * 2.0 ** ((pitch + cents / 100.0 - 69.0) / 12.0)
            sos = np.concatenate([biquad("peak", r * f1, 24.0, -d) for r, d in z.notches])
            y = signal.sosfilt(sos, y.astype(np.float64), axis=0).astype(np.float32)
        # 0.5 ms fade-in from the pre-roll (no click), 50 ms fade-out at the end of the recording
        k = int(0.0005 * SR)
        y[:k] *= raised_cosine(k, True)[:, None].astype(np.float32)
        k = int(0.05 * SR)
        y[-k:] *= raised_cosine(k, False)[:, None].astype(np.float32)
        y.flags.writeable = False
        self._cache[key] = y
        while len(self._cache) > 64:
            self._cache.popitem(last=False)
        return y

    def _pool(self, pitch: float, layer: int, roll: bool = False) -> list[Zone]:
        zs = [z for z in self.zones if z.layer == layer]
        if roll and any(z.late_ok for z in zs if abs(z.root - pitch) <= 1.6):
            zs = [z for z in zs if z.late_ok]
        best = min(abs(z.root - pitch) for z in zs)
        lim = max(best + 0.75, min(1.6, best + 1.25))
        pool = [z for z in zs if abs(z.root - pitch) <= lim]
        if len(pool) < 4:       # e.g. D2 has one tuning: borrow the next drum, up to ~2 semitones away
            pool = [z for z in zs if abs(z.root - pitch) <= max(lim, 2.05)]
        return sorted(pool, key=lambda z: (abs(z.root - pitch), z.idx))

    def _choose(self, pitch: float, layer: int, rng, roll: bool = False) -> Zone:
        pool = self._pool(pitch, layer, roll)
        key = (round(pitch, 2), layer, roll)
        last = self._last.get(key, [])
        cand = [z for z in pool if z.idx not in last[-1:]] or pool
        w = np.array([1.0 / (0.25 + abs(z.root - pitch)) for z in cand])
        z = cand[int(rng.choice(len(cand), p=w / w.sum()))]
        self._last[key] = (last + [z.idx])[-2:]
        self.trace.append((round(pitch, 2), layer, z.idx, z.group, z.rr))
        return z

    def _layer_for(self, v: float, rng) -> int:
        u = rng.uniform(-SPLIT_DITHER, SPLIT_DITHER)
        if v + u < LAYER_SPLITS[0]:
            return 0
        if v + u < LAYER_SPLITS[1]:
            return 1
        return 2

    def _stroke(self, pitch: float, v: float, rng, n_len: int, roll: bool = False, v_layer: float | None = None,
                cents: float = 0.0) -> np.ndarray:
        """One stroke at (equivalent single-stroke) velocity v: layer, round robin, level, brightness.
        v_layer (default v) picks the layer: rolls pass the smooth dynamic so that stroke-to-stroke level
        spread never flips single strokes into a brighter layer."""
        layer = self._layer_for(v if v_layer is None else v_layer, rng)
        z = self._choose(pitch, layer, rng, roll)
        y = self._shifted(z, pitch, cents, "ring" if roll else "hit")
        n = min(n_len, len(y))
        target = level_db(v) + self.hit_trim.get(int(round(pitch)), 0.0)
        g_db = target - z.lufs_m + z.crest_trim + rng.normal(0.0, 0.25)
        g_db += self.level_fix.get(z.name, {}).get(int(round(pitch)), 0.0)
        shelf = float(np.clip(SHELF_PER_DB * VEL_SLOPE_DB * np.log10(max(v, 1.0) / LAYER_NATURAL_VEL[layer]), *SHELF_RANGE))
        shelf = float(np.clip(shelf + z.bright_db + rng.normal(0.0, 0.4), self.shelf_gains[0], self.shelf_gains[-1]))
        if len(self.shelf_gains) > 1:
            g_db -= float(np.interp(shelf, self.shelf_gains, z.shelf_loss))
        out = np.zeros((n_len, 2), dtype=np.float64)
        seg = np.asarray(y[:n], dtype=np.float64)
        if abs(shelf) > 0.05:
            seg = signal.sosfilt(biquad("highshelf", SHELF_HZ, 0.6, shelf), seg, axis=0)
        out[:n] = seg * 10.0 ** (g_db / 20.0)
        return out

    # ---- rendering --------------------------------------------------------------------------------
    @staticmethod
    def _dyn(e: NoteEvent, t) -> np.ndarray:
        """Dynamic as an equivalent velocity 1..127 at times t (s, relative to the note start)."""
        t = np.atleast_1d(np.asarray(t, dtype=float))
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            ex = np.interp(np.minimum(t, e.duration), pts[:, 0], pts[:, 1])
        elif e.articulation == "swell":
            u = np.clip(t / max(e.duration, 1e-3), 0, 1)
            ex = 0.18 + 0.82 * u ** 1.6
        else:
            ex = np.ones_like(t)
        return np.clip(float(e.velocity) * ex, 1.0, 127.0)

    def _damp(self, e: NoteEvent) -> float:
        d = float(e.params.get("damp", DAMP_DEFAULT[e.articulation]))
        return float(np.clip(d, 0.03, DAMP_MAX))

    def _render_hit(self, e: NoteEvent, rng) -> np.ndarray:
        ring = e.duration if e.articulation == "hit" else min(e.duration, CHOKE_RING)
        damp = self._damp(e)
        n_ring = int(round(ring * SR))
        n_len = n_ring + int(round(damp * SR))
        v = float(self._dyn(e, 0.0)[0])
        buf = self._stroke(e.pitch, v, rng, n_len)
        buf[n_ring:] *= release_curve(n_len - n_ring, 5.0)[:, None]
        return buf

    def roll_rate(self, pitch: float) -> float:
        """Strokes per second (both hands): slower on the big, low drums."""
        return 15.5 + 3.5 * (pitch - LO) / (HI - LO)

    def roll_times(self, e: NoteEvent, rng) -> np.ndarray:
        rate = self.roll_rate(e.pitch)
        ts = [0.0]
        # slow, non-periodic tempo wander (+-3 %): random knots every ~1.3 s, smooth interpolation
        nk = int(e.duration / 1.3) + 3
        knots = rng.uniform(-1.0, 1.0, nk)
        k = 1
        while True:
            u = ts[-1] / 1.3
            i = min(int(u), nk - 2)
            fr = u - i
            wan = knots[i] + (knots[i + 1] - knots[i]) * (3 * fr * fr - 2 * fr ** 3)
            r = rate * (1.0 + 0.03 * wan)
            t_nom = ts[-1] + 1.0 / r
            jit = float(np.clip(rng.normal(0.0, 0.007), -0.014, 0.014)) + (0.003 if k % 2 else 0.0)
            t = t_nom + jit - (0.003 if (k - 1) % 2 else 0.0)
            if t > e.duration - 0.045:
                break
            ts.append(max(t, ts[-1] + 0.03))
            k += 1
        return np.array(ts)

    def _render_roll(self, e: NoteEvent, rng) -> np.ndarray:
        damp = self._damp(e)
        n_gate = int(round(e.duration * SR))
        n_len = n_gate + int(round(damp * SR))
        buf = np.zeros((n_len, 2), dtype=np.float64)
        ts = self.roll_times(e, rng)
        vs = self._dyn(e, ts)
        trim = self.roll_trim.get(int(round(e.pitch)), -9.0)
        rcents = self.roll_cents.get(int(round(e.pitch)), 0.0)
        for k, (t, v) in enumerate(zip(ts, vs)):
            target = level_db(v) + 1.0 + ROLL_BONUS_DB * max(0.0, (v - 96.0) / 31.0) + trim   # +1: rolls sit at -20
            v_layer = float(np.clip(vel_of_level(target), 1.0, 127.0))
            target += (-0.4 if k % 2 else 0.0) + rng.normal(0.0, 0.7)     # weaker hand, stroke-to-stroke spread
            vs_eq = float(np.clip(vel_of_level(target), 1.0, 127.0))
            s0 = int(round(t * SR))
            # mallet damping while the roll runs: exp(-(min(t, end) - t_k) / ROLL_TAU), frozen after the end;
            # a stroke whose ring is damped below -70 dB before the end is cut there (fade) to save work
            n_damp = n_gate - s0
            ln = n_len - s0 if n_damp < int(8.0 * ROLL_TAU * SR) else int(8.0 * ROLL_TAU * SR)
            y = self._stroke(e.pitch, vs_eq, rng, ln, roll=True, v_layer=v_layer, cents=rcents)
            tt = np.minimum(np.arange(ln), n_damp) / SR
            y *= np.exp(-tt / ROLL_TAU)[:, None]
            if ln < n_len - s0:
                f = int(0.1 * SR)
                y[-f:] *= raised_cosine(f, False)[:, None]
            mix_into(buf, y, s0)
        buf[n_gate:] *= release_curve(n_len - n_gate, 5.0)[:, None]
        return buf

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        self._last = {}
        self.trace = []
        for e in notes:
            if e.articulation in ("roll", "swell"):
                buf = self._render_roll(e, rng)
            else:
                buf = self._render_hit(e, rng)
            mix_into(out, buf, int(round(e.start * SR)))
        if EQ:
            out = signal.sosfilt(np.concatenate([biquad(k, f, q, g) for k, f, q, g in EQ]), out, axis=0)
        return peak_limit(out)


INSTRUMENTS = {"timpani": lambda **kw: Timpani(**kw)}
