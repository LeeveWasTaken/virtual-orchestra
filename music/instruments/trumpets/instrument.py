"""Trumpets: a section of three (a3), built from the VSCO 2 CE solo trumpet (CC0).

Every note is played by one, two or three virtual players ("players"): a lone line is a3 (three players in
unison, each with his own recording, tuning, timing and drift), a chord divides the section (top note =
1st trumpet). The section's total power is constant: a3 unison and a three-note chord at the same velocity
are equally loud, a single player is 4.8 dB softer than the a3 unison.

Dynamics change the timbre, not only the level (d = velocity/127 * expr, continuous along a note):
  * each player plays ONE recorded take (soft v1 or f v3; players switch at different dynamics) and a
    time-varying shelf morphs its brightness to where the dynamic sits between the takes (mixing two takes
    of the same pitch would phase-cancel);
  * below mf a tracking low-pass veils the tone (soft = mellow, distant) and the tongue softens;
  * from mf up a brass-band lift plus a band-limited Burgers steepening term add the ff brass (1.5-5 kHz
    grows much faster than the level, as in a real bore at high pressure), and slow-blooming takes get a
    firm tongued attack.
Calibration (trumpets_calib.py -> calibration.json) aligns attacks, tunes every take (and flattens most of
its attack scoop and slow drift), normalises loudness and keeps brightness continuous across the key map.
See README.md for ranges, params, sources and measurements.
"""
from __future__ import annotations

import json
import sys
import zlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(HERE.parents[1]))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402
from scipy import signal  # noqa: E402
from scipy.ndimage import uniform_filter1d  # noqa: E402

from core import SR  # noqa: E402
from core.dsp import biquad, mix_into, raised_cosine, release_curve, smooth_noise  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.instrument import Instrument  # noqa: E402
from core.paths import library  # noqa: E402
from core.samples import load_sample  # noqa: E402
from core.theory import midi_to_hz  # noqa: E402

from trumpets_dsp import extend_loop, steepen, svf_highshelf, svf_lowpass, vread  # noqa: E402

CTRL = 64                       # control-rate block (samples)
LOW, HIGH = 54, 86              # F#3 .. D6 sounding (brief + a real section's practical compass)
PLAYER_DB = -10 * np.log10(3)   # each player carries a third of the section's power


@dataclass
class Zone:
    path: Path
    key: int
    lokey: int
    hikey: int
    root: float
    layer: float
    rr: int
    start: float
    gain_db: float
    loop_a: float = 0.0
    loop_b: float = 0.0
    sus_end: float = 0.0
    track: tuple = ()
    tilt_db: float = 0.0
    c_t: float = 0.0
    cmap: tuple = ()
    ff_tilt_db: float = 0.0
    att_gain: tuple = ()
    track_long: tuple = ()


@lru_cache(maxsize=1)
def _calibration() -> dict:
    p = HERE / "calibration.json"
    if not p.exists():
        from trumpets_calib import CAL_PATH, build, dumps, ff_match
        cal = build()
        CAL_PATH.write_text(dumps(cal), encoding="utf-8", newline="\n")
        ff_match(cal)
        CAL_PATH.write_text(dumps(cal), encoding="utf-8", newline="\n")
    return json.loads(p.read_text(encoding="utf-8"))


@lru_cache(maxsize=12)
def _extended(path: str, need_s: float, a: float, b: float) -> np.ndarray:
    x = load_sample(path)
    return extend_loop(x, int(need_s * SR), int(a * SR), int(b * SR), int(0.25 * SR))


_KW = np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0), biquad("highpass", 38.0, 0.5, 0.0)])


def _kpower(x: np.ndarray, win: float = 0.1) -> np.ndarray:
    """K-weighted (BS.1770) power, channels summed, centred moving average of `win` s (never negative):
    a loudness follower."""
    k = signal.sosfilt(_KW, x, axis=0)
    p = np.maximum(uniform_filter1d((k * k).sum(axis=1), int(win * SR), mode="nearest"), 0.0)
    return p + 1e-14 + 1e-7 * p.max()


