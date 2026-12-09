"""GRAVELUCK tuba: one player, VSCO 2 CE tuba samples (CC0) + our own dynamics/legato/loop processing.

    from core.registry import create
    tuba = create("tuba")
    audio = tuba.render([NoteEvent(38, 0.0, 2.5, 100, "sustain")])

Articulations (all D1 26 .. F4 65, max_polyphony 1):
  sustain   held note, natural tongued attack, 3 recorded dynamic layers (pp / mf / ff) from Bb1 to Bb3,
            1 layer at the edges (F1 for D1..G1, D4 for C4..F4) whose dynamics are synthesised.
  legato    slurred: no re-articulation when the note starts within 40 ms of the previous note's end; the
            previous note glides toward the new pitch and crossfades out, the new note enters past its
            attack with a short glide from the old pitch (a lip slur rather than a crossfade).
  staccato  short tongued note (4 round robins x 2 layers per recorded root, takes with unclear pitch
            dropped); written durations shorter than the note body cut it; D1..A#1 from gated sustain.
  marcato   accented sustain: the staccato attack crossfades into the sustained body (+2.5 dB accent).
Dynamics: d(t) = velocity/127 * expr(t). Level -29.5*(1-d)^1.26 dB; timbre from layer crossfades between the
recorded layers, and outside the recorded span a dynamic EQ (darker below the softest layer; brighter plus a
band-limited exciter above the loudest), fitted to the measured layer-to-layer spectra. See README.md.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy import signal

HERE = Path(__file__).resolve().parent
for _p in (str(HERE.parents[1]), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import SR                                             # noqa: E402
from core.analysis import lufs_momentary_max                    # noqa: E402
from core.dsp import biquad, mix_into, raised_cosine, release_curve  # noqa: E402
from core.events import NoteEvent                                # noqa: E402
from core.instrument import Instrument                           # noqa: E402
from core.paths import library                                   # noqa: E402
from core.samples import load_sample                             # noqa: E402
from tuba_dsp import (BELL, CTRL, LOWSHELF, exciter, extend_loop, flatten_pitch,  # noqa: E402
                      phase_rotate, read_var, svf_chain)

CAL_PATH = HERE / "calibration.json"

# ---- dynamics ---------------------------------------------------------------------------------------------
SUS_LAYER_POS = {0: 0.20, 42: 0.52, 84: 0.88}     # SFZ lovel -> position of the recording on the d axis
STAC_LAYER_POS = {0: 0.30, 63: 0.80}
SINGLE_LAYER_POS = 0.55                           # D4 sustain take (one recording, mf-ish): synthetic dynamics
PEDAL_KEY, PEDAL_POS = 29, 0.62                   # F1 pedal take (one recording) serves D1..G1 ...
PEDAL_FF_KEY, PEDAL_FF_POS = 34, 1.0              # ... with the Bb1 ff take (shifted down) borrowed as its ff layer
XF_WIDTH = 0.5                                    # fraction of the gap between two layers used to crossfade
PEDAL_XF_WIDTH = 0.3
LEVEL_R, LEVEL_P = 29.5, 1.26                     # level_db(d) = -R (1 - d)^P : vel30 -21 dB, vel96 -5 dB
T_SUS = -15.0                                     # LUFS (momentary max) of a sustain zone at d = 1
T_STAC = -16.0                                    # same for a staccato note body
PEAK_CEIL_DB = -3.6                               # no zone may peak above this at its loudest dynamic
PEAK_GUARD_DB = -3.1                              # per-note safety net (scales a note down if ever exceeded)
ROTATE_MIN_DB = 1.0                               # phase-rotate a take when that lowers its peak by >= this
VAR_DB = 0.4                                      # per-note level humanisation (+-), included in the headroom cap
H1_TARGET_DB, H1_MAX_BOOST_DB = -6.0, 10.0        # fundamental reinforcement (pedal / Bb1 takes, see README v3)
# timbre deficit delta = d - (layer position of what is sounding); allowed range per zone family
DELTA_RANGE = {"sus3": (-0.25, 0.15), "single": (-0.45, 0.35), "stac": (-0.30, 0.20), "pedal": (-0.50, 0.06)}
LAYER_STEP = 0.35                                 # delta of one recorded layer step (v1->v2, v2->v3)
EQ_SECTIONS = [(LOWSHELF, 150.0, 0.7), (BELL, 1000.0, 0.7), (BELL, 2700.0, 0.5)]
# per layer step (fitted to the measured mean spectra, see README): (lowshelf, bell 1k, bell 2.7k) dB
EQ_UP = (-3.3, 3.2, 23.7)
EQ_DOWN = (8.4, -11.4, -0.6)
DRIVE_UP = 0.38                                   # exciter drive per layer step above the recorded timbre

# ---- envelopes (seconds) ------------------------------------------------------------------------------------
ATTACK = 0.003
RELEASE = 1.0                  # free note ending: -60 dB/s, fitted to the takes' own endings (README, v3)
RELEASE_DB_PER_S = 60.0
RELEASE_FOLLOWED = 0.15        # a note followed (within RELEASE) by a new tongued note stops faster
RELEASE_SHAPE = 5.0            # core.dsp.release_curve shape for short (followed / staccato) releases
STAC_RELEASE = 0.12            # must match tuba_calib.STAC_RELEASE
LOW_STAC_BODY = 0.32           # D1..A#1 staccato = gated sustain (tuba_calib uses the same values)
LOW_STAC_RELEASE = 0.18
LEG_WINDOW = 0.04              # contract: a legato note within 40 ms of the previous end is slurred
LEG_OVERLAP = 0.03             # previous note keeps sounding this long into the slur
LEG_RELEASE = 0.06
LEG_FADE = 0.05
LEG_GLIDE = 0.06
GLIDE_FRAC, GLIDE_MAX = 0.35, 1.5
MONO_TOL = 0.05                # overlaps up to this are read as connections (earlier note is cut)
MARC_XF_START, MARC_XF_LEN, MARC_ACCENT_DB = 0.075, 0.07, 2.5
REPEAT_WINDOW = 2.0            # a repeated pitch within this alternates to a neighbouring recorded root


@dataclass
class TZone:
    path: Path
    root: float
    lokey: int
    hikey: int
    layer: float
    gain_db: float
    rr: int
    start: float
    kind: str                 # "sus" | "stac"
    family: str               # "sus3" | "single" | "stac"
    group: int                # SFZ key of the recorded root (zones of one group share a key range)
    loop_a: float = 0.0
    loop_b: float = 0.0
    loop_corr: float = 0.0
    legato_skip: float = 0.1
    body_end: float = 0.3
    lufs: float = -30.0
    peak_db: float = -20.0
    drift_t0: float = 0.0
    drift_dt: float = 0.05
    drift_c: np.ndarray | None = None     # slow pitch drift of the take (cents vs its tuning), flattened on read
    low_stac: dict | None = None          # key -> cents: tuning of this take's attack gated as a low staccato
    nominal_db: float = 0.0               # loudness-normalising gain before the group's headroom cut
    sus_end: float = 0.0                  # s: end of the sustained part of the take (after it: the player stops)
    h1_rel_db: float = 0.0                # fundamental vs strongest partial (calibration), for reinforcement

    def __post_init__(self):
        self.nominal_db = self.gain_db

    def covers(self, p: float) -> bool:
        return self.lokey <= p <= self.hikey


def level_db(d):
    return -LEVEL_R * np.clip(1.0 - np.asarray(d, dtype=float), 0.0, 1.0) ** LEVEL_P


def eq_gains(delta: np.ndarray) -> np.ndarray:
    s = np.asarray(delta, dtype=float) / LAYER_STEP
    up = np.clip(s, 0.0, None)[:, None] * np.array(EQ_UP)
    dn = np.clip(-s, 0.0, None)[:, None] * np.array(EQ_DOWN)
    return up + dn


def release_env(n: int, natural: bool) -> np.ndarray:
    """1 -> 0 over n samples. natural: linear-in-dB decay at RELEASE_DB_PER_S with a 50 ms raised-cosine
    landing (the shape of the recorded note endings); else core.dsp.release_curve (fast, for releases that
    a following note masks or that are short)."""
    if not natural or n < int(0.3 * SR):
        return release_curve(n, RELEASE_SHAPE)
    t = np.arange(n) / SR
    g = 10.0 ** (-RELEASE_DB_PER_S * t / 20.0)
    k = min(n, int(0.05 * SR))
    g[n - k:] *= raised_cosine(k, False)
    return g


def layer_weights(d: np.ndarray, levels: list[float], width: float = XF_WIDTH) -> list[np.ndarray]:
    """Equal-power crossfade between neighbouring layers, compressed into the middle XF_WIDTH of each gap
    (a velocity mostly sounds ONE recording; crescendos still morph continuously)."""
    k = len(levels)
    if k == 1:
        return [np.ones_like(d)]
    lv = np.array(levels)
    dc = np.clip(d, lv[0], lv[-1])
    idx = np.clip(np.searchsorted(lv, dc, side="right") - 1, 0, k - 2)
    frac = (dc - lv[idx]) / (lv[idx + 1] - lv[idx])
    frac = np.clip((frac - 0.5) / width + 0.5, 0.0, 1.0)
    ws = []
    for j in range(k):
        ws.append(np.where(idx == j, np.cos(frac * np.pi / 2), 0.0) + np.where(idx + 1 == j, np.sin(frac * np.pi / 2), 0.0))
    return ws


class Tuba(Instrument):
    id = "tuba"
    name = "Tuba (one player)"
    family = "brass"
    ranges = {"sustain": (26, 65), "legato": (26, 65), "marcato": (26, 65), "staccato": (26, 65)}
    max_polyphony = 1
    tail = 1.1

    def __init__(self, **options):
        super().__init__(**options)
        cal = json.loads(CAL_PATH.read_text(encoding="utf-8"))
        lib = library("vsco2ce")
        self.sus: list[TZone] = []
        self.stac: list[TZone] = []
        groups: dict[int, int] = {}
        for z in cal["sustain"]:
            groups[z["key"]] = groups.get(z["key"], 0) + 1
        def sus_zone(z, lokey, hikey, pos, family, group):
            dr = z["drift"]
            return TZone(lib / z["file"], z["root"], lokey, hikey, pos, T_SUS - z["lufs_max"], 0, z["start"], "sus",
                         family, group, z["loop_a"], z["loop_b"], z["loop_corr"], z["legato_skip"], 0.0, z["lufs_max"],
                         z["peak_db"], dr["t0"], dr["dt"], np.array(dr["cents"], dtype=float),
                         {int(k): v for k, v in z.get("low_stac_offsets", {}).items()} or None, 0.0, z["sus_end"],
                         z["fundamental_rel_db"])
        for z in cal["sustain"]:            # gains are capped for headroom on first use (_zone_cal)
            if z["key"] == PEDAL_KEY:
                self.sus.append(sus_zone(z, z["lokey"], z["hikey"], PEDAL_POS, "pedal", z["key"]))
                ffz = next(q for q in cal["sustain"] if q["key"] == PEDAL_FF_KEY and q["lovel"] == 84)
                self.sus.append(sus_zone(ffz, z["lokey"], z["hikey"], PEDAL_FF_POS, "pedal", z["key"]))
                continue
            single = groups[z["key"]] == 1
            pos = SINGLE_LAYER_POS if single else SUS_LAYER_POS[z["lovel"]]
            self.sus.append(sus_zone(z, z["lokey"], z["hikey"], pos, "single" if single else "sus3", z["key"]))
        for z in cal["staccato"]:
            if not z["use"]:
                continue
            gain = T_STAC - z["lufs_max"]
            self.stac.append(TZone(lib / z["file"], z["root"], z["lokey"], z["hikey"], STAC_LAYER_POS[z["lovel"]], gain,
                                   z["rr"], 0.0, "stac", "stac", z["key"], body_end=z["body_end"],
                                   lufs=z["lufs_max"], peak_db=z["peak_db"], h1_rel_db=z["fundamental_rel_db"]))
        self.sus_groups = sorted({z.group for z in self.sus})
        self._comp: dict = {}
        self._takes: dict = {}
        self._take_peak: dict = {}
        self._take_dl: dict = {}
        self.guard_hits = 0                   # notes the safety guard had to scale (should stay 0)
        self.guard_log: list = []
        self._rr: dict = {}
        self._last_on: dict = {}

    # ---- validation: a monophonic line may touch / overlap by a hair (humanised timing) -----------------------
    def problems(self, notes):
        srt = sorted(notes, key=lambda e: (e.start, e.pitch))
        adj = []
        for i, e in enumerate(srt):
            if i + 1 < len(srt):
                nx = srt[i + 1]
                if nx.start > e.start + 1e-6 and 0.0 < e.end - nx.start <= MONO_TOL:
                    e = NoteEvent(e.pitch, e.start, nx.start - e.start, e.velocity, e.articulation, e.expr,
                                  e.params, e.track, e.instrument)
            adj.append(e)
        return super().problems(adj)

    @staticmethod
    def is_legato(e: NoteEvent) -> bool:
        return e.articulation == "legato" or bool(e.params.get("legato"))

    # ---- zone choice -------------------------------------------------------------------------------------------
    def _group_zones(self, zones: list[TZone], pitch: float) -> list[TZone]:
        zs = [z for z in zones if z.covers(pitch)]
        if not zs:
            dmin = min(abs(z.root - pitch) for z in zones)
            g = min((z for z in zones if abs(z.root - pitch) <= dmin + 1e-6), key=lambda z: z.group).group
            zs = [z for z in zones if z.group == g]
        return zs

    def _alt_group(self, group: int) -> int | None:
        if not any(z.group == group and z.family == "sus3" for z in self.sus):
            return None
        cands = [g for g in self.sus_groups if g != group and abs(g - group) <= 5
                 and any(z.group == g and z.family == "sus3" for z in self.sus)]
        return min(cands, key=lambda g: (abs(g - group), g)) if cands else None

    def _pick_stac(self, zs: list[TZone], layer: float, rng) -> TZone:
        pool = sorted([z for z in zs if abs(z.layer - layer) < 1e-6], key=lambda z: z.rr)
        key = (pool[0].group, layer)
        i = self._rr.get(key, int(rng.integers(0, 1 << 16)))
        self._rr[key] = i + 1
        return pool[i % len(pool)]

    # ---- loudness compensation of the dynamic EQ/exciter (measured once per zone) -------------------------------
    def _zone_cal(self, z: TZone):
        """Once per zone: loudness compensation of the dynamic EQ/exciter over the zone's delta range, and the
        headroom need of its gain (peak of the whole take, as changed by the processing, at the loudest
        dynamic the zone can sound at must stay under PEAK_CEIL_DB). All zones of a recorded root (layers,
        round robins) take the largest cut of the group, so crossfades between them stay loudness-matched."""
        key = (z.path, z.group, z.family)
        if key in self._comp:
            return self._comp[key][:2]
        lo, hi = DELTA_RANGE[z.family]
        grid = np.round(np.arange(lo, hi + 1e-9, 0.05), 3)
        x = self._take(z).astype(np.float64)
        if z.kind == "sus":
            s0 = int(z.start * SR)
            seg = x[s0:s0 + int(1.2 * SR)]
        else:
            seg = x[: int((z.body_end + 0.05) * SR)]
        ref = lufs_momentary_max(seg)
        pk0 = float(np.abs(seg).max())
        top = z.family in ("single", "stac") and z.layer >= 0.55 or (z.family == "sus3" and z.layer > 0.8) \
            or (z.family == "pedal" and z.layer >= PEDAL_FF_POS)
        nominal = z.nominal_db - self._take_dl[z.path]
        comp, cap = [], []
        for dl in grid:
            y = self._timbre(seg, np.full(len(seg) // CTRL + 2, dl))
            c = ref - lufs_momentary_max(y)
            comp.append(c)
            d = 1.0 if (top and dl >= hi - 1e-9) else float(np.clip(z.layer + dl, 0.0, 1.0))
            pk = self._take_peak[z.path] + 20 * np.log10(np.abs(y).max() / pk0)
            cap.append(PEAK_CEIL_DB - VAR_DB - pk - c - float(level_db(d)))
        self._comp[key] = (grid, np.array(comp), nominal - float(min(cap)), nominal)
        if z.kind == "sus":
            mates = [q for q in self.sus if q.group == z.group]
        else:
            mates = [q for q in self.stac if q.group == z.group]
        for q in mates:                      # calibrate the whole group, then share its largest headroom cut
            self._zone_cal(q)
        cut = max(0.0, max(self._comp[(q.path, q.group, q.family)][2] for q in mates))
        for q in mates:
            q.gain_db = self._comp[(q.path, q.group, q.family)][3] - cut
        return self._comp[key][:2]

    @staticmethod
    def _timbre(buf: np.ndarray, delta_b: np.ndarray) -> np.ndarray:
        """Dynamic EQ + exciter for a control-rate delta curve."""
        drive_b = DRIVE_UP * np.clip(delta_b / LAYER_STEP, 0.0, None)
        if drive_b.max() > 1e-3:           # steepened wave first, then the bell/radiation shaping
            drive = np.interp(np.arange(len(buf)), np.arange(len(drive_b)) * CTRL, drive_b)
            buf = exciter(buf, drive)
        g = eq_gains(delta_b)
        if np.abs(g).max() > 0.05:
            buf = svf_chain(buf, EQ_SECTIONS, g)
        return buf

    # ---- reading one zone --------------------------------------------------------------------------------------
    def _take(self, z: TZone) -> np.ndarray:
        """The audio of a zone, prepared once per take: sustain takes with their slow pitch drift flattened;
        then phase-rotated if that lowers the take's peak by >= ROTATE_MIN_DB (same spectrum, more headroom).
        The prepared take's peak (dBFS, whole take) goes to self._take_peak for the headroom calibration."""
        x = self._takes.get(z.path)
        if x is None:
            x = load_sample(z.path).astype(np.float64)
            if z.drift_c is not None and len(z.drift_c):
                x = flatten_pitch(x, z.drift_t0, z.drift_dt, z.drift_c)
            s0 = int(z.start * SR)
            s1 = int((z.sus_end if z.kind == "sus" else z.body_end + 0.05) * SR)
            dl = 0.0
            g1 = float(np.clip(H1_TARGET_DB - z.h1_rel_db, 0.0, H1_MAX_BOOST_DB))
            if g1 >= 1.0:   # the pedal / Bb1 takes: fundamental 15-19 dB under the strongest partial
                l0 = lufs_momentary_max(x[s0:s1])
                x = signal.sosfilt(biquad("peak", 440.0 * 2 ** ((z.root - 69) / 12), 2.0, g1), x, axis=0)
                dl = lufs_momentary_max(x[s0:s1]) - l0
            self._take_dl[z.path] = dl
            xr = phase_rotate(x)
            p0, p1 = float(np.abs(x).max()), float(np.abs(xr[int(0.01 * SR):]).max())
            if 20 * np.log10(p0 / p1) >= ROTATE_MIN_DB:
                x = xr
            x = np.ascontiguousarray(x, dtype=np.float32)
            self._takes[z.path] = x
            self._take_peak[z.path] = float(20 * np.log10(np.abs(x[s0:s1]).max() + 1e-12))
        return x

    def _read(self, z: TZone, pitch: float, n_out: int, skip: float, cents: float, bend: np.ndarray | None) -> np.ndarray:
        x = self._take(z)
        base = 2.0 ** ((pitch - z.root + cents / 100.0) / 12.0)
        steps = np.full(n_out, base) if bend is None else base * 2.0 ** (bend / 12.0)
        pos0 = (z.start + skip) * SR
        need = int(pos0 + steps.sum()) + 128
        if need > len(x):
            if z.kind == "sus":
                x = extend_loop(x, need, int(z.loop_a * SR), int(round(z.loop_b * SR)), z.loop_corr)
            else:
                x = np.concatenate([x, np.zeros((need - len(x), 2), dtype=np.float32)])
        return read_var(x, pos0, steps)

    def _layers(self, zs_by_layer: dict, e: NoteEvent, d: np.ndarray, n_note: int, skip_fn, cents,
                bend, rng, family_clip: str) -> tuple[np.ndarray, np.ndarray]:
        """Crossfaded layers + dynamic timbre for one note. Returns (audio at the calibrated zone gains, the
        loudness compensation of the timbre processing in dB per control block). `cents` may be a function of
        the zone (per-take tuning offsets)."""
        levels = sorted(zs_by_layer)
        ws = layer_weights(d, levels, PEDAL_XF_WIDTH if family_clip == "pedal" else XF_WIDTH)
        nb = len(d)
        buf = np.zeros((n_note, 2))
        comp = np.zeros(nb)
        tb = np.arange(nb) * CTRL
        used = [(zs_by_layer[lv], w) for lv, w in zip(levels, ws) if w.max() >= 1e-3]
        # synthetic timbre only outside the recorded span: darker below the softest layer, brighter above the
        # loudest; between layers the real crossfade carries the timbre (delta 0)
        lo, hi = DELTA_RANGE[family_clip]
        delta = np.where(d < levels[0], d - levels[0], np.where(d > levels[-1], d - levels[-1], 0.0))
        delta = np.clip(delta, lo, hi)
        for z, _ in used:
            self._zone_cal(z)
        for z, w in used:
            c = cents(z) if callable(cents) else cents
            y = self._read(z, e.pitch, n_note, skip_fn(z), c, bend).astype(np.float64)
            g = w * 10.0 ** (z.gain_db / 20.0)
            buf += y * np.interp(np.arange(n_note), tb, g)[:, None]
            grid, ctab = self._zone_cal(z)[:2]
            comp += w * w * np.interp(delta, grid, ctab)
        buf = self._timbre(buf, delta)
        return buf, comp

    # ---- rendering -----------------------------------------------------------------------------------------------
    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        self._rr = {}
        self._last_on = {}
        N = len(notes)
        slurred = [False] * N
        for i in range(1, N):
            e, p = notes[i], notes[i - 1]
            if self.is_legato(e) and e.start > p.start and abs(e.start - p.end) < LEG_WINDOW:
                slurred[i] = True
        for i, e in enumerate(notes):
            nxt = notes[i + 1] if i + 1 < N else None
            prev = notes[i - 1] if i > 0 else None
            if e.articulation == "staccato":
                buf = self._staccato(e, nxt, rng)
            else:
                buf = self._sustained(e, prev, nxt, slurred[i], bool(nxt is not None and slurred[i + 1]), rng)
            mix_into(out, buf, int(round(e.start * SR)))
        return out

    def _dyn(self, e: NoteEvent, n_note: int) -> np.ndarray:
        nb = n_note // CTRL + 2
        tb = np.arange(nb) * CTRL / SR
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            ex = np.interp(np.minimum(tb, e.duration), pts[:, 0], pts[:, 1])
        else:
            ex = np.ones(nb)
        return np.clip(float(e.velocity) / 127.0 * ex, 0.0, 1.0)

    def _variation(self, rng) -> tuple[float, float, float]:
        """Per-note humanisation: detune (cents), level (dB), attack start offset (s)."""
        return float(rng.uniform(-1.5, 1.5)), float(rng.uniform(-VAR_DB, VAR_DB)), float(rng.uniform(0.0, 0.004))

    def _sustained(self, e: NoteEvent, prev, nxt, slurred: bool, slur_next: bool, rng) -> np.ndarray:
        cents, var_db, off = self._variation(rng)
        # gate and release from what follows (one player: a new note stops the old one)
        natural = False
        if slur_next:
            gate, rel = (nxt.start - e.start) + LEG_OVERLAP, LEG_RELEASE
        elif nxt is not None and nxt.start - e.end < RELEASE:
            gate = min(e.duration, nxt.start - e.start)
            rel = float(np.clip(nxt.start - e.end + RELEASE_FOLLOWED, RELEASE_FOLLOWED, RELEASE))
            natural = rel >= 0.3
        else:
            gate, rel, natural = e.duration, RELEASE, True
        n_note = int(np.ceil((gate + rel) * SR))
        gate_s = int(round(gate * SR))
        d = self._dyn(e, n_note)
        # pitch bends of a slur: in from the previous pitch, out toward the next
        bend = None
        if slurred or slur_next:
            t = np.arange(n_note) / SR
            bend = np.zeros(n_note)
            if slurred:
                b0 = float(np.clip(GLIDE_FRAC * (prev.pitch - e.pitch), -GLIDE_MAX, GLIDE_MAX))
                k = t < LEG_GLIDE
                bend[k] = b0 * (1.0 - raised_cosine(int(k.sum()), True))
            if slur_next:
                b1 = float(np.clip(GLIDE_FRAC * (nxt.pitch - e.pitch), -GLIDE_MAX, GLIDE_MAX))
                ts = nxt.start - e.start - 0.01
                k = t >= ts
                ramp = np.clip((t[k] - ts) / LEG_GLIDE, 0.0, 1.0)
                bend[k] += b1 * (0.5 - 0.5 * np.cos(np.pi * ramp))
        # repeated pitch: alternate with a neighbouring recorded root (no machine-gun)
        zs = self._group_zones(self.sus, e.pitch)
        group = zs[0].group
        key = round(float(e.pitch), 2)
        if not slurred:
            last = self._last_on.get(key)
            cnt = self._rr.get(("sus", key), 0)
            if last is not None and e.start - last < REPEAT_WINDOW:
                cnt += 1
            else:
                cnt = 0
            self._rr[("sus", key)] = cnt
            self._last_on[key] = e.start
            if cnt % 2 == 1:
                alt = self._alt_group(group)
                if alt is not None:
                    zs = [z for z in self.sus if z.group == alt]
        by_layer = {z.layer: z for z in zs}
        family = zs[0].family
        if slurred:
            skip_fn = lambda z: z.legato_skip                       # noqa: E731
        elif e.articulation == "marcato":
            skip_fn = lambda z: float(np.clip(z.legato_skip, 0.06, 0.2))   # noqa: E731
        else:
            skip_fn = lambda z: off                                 # noqa: E731
        buf, comp = self._layers(by_layer, e, d, n_note, skip_fn, cents, bend, rng, family)
        lvl = level_db(d) + comp + var_db
        g = 10.0 ** (lvl / 20.0)
        buf *= np.interp(np.arange(n_note), np.arange(len(g)) * CTRL, g)[:, None]
        env = np.ones(n_note)
        if e.articulation == "marcato":
            buf = self._marcato_attack(e, buf, d, cents, rng, env)
        else:
            a = max(1, int((LEG_FADE if slurred else ATTACK) * SR))
            a = min(a, n_note)
            env[:a] = raised_cosine(a, True)
        if n_note > gate_s:
            env[gate_s:] *= release_env(n_note - gate_s, natural)
        return self._guard(buf * env[:, None])

    def _guard(self, buf: np.ndarray) -> np.ndarray:
        pk = float(np.abs(buf).max()) if len(buf) else 0.0
        lim = 10.0 ** (PEAK_GUARD_DB / 20.0)
        if pk > lim:
            self.guard_hits += 1
            self.guard_log.append(round(20 * np.log10(pk), 2))
            buf = buf * (lim / pk)
        return buf

    def _marcato_attack(self, e: NoteEvent, body: np.ndarray, d: np.ndarray, cents: float, rng, env: np.ndarray) -> np.ndarray:
        """Crossfade a staccato attack (accent) into the sustained body (which starts past its own attack)."""
        n_note = len(body)
        i0 = int(MARC_XF_START * SR)
        nx = int(MARC_XF_LEN * SR)
        if not any(z.covers(e.pitch) for z in self.stac):
            # D1..A#1: no recorded staccato -> accent by envelope on the sustain (which keeps its attack)
            t = np.arange(n_note) / SR
            acc = 10 ** ((3.5 * np.exp(-t / 0.12)) / 20.0)
            a = max(1, int(ATTACK * SR))
            env[:a] = raised_cosine(a, True)
            return body * acc[:, None]
        n_att = i0 + nx
        zs = self._group_zones(self.stac, e.pitch)
        by_layer = {}
        for lv in sorted({z.layer for z in zs}):
            by_layer[lv] = self._pick_stac(zs, lv, rng)
        att, comp = self._layers(by_layer, e, d[: n_att // CTRL + 2], n_att, lambda z: 0.0, cents, None, rng, "stac")
        lvl = level_db(d[: len(comp)]) + comp + MARC_ACCENT_DB + (T_SUS - T_STAC)
        g = 10.0 ** (lvl / 20.0)
        att *= np.interp(np.arange(n_att), np.arange(len(g)) * CTRL, g)[:, None]
        fade_out = np.ones(n_att)
        fade_out[i0:] = np.cos(np.linspace(0, np.pi / 2, nx))
        fade_in = np.zeros(n_note)
        fade_in[i0:i0 + nx] = np.sin(np.linspace(0, np.pi / 2, nx))
        fade_in[i0 + nx:] = 1.0
        a = max(1, int(ATTACK * SR))
        att[:a] *= raised_cosine(a, True)[:, None]
        # the accent never pushes the note past the headroom ceiling: where attack and body overlap their peaks
        # can add, so the attack part is scaled (bisection) until the combined start fits
        lim = 10.0 ** ((PEAK_CEIL_DB - VAR_DB) / 20.0)
        head = body[:n_att] * fade_in[:n_att, None]
        tailpart = att * fade_out[:, None]
        if float(np.abs(head + tailpart).max()) > lim:
            lo_f, hi_f = 0.0, 1.0
            for _ in range(10):
                f = 0.5 * (lo_f + hi_f)
                if float(np.abs(head + f * tailpart).max()) > lim:
                    hi_f = f
                else:
                    lo_f = f
            tailpart *= lo_f
        out = body * fade_in[:, None]
        out[:n_att] += tailpart
        return out

    def _staccato(self, e: NoteEvent, nxt, rng) -> np.ndarray:
        cents, var_db, _ = self._variation(rng)
        avail = e.duration if nxt is None else min(e.duration, max(0.06, nxt.start - e.start))
        if any(z.covers(e.pitch) for z in self.stac):
            zs = self._group_zones(self.stac, e.pitch)
            by_layer = {lv: self._pick_stac(zs, lv, rng) for lv in sorted({z.layer for z in zs})}
            # the body ends where the recorded body of the layer that sounds (most) ends: body / step
            d0 = np.array([float(e.velocity) / 127.0 * (float(np.interp(0.0, *np.asarray(e.expr, float).T)) if e.expr else 1.0)])
            levels = sorted(by_layer)
            zmain = by_layer[levels[int(np.argmax([w[0] for w in layer_weights(d0, levels)]))]]
            body = zmain.body_end / 2.0 ** ((e.pitch - zmain.root) / 12.0)
            family, skip, rel = "stac", 0.0, STAC_RELEASE
            extra_db = 0.0
        else:   # D1..A#1: gated sustain (pedal notes speak slower; slightly longer body)
            zs = self._group_zones(self.sus, e.pitch)
            by_layer = {z.layer: z for z in zs}
            body = LOW_STAC_BODY
            family, skip, rel = zs[0].family, 0.0, LOW_STAC_RELEASE
            extra_db = T_STAC - T_SUS
            c0 = cents

            def cents(z, c0=c0, p=e.pitch):        # the pedal take's attack carries its own tuning
                if not z.low_stac:
                    return c0
                ks = sorted(z.low_stac)
                return c0 - float(np.interp(p, ks, [z.low_stac[k] for k in ks]))
        gate = float(np.clip(avail, 0.06, body))
        n_note = int(np.ceil((gate + rel) * SR))
        gate_s = int(round(gate * SR))
        d = self._dyn(e, n_note)
        buf, comp = self._layers(by_layer, e, d, n_note, lambda z: skip, cents, None, rng, family)
        lvl = level_db(d) + comp + var_db + extra_db
        g = 10.0 ** (lvl / 20.0)
        buf *= np.interp(np.arange(n_note), np.arange(len(g)) * CTRL, g)[:, None]
        env = np.ones(n_note)
        a = max(1, int(ATTACK * SR))
        env[:a] = raised_cosine(a, True)
        env[gate_s:] *= release_curve(n_note - gate_s, RELEASE_SHAPE)
        return self._guard(buf * env[:, None])


INSTRUMENTS = {"tuba": lambda **kw: Tuba(**kw)}