@lru_cache(maxsize=64)
def _hp_sos(fc: float) -> np.ndarray:
    return signal.butter(4, fc, "high", fs=SR, output="sos")


def _interp_ctrl(v: np.ndarray, n: int) -> np.ndarray:
    """Control-rate values (one per CTRL block, first at sample 0) -> per-sample, length n."""
    return np.interp(np.arange(n), np.arange(len(v)) * CTRL, v)


class Trumpets(Instrument):
    id = "trumpets"
    name = "Trumpets (section of 3)"
    family = "brass"
    ranges = {"sustain": (LOW, HIGH), "legato": (LOW, HIGH), "marcato": (LOW, HIGH), "staccato": (LOW, HIGH)}
    max_polyphony = 3
    tail = 0.5                      # release 0.25 s + the 3rd player's lag; staccato ends before its written end
    unpitched = False

    # ---- tunables (all measured in README) ------------------------------------------------------------
    LEVEL_D = [0.0, 0.236, 0.5, 0.756, 0.945, 1.0]          # dynamic d ...
    LEVEL_DB = [-27.0, -17.4, -8.3, 0.0, 3.1, 3.7]          # ... -> level re. velocity 96 (dB)
    ART_DB = {"sus": -4.6, "stac": -3.6}                    # trim to the -20 LUFS reference
    REL = 0.25                             # s, release after note-off (sustain)
    REL_SHAPE = 4.5
    LEG_OVERLAP = 0.035                    # s the previous note keeps sounding under a slurred note
    LEG_REL = 0.05                         # s, its fast release
    LEG_FADE = 0.03                        # s, fade-in of a slurred note
    LEG_SKIP = 0.09                        # s of the new sample's attack skipped on a slur
    LEG_EARLY = 0.012                      # s a slurred note starts before its written start (centres the junction)
    FIRM_D0, FIRM_D1 = 0.4, 0.75             # attack firming ramps in from mp to f
    LAYER_TH = (0.35, 0.25, 0.45)            # where each player switches to the louder take (darker take morphs up less)
    MORPH_MAX_DB = 15.0                      # largest shelf used to morph a take's brightness
    HP_RATIO, HP_MAX = 0.65, 250.0          # tracking high-pass (4th order) at 0.65 x f0, at most 250 Hz
    LEVEL_STRENGTH, LEVEL_MAX_DB = 0.6, 5.0   # held-note leveller
    BREATH_DB = 0.6                          # slow per-player intensity wander (+-dB), like the pitch drift
    FLAT_SUS = 0.7                         # share of the recorded attack pitch scoop removed (sustain, first 0.35 s)
    FLAT_BODY = 0.85                       # share of the take's slow intonation drift removed after the attack
    FLAT_STAC = 0.75                       # ... and on staccato notes (whole note)
    STAC_LEN = 1.0                         # s, staccato one-shot cap (then STAC_REL fade)
    STAC_MIN = 0.07                        # s, shortest staccato gate (a written 32nd still speaks)
    STAC_REL = 0.06                        # s, the tongue stops the air: fast, natural decay
    STAC_FILL = 0.65                       # sounding share of the written length (16th at 96 bpm -> ~100 ms)
    STEEP_D0, STEEP_D1, STEEP_DRIVE = 0.60, 1.0, 1.0        # ff brassiness ramp (dynamic d) and strength
    STEEP_LOW = 0.3                         # share of the nonlinear drive at A3 and below (full from F5 up)
    LIN_F, LIN_Q, LIN_DB, LIN_LOW_DB = 2800.0, 0.6, 9.0, 3.0  # linear part of the ff colour (peak EQ, +low reg.)
    STEEP_STAC = 0.5                        # staccato samples are already bright (tongued f/ff)
    STEEP_LOUD_DB = 2.0                     # loudness the full brightening may add on top of the level curve
    VEIL_D1 = 0.62                          # below this dynamic the tone is veiled
    MARC_STAC_DB = -1.0                     # marcato: staccato front relative to its calibrated level
    MARC_ACC_DB = 4.5                       # accent on top of the sustain, held MARC_HOLD, then decaying (MARC_TAU)
    MARC_TAU = 0.12
    MARC_HOLD = 0.06
    MARC_SUS_DB = -2.0                      # the marcato sustain sits a little under a plain sustain

    def __init__(self, players: str | int = "auto", brighten: bool = True, only_player: int | None = None,
                 ff_tilt_override: float | None = None, **options):
        """players: "auto" (a3 for a lone line, divided for chords) or 1/2/3 for every note.
        brighten / only_player / ff_tilt_override: measurement hooks for the tests and the calibration
        (ff colour off; render one player only; force the ff continuity shelf)."""
        super().__init__(**options)
        self.ff_tilt_override = ff_tilt_override
        self.players_mode = players
        self.brighten = brighten
        self.only_player = only_player
        cal = _calibration()
        lib = library(cal["library"])
        self.zones: dict[str, list[Zone]] = {}
        for fam, zs in cal["zones"].items():
            self.zones[fam] = [Zone(path=lib / z["file"], key=z["key"], lokey=z["lokey"], hikey=z["hikey"],
                                    root=z["root"], layer=z["layer"], rr=z["rr"], start=z["start"],
                                    gain_db=z["gain_db"], loop_a=z.get("loop_a", 0.0), loop_b=z.get("loop_b", 0.0),
                                    sus_end=z.get("sus_end", 0.0), track=tuple(z.get("track", ())),
                                    tilt_db=z.get("tilt_db", 0.0), c_t=z.get("c_t", 0.0),
                                    cmap=tuple(z.get("cmap", ())), ff_tilt_db=z.get("ff_tilt_db", 0.0),
                                    att_gain=tuple(z.get("att_gain", ())),
                                    track_long=tuple(z.get("track_long", ()))) for z in zs]
        self.cmap_g = np.asarray(cal.get("cmap_g", [0.0]))
        self._rr: dict = {}
        self._rr_base = 0

    # ---- dynamics -----------------------------------------------------------------------------------
    def level_db(self, d: np.ndarray) -> np.ndarray:
        return np.interp(d, self.LEVEL_D, self.LEVEL_DB)

    def steep_amount(self, d: np.ndarray) -> np.ndarray:
        x = np.clip((d - self.STEEP_D0) / (self.STEEP_D1 - self.STEEP_D0), 0.0, 1.0)
        return x * x * (3 - 2 * x)

    def firm_amount(self, d: np.ndarray) -> np.ndarray:
        x = np.clip((d - self.FIRM_D0) / (self.FIRM_D1 - self.FIRM_D0), 0.0, 1.0)
        return x * x * (3 - 2 * x)

    def veil_fc(self, d: np.ndarray, f0: float) -> np.ndarray:
        """Low-pass cutoff (Hz) for the soft colour: ~1.3 kHz at ppp, opening to bypass at mf."""
        x = np.clip(d / 0.55, 0.0, 1.0)
        fc = 1600.0 * (16000.0 / 1600.0) ** (x ** 1.4)
        return np.maximum(fc, 2.4 * f0)

    def attack_time(self, d: float) -> float:
        return float(np.interp(d, [0.08, 0.35, 0.62], [0.030, 0.012, 0.003]))

    def level_out(self, buf: np.ndarray, gate_s: int, skip: float) -> np.ndarray:
        """Remove LEVEL_STRENGTH of the slow (> 0.4 s) loudness drift of the recording after its attack,
        within +-LEVEL_MAX_DB; the attack and faster fluctuations stay as recorded."""
        p = _kpower(buf, 0.4)
        db = 10 * np.log10(p)
        a = int(max(0.0, 0.45 - skip) * SR)
        body = db[a:gate_s]
        if len(body) < int(0.3 * SR):
            return buf
        ref = float(np.median(body))
        corr = np.clip(self.LEVEL_STRENGTH * (ref - db), -self.LEVEL_MAX_DB, self.LEVEL_MAX_DB)
        corr[gate_s:] = corr[gate_s - 1]
        ramp = np.clip((np.arange(len(db)) - (a - int(0.25 * SR))) / (0.25 * SR), 0.0, 1.0)
        return buf * (10.0 ** (corr * ramp / 20.0))[:, None]

    def brighten_ff(self, buf: np.ndarray, am_s: np.ndarray, pitch: float, f0: float, cents_s: np.ndarray,
                    ff_tilt_db: float = 0.0) -> np.ndarray:
        """The ff colour: a linear 'brass band' lift (peak EQ around 2.8 kHz, blended in by the amount, a
        little more in the low register) and the nonlinear bore steepening (creates the harmonics a recording
        lacks; strongest high up where the samples have few harmonics, gentle low down where it would
        otherwise over-sharpen the already pulse-like waveform)."""
        g_db = self.LIN_DB + self.LIN_LOW_DB * float(np.clip((64 - pitch) / 10.0, 0.0, 1.0))
        lin = signal.sosfilt(biquad("peak", self.LIN_F, self.LIN_Q, g_db), buf, axis=0)
        buf = buf + am_s[:, None] * (lin - buf)
        w = float(np.clip((pitch - 57) / 20.0, 0.0, 1.0))
        drive = self.STEEP_DRIVE * (self.STEEP_LOW + (1 - self.STEEP_LOW) * w)
        period = SR / (f0 * 2.0 ** (cents_s / 1200.0))
        buf = steepen(buf, am_s, drive, f0, period=period)
        if ff_tilt_db:   # calibrated: keeps the ff brightness continuous from one recorded note to the next
            buf = svf_highshelf(buf, 2.5 * f0, np.minimum(am_s, 1.0) * ff_tilt_db)
        return buf

    # ---- zones --------------------------------------------------------------------------------------
    def groups(self, fam: str, pitch: float) -> list[list[Zone]]:
        """Zone groups (one per recorded pitch) ordered for players: [the SFZ zone for this key, then the
        nearest other recorded pitches]."""
        zs = self.zones[fam]
        keys = sorted({z.key for z in zs})
        own = [z.key for z in zs if z.lokey <= pitch <= z.hikey]
        k0 = own[0] if own else min(keys, key=lambda k: abs(k - pitch))
        rest = sorted([k for k in keys if k != k0], key=lambda k: (abs(k - pitch), k))
        return [[z for z in zs if z.key == k] for k in [k0] + rest]

    def player_group(self, fam: str, pitch: float, rank: int) -> tuple[list[Zone], int]:
        """Group for a player of a given rank (0 = own zone, 1/2 = neighbours within 5 semitones; a too
        distant neighbour falls back to the own zone). Returns (zones, rr_offset)."""
        gs = self.groups(fam, pitch)
        if rank == 0:
            return gs[0], 0
        if rank < len(gs) and abs(gs[rank][0].key - pitch) <= 5.0:
            return gs[rank], 0
        return gs[0], rank

    def pick_rr(self, zs: list[Zone], layer: float, key: tuple, rr_off: int, rng) -> Zone:
        pool = sorted([z for z in zs if abs(z.layer - layer) < 1e-6], key=lambda z: z.rr)
        if len(pool) == 1:
            return pool[0]
        i = self._rr.get(key)
        if i is None:   # start of the cycle: from the render seed, independent of what else was drawn
            i = (self._rr_base + zlib.crc32(repr(key).encode())) % len(pool)
        self._rr[key] = i + 1
        return pool[(i + rr_off) % len(pool)]

    @staticmethod
    def player_layer_weights(d: np.ndarray, levels: list[float], th: float, width: float = 0.06) -> list[np.ndarray]:
        """One recorded layer per player: between two layers the player switches from the lower to the upper
        one where the dynamic passes his threshold `th` (fraction of the way), with a short crossfade only
        while a crescendo crosses it. Mixing two takes of the same pitch would phase-cancel."""
        lv = np.asarray(levels)
        if len(lv) == 1:
            return [np.ones_like(d)]
        dc = np.clip(d, lv[0], lv[-1])
        idx = np.clip(np.searchsorted(lv, dc, side="right") - 1, 0, len(lv) - 2)
        frac = (dc - lv[idx]) / (lv[idx + 1] - lv[idx])
        x = np.clip((frac - th) / width + 0.5, 0.0, 1.0)
        x = x * x * (3 - 2 * x)
        up, lo = np.sin(x * np.pi / 2), np.cos(x * np.pi / 2)
        return [np.where(idx == j, lo, 0.0) + np.where(idx + 1 == j, up, 0.0) for j in range(len(lv))]

    @staticmethod
    def _loop_time(z: Zone, t_src: np.ndarray) -> np.ndarray:
        """Time in the original take (s from z.start) for a reading time in the loop-extended take."""
        a, b, xf = z.loop_a, z.loop_b, 0.25
        T = z.start + t_src
        if b <= a or T[-1] < b - xf:
            return t_src
        P = (b - a) - xf
        if P <= 0.1:
            return t_src
        Tm = np.where(T < b - xf, T, a + np.mod(T - (b - xf), P))
        return Tm - z.start

    def zone_positions(self, z: Zone, pitch: float, cents_s: np.ndarray, skip: float, fam: str) -> np.ndarray:
        """Source positions (samples) reading zone z for the note pitch along the cents path, with most of the
        recording's attack pitch scoop flattened (calibrated track)."""
        c = cents_s
        if z.track:
            trk = np.asarray(z.track)
            step0 = 2.0 ** ((pitch - z.root) / 12.0)
            t_src = skip + np.arange(len(c)) * step0 / SR
            tt = 0.0125 + 0.005 * np.arange(len(trk))
            corr = np.interp(t_src, tt, trk)
            if fam == "sus":
                w_att = np.clip((0.55 - t_src) / 0.2, 0.0, 1.0)
                corr = corr * self.FLAT_SUS * w_att
                if z.track_long:   # the rest of the note: the take's slow drift and wobble, mostly removed
                    tl = np.asarray(z.track_long)
                    t_o = self._loop_time(z, t_src)
                    corr = corr + self.FLAT_BODY * (1 - w_att) * np.interp(t_o, 0.02 + 0.02 * np.arange(len(tl)), tl)
            else:
                corr = corr * self.FLAT_STAC
            c = c - corr
        step = 2.0 ** ((pitch + c / 100.0 - z.root) / 12.0)
        return (z.start + skip) * SR + np.concatenate([[0.0], np.cumsum(step[:-1])])

    # ---- section logic ------------------------------------------------------------------------------
    @staticmethod
    def is_legato(e: NoteEvent) -> bool:
        return e.articulation == "legato" or bool(e.params.get("legato"))

    def link_legato(self, notes: list[NoteEvent]) -> list[int]:
        """pred[i] = index of the note a slurred note i connects to (-1 = none): a note that ended within
        40 ms of its start (same track if tracks are set), nearest in pitch, not already taken."""
        pred = [-1] * len(notes)
        taken = set()
        for i, e in enumerate(notes):
            if not self.is_legato(e) or e.articulation == "staccato":
                continue
            best, bd = -1, 1e9
            for j, f in enumerate(notes):
                if j == i or j in taken or f.start >= e.start or abs(f.end - e.start) >= 0.04:
                    continue
                if e.track and f.track and e.track != f.track:
                    continue
                if f.articulation == "staccato":
                    continue
                dist = abs(f.pitch - e.pitch)
                if dist < bd:
                    best, bd = j, dist
            if best >= 0:
                pred[i] = best
                taken.add(best)
        return pred

    def assign_players(self, notes: list[NoteEvent], pred: list[int]) -> list[list[int]]:
        """Which of the three players (0 = 1st trumpet) play each note."""
        out: list[list[int]] = []
        for i, e in enumerate(notes):
            forced = e.params.get("players", None if self.players_mode == "auto" else self.players_mode)
            if pred[i] >= 0 and forced is None:
                out.append(list(out[pred[i]]))
                continue
            if forced is not None:
                k = int(np.clip(int(forced), 1, 3))
                out.append([0, 1, 2][:k] if k > 1 else [0])
                continue
            t = e.start + 0.02
            conc = [j for j, f in enumerate(notes) if j == i or (f.start <= t and f.end > e.start + 0.045)]
            conc.sort(key=lambda j: (-notes[j].pitch, j))
            k, r = len(conc), conc.index(i)
            if k == 1:
                out.append([0, 1, 2])
            elif k == 2:
                out.append([0, 1] if r == 0 else [2])
            else:
                out.append([min(r, 2)])
        return out

    # ---- rendering ----------------------------------------------------------------------------------
    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        self._rr = {}
        self._rr_base = int(rng.integers(0, 1 << 16))
        pred = self.link_legato(notes)
        succ = [-1] * len(notes)
        for i, p in enumerate(pred):
            if p >= 0:
                succ[p] = i
        players = self.assign_players(notes, pred)
        # the three players' personalities (constant through the piece)
        pers = {
            "lag": [0.0, float(rng.uniform(0.003, 0.007)), float(rng.uniform(0.005, 0.010))],
            "cents": [0.0, float(rng.uniform(1.5, 3.0)), -float(rng.uniform(1.5, 3.0))],
            "db": [0.0, -float(rng.uniform(0.0, 0.8)), -float(rng.uniform(0.0, 0.8))],
            "pan": [0.0, -0.18, 0.18],
            "drift_hz": [float(rng.uniform(0.5, 0.9)) for _ in range(3)],
        }
        for i, e in enumerate(notes):
            ids = players[i]
            # per-note jitter, drawn in a fixed order for determinism
            jit = rng.uniform(-1.0, 1.0, size=(3, 3))
            seeds = rng.integers(0, 2 ** 31, size=3)
            for slot, pj in enumerate(ids):
                rank = slot if len(ids) == 3 else (pj if len(ids) == 2 else 0)
                if self.only_player is not None and pj != self.only_player:
                    continue
                buf, off = self.render_player(e, i, pj, rank, notes, pred, succ, pers, jit[pj], int(seeds[pj]), rng)
                mix_into(out, buf, off)
        return out

    def note_dynamic(self, e: NoteEvent, nb: int) -> np.ndarray:
        tb = np.arange(nb) * CTRL / SR
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            ex = np.interp(np.minimum(tb, e.duration), pts[:, 0], pts[:, 1])
        else:
            ex = np.ones(nb)
        return np.clip(float(e.velocity) / 127.0 * ex, 0.0, 1.0)

    def render_player(self, e, i, pj, rank, notes, pred, succ, pers, jit, seed, rng):
        art = e.articulation
        fam = "stac" if art == "staccato" else "sus"
        connected = pred[i] >= 0
        followed = succ[i] >= 0
        f0 = midi_to_hz(e.pitch)
        # timing: personal lag + jitter; a slurred note starts a little early so the junction is centred
        lag = pers["lag"][pj] + 0.0015 * jit[0]
        t_on = e.start + max(0.0, lag) - (self.LEG_EARLY if connected else 0.0)
        t_on = max(t_on, 0.0)
        # gate / length
        if fam == "stac":   # the written length shortens the tongued note (16ths stay crisp), never lengthens it
            gate = float(np.clip(self.STAC_FILL * e.duration, self.STAC_MIN, self.STAC_LEN))
            rel = self.STAC_REL
        else:
            gate = e.end - t_on + (self.LEG_OVERLAP if followed else 0.0)
            rel = self.LEG_REL if followed else self.REL
        gate = max(gate, 0.02)
        n_note = int(np.ceil((gate + rel) * SR))
        gate_s = int(round(gate * SR))
        nb = n_note // CTRL + 2
        tb = np.arange(nb) * CTRL / SR
        d = self.note_dynamic(e, nb)
        if fam == "stac":
            d = np.full(nb, d[0])
        # pitch path (cents re. the note): personal detune + jitter + slow drift + slur scoop + vibrato
        cents = np.full(nb, pers["cents"][pj] + 0.6 * jit[1] + float(e.params.get("detune", 0.0)))
        if fam == "sus":
            drift = smooth_noise(nb, pers["drift_hz"][pj] * CTRL, np.random.default_rng(seed), sr=SR)
            cents += 1.2 * drift
        if connected:
            iv = 100.0 * (e.pitch - notes[pred[i]].pitch)
            cents += -np.clip(0.3 * iv, -150, 150) * np.exp(-tb / 0.02)
        if followed:
            iv = 100.0 * (notes[succ[i]].pitch - e.pitch)
            t_bend = e.end - t_on - self.LEG_EARLY
            x = np.clip((tb - t_bend) / (self.LEG_EARLY + self.LEG_OVERLAP + self.LEG_REL), 0.0, 1.0)
            cents += np.clip(0.25 * iv, -150, 150) * x * x
        vib = float(e.params.get("vibrato", 0.0))
        if vib > 0 and fam == "sus":
            rate = 5.2 + 0.25 * (pj - 1)
            ramp = np.clip((tb - 0.35) / 0.4, 0.0, 1.0)
            cents += 14.0 * vib * ramp * np.sin(2 * np.pi * rate * tb + 1.7 * pj)
        cents_s = _interp_ctrl(cents, n_note)
        # source layers
        zs, rr_off = self.player_group(fam, e.pitch, rank)
        levels = sorted({z.layer for z in zs})
        weights = self.player_layer_weights(d, levels, self.LAYER_TH[pj])
        # brightness target along the dynamic: the layers' (continuity-corrected) centroids, interpolated
        ct_lv = [float(np.mean([z.c_t for z in zs if z.layer == lv])) for lv in levels]
        c_target = np.interp(np.clip(d, levels[0], levels[-1]), levels, ct_lv)
        skip = self.LEG_SKIP if connected else 0.0
        buf = np.zeros((n_note, 2), dtype=np.float64)
        for li, lv in enumerate(levels):
            w = weights[li]
            if w.max() < 1e-3:
                continue
            z = self.pick_rr(zs, lv, (fam, round(float(e.pitch), 2), lv, rank), rr_off, rng)
            pos = self.zone_positions(z, e.pitch, cents_s, skip, fam)
            need_s = (pos[-1] + 64) / SR
            x = load_sample(z.path)
            if fam == "sus" and need_s * SR > len(x):
                x = _extended(str(z.path), float(np.ceil(need_s + 0.5)), z.loop_a, z.loop_b)
            y = vread(x, pos).astype(np.float64)
            if z.cmap:   # morph this take towards the brightness the dynamic asks for (level kept)
                gdb = np.clip(np.interp(c_target, z.cmap, self.cmap_g), -self.MORPH_MAX_DB, self.MORPH_MAX_DB)
                if np.abs(gdb).max() > 0.05:
                    ysh = svf_highshelf(y, 2.5 * f0, _interp_ctrl(gdb, n_note))
                    y = ysh * np.clip(np.sqrt(_kpower(y) / _kpower(ysh)), 0.5, 2.0)[:, None]
            if fam == "sus" and z.att_gain:   # f..ff: a firm tongued attack instead of the take's slow bloom
                firm = self.firm_amount(d)
                if firm.max() > 1e-3:
                    ag = np.asarray(z.att_gain)
                    t_src = skip + tb * 2.0 ** ((e.pitch - z.root) / 12.0)
                    gdb = np.interp(t_src, 0.005 * np.arange(len(ag)), ag, right=0.0) * firm
                    y *= _interp_ctrl(10.0 ** (gdb / 20.0), n_note)[:, None]
            g = w * 10.0 ** (z.gain_db / 20.0)
            buf += y * _interp_ctrl(g, n_note)[:, None]
        # below the fundamental a trumpet radiates nothing: remove room rumble / handling noise there (it was
        # lifted with the quiet layers' gain), 4th-order high-pass tracking the note
        buf = signal.sosfilt(_hp_sos(round(min(self.HP_RATIO * f0, self.HP_MAX), -1)), buf, axis=0)
        # held notes: level out the recording's slow drift (players hold a written dynamic steady; expr shapes it)
        if fam == "sus" and gate > 0.8:
            buf = self.level_out(buf, gate_s, skip)
        # marcato: a tongued staccato front layered on the sustain + an accent envelope
        acc_db = np.zeros(nb)
        if art == "marcato":
            sz, _ = self.player_group("stac", e.pitch, rank)
            slev = sorted({z.layer for z in sz})
            sw = self.player_layer_weights(np.array([d[0]]), slev, self.LAYER_TH[pj])
            for li, lv in enumerate(slev):
                if sw[li][0] < 1e-3:
                    continue
                z = self.pick_rr(sz, lv, ("marc", round(float(e.pitch), 2), lv, rank), 0, rng)
                m = min(n_note, int(0.5 * SR))
                pos = self.zone_positions(z, e.pitch, cents_s[:m], 0.0, "stac")
                y = vread(load_sample(z.path), pos).astype(np.float64)
                y *= release_curve(m, 3.0)[:, None] ** 0.5
                buf[:m] += y * (sw[li][0] * 10.0 ** ((z.gain_db + self.MARC_STAC_DB) / 20.0))
            acc_db = self.MARC_ACC_DB * np.exp(-np.maximum(tb - self.MARC_HOLD, 0.0) / self.MARC_TAU) + self.MARC_SUS_DB
        # dynamic colour: veil below mf, bore steepening above
        d_s = _interp_ctrl(d, n_note)
        if fam == "sus" and d.min() < self.VEIL_D1:
            veiled = svf_lowpass(buf, self.veil_fc(d_s, f0))
            mixw = np.clip((self.VEIL_D1 + 0.04 - d_s) / 0.08, 0.0, 1.0)[:, None]
            buf = buf * (1 - mixw) + veiled * mixw
        am = self.steep_amount(d) * (self.STEEP_STAC if fam == "stac" else 1.0)
        if art == "marcato":
            am = np.clip(am + 0.35 * np.exp(-tb / 0.12) * (d > 0.5), 0.0, 1.2)
        if am.max() > 1e-3 and self.brighten:
            am_s = _interp_ctrl(am, n_note)
            p_dry = _kpower(buf)
            fft = zs[0].ff_tilt_db if self.ff_tilt_override is None else self.ff_tilt_override
            buf = self.brighten_ff(buf, am_s, e.pitch, f0, cents_s, fft)
            # the brightening changes the timbre; the level plan stays the level curve's (+ a small bite)
            comp = np.clip(np.sqrt(p_dry / _kpower(buf)), 0.25, 1.0) * 10.0 ** (self.STEEP_LOUD_DB * am_s / 20.0)
            buf *= comp[:, None]
        # level: dynamic curve + articulation + player share + personal offset + jitter + breath wander
        lvl = self.level_db(d) + self.ART_DB[fam] + PLAYER_DB + pers["db"][pj] + 0.4 * jit[2] + acc_db
        if fam == "sus":
            lvl = lvl + self.BREATH_DB * smooth_noise(nb, 0.35 * CTRL, np.random.default_rng(seed + 1), sr=SR)
        buf *= _interp_ctrl(10.0 ** (lvl / 20.0), n_note)[:, None]
        # envelope
        env = np.ones(n_note)
        att = self.LEG_FADE if connected else self.attack_time(float(d[0]))
        a = min(n_note, max(1, int(att * SR)))
        env[:a] = raised_cosine(a, True)
        r = n_note - gate_s
        if r > 0:
            env[gate_s:] *= release_curve(r, self.REL_SHAPE if not followed else 3.0)
        buf *= env[:, None]
        # seat in the section
        pan = pers["pan"][pj]
        if pan:
            th = (pan + 1.0) * np.pi / 4.0
            buf[:, 0] *= np.cos(th) * np.sqrt(2.0)
            buf[:, 1] *= np.sin(th) * np.sqrt(2.0)
        return buf, int(round(t_on * SR))


INSTRUMENTS = {"trumpets": lambda **kw: Trumpets(**kw)}

# one player per note: trumpet_solo and trumpet_muted (trumpets_solo.py, engine trumpets_voice.py). The section
# above shares no code and no data with them
from trumpets_solo import INSTRUMENTS as _ONE_PLAYER  # noqa: E402

INSTRUMENTS.update(_ONE_PLAYER)
