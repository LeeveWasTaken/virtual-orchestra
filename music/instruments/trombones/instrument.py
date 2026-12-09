"""Trombones a3 (two tenors + bass trombone) for the GRAVELUCK orchestra.

Samples: VSCO 2 CE (CC0) - Brass/OldTrombone/{Sustain,Short} (main: 5 + 3 dynamic layers, 24-bit) and
Brass/Tenor Trombone/{sus,stac} (pedal register Bb1..C#2). Everything else is our own code: calibrated
tuning/loudness per sample (calibration.json), velocity -> timbre by harmonic-envelope EQ toward the
neighbouring recorded layer (steady notes) or phase-aligned layer morphing (moving dynamics), a bounded
nonlinear-steepening warp plus a harmonic-only 2.5-9 kHz gain for ff (fitted per register to the same
horn's real ff spectrum), loudness-neutral timbre, phase-coherent de-trended loops, trombone legato,
tongued marcato, a phase rotator for headroom and a three-player section model (voice allocation,
per-player intonation/timing/colour, a2/a3 unisons). See README.md.

Articulations: sustain, legato, marcato, staccato.
params: players (1..3, default 1: one player per note; 2/3 = a2/a3 unison, counts against polyphony),
        player (0 = 1st tenor, 1 = 2nd tenor, 2 = bass trombone; default: allocated by register/chord rank),
        legato (bool, same as articulation "legato"), detune (cents).
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(HERE.parents[1]))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
from core.dsp import mix_into, raised_cosine, release_curve, smooth_noise  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.instrument import Instrument  # noqa: E402
from core.paths import library  # noqa: E402
from core.resample import resample  # noqa: E402
from core.samples import load_sample  # noqa: E402
from core.theory import midi_to_hz  # noqa: E402

from trombones_dsp import (apply_fir, brass_band, envelope_eq, extend_loop, loudness_match, low_shelf,  # noqa: E402
                           phase_rotate, smoothstep, steepen, tilt_shelf)

CTRL = 64
CAL = json.loads((HERE / "calibration.json").read_text(encoding="utf-8"))

# ------------------------------------------------------------------------------------------ tuning knobs
REF_SAMPLE_LUFS = -20.0           # every sample is trimmed to this loudness before the dynamic level curve
D_REF = 96.0 / 127.0              # the contract's reference velocity sits at 0 dB of the level curve
LEVEL_DB_PER_DECADE = 36.0        # level(d) = 36 log10(d / D_REF) below the reference velocity ...
LEVEL_TOP_DB_PER_DECADE = 30.0    # ... and flatter above it (vel 127 = +3.7 dB): ff grows in brightness more
                                  # than in level; the timbre chain itself is loudness-neutral
TILT_DB_PER_D = 28.0              # high-shelf dB per unit of dynamic away from the playing layer
TILT_SHIFT_DB_PER_ST = -0.8       # shelf trim per semitone of upward transposition beyond +2 (bell cutoff)
SOFT_DARK_FROM = 0.50             # below this dynamic the tone darkens further (pp chorale: few harmonics) ...
SOFT_DARK_DB_PER_D = 16.0         # ... by this many dB of high shelf per unit of dynamic
STEEP_KAPPA_MAX = 2.0             # steepening (bore shock) strength limit; capped at shock formation anyway
BRASS_DB_MAX = 18.0               # limit of the fitted 2.5..9 kHz HARMONIC gain (v1: 15 dB on the whole band)
STEEP_FROM = 0.74                 # steepening starts above this dynamic (just above mf/f)
XFADE_HALF = 0.03                 # half-width (in d) of the morph zone between two layers (moving dynamics)
LAYER_SWITCH = 0.40               # steady notes: use the upper (brighter) layer from 40 % of the way up,
                                  # EQ'd toward its neighbour (cutting a bright recording beats lifting a dark one)
LAYER_SWITCH_SHORT = 0.15         # one-shots: the ff tongued short is 35-45 dB brighter above 3 kHz than the mf
                                  # one, whose HF is noise: only an early switch + cut closes that seam
REF_AMP = 0.075                   # amplitude scale of a REF_SAMPLE_LUFS sample (normalises the steepener)

# layer positions in the dynamic d = velocity/127 * expr (where each recording sits)
LAYER_POS = {
    "osus": {1: 0.20, 2: 0.36, 3: 0.52, 4: 0.70, 5: 0.90},
    "tsus": {1: 0.22, 2: 0.55, 3: 0.85},
    "oshort": {1: 0.28, 2: 0.52, 3: 0.86},
    "tstac": {1: 0.20, 2: 0.42, 3: 0.62, 4: 0.86},
}

# marcato (^): bright hard attack relaxing into a softer body
MARC_PEAK_ADD = 0.15              # timbre dynamic added at the attack
MARC_BODY_D = 0.92                # timbre dynamic of the body (x the written dynamic)
MARC_TAU = 0.12                   # s, timbre relaxation
MARC_BODY_DB = 1.5                # level drop from attack to body
MARC_TAU_LEVEL = 0.15             # s
MARC_SHORT_DB = -3.0              # the tongued attack: the same horn's short note, this loud vs the sustain ...
MARC_SHORT_FF_CUT = 4.0           # ... minus this much at ff (an ff body is already near attack level) ...
MARC_SHORT_HOLD = 0.06            # ... held this long (s) ...
MARC_SHORT_FADE = 0.16            # ... then faded out over this long (s) into the sustain

# three players: 1st tenor, 2nd tenor, bass trombone
PLAYER_CENTS = (1.2, -1.8, 0.8)
PLAYER_DELAY_MS = (0.0, 9.0, 4.0)
PLAYER_GAIN_DB = (0.0, -0.4, 0.3)
PLAYER_PAN = (-0.10, 0.04, 0.14)    # tiny balance offsets inside the section's own image


@dataclass
class TZone:
    path: Path
    set: str
    root: float          # measured sounding pitch (MIDI)
    layer: float         # dynamic position 0..1
    layer_idx: int
    nominal: int         # the recording's note (calibration key)
    rr: int
    gain_db: float       # trim to REF_SAMPLE_LUFS
    start: float         # s: leading silence skipped (+ inter-layer phase alignment)
    attack: float        # s: onset -> steady
    loop_a: int = 0
    loop_b: int = 0
    loop_xf: int = 0
    loop_trend: float = 0.0  # dB/s level trend across the loop (de-trended when repeating)
    end: float = 0.0     # s: natural end of the recording (one-shots)


def _zones(set_key: str) -> list[TZone]:
    lib = library("vsco2ce")
    out = []
    for r in CAL[set_key]:
        if r.get("exclude"):
            continue
        out.append(TZone(path=lib / r["file"], set=set_key, root=float(r["root"]),
                         layer=LAYER_POS[set_key][r["layer_idx"]], layer_idx=r["layer_idx"], nominal=int(r["nominal"]), rr=r["rr"],
                         gain_db=REF_SAMPLE_LUFS - float(r["loud"]), start=float(r["start"]),
                         attack=float(r["attack"]), loop_a=int(r.get("loop_a", 0)), loop_b=int(r.get("loop_b", 0)),
                         loop_xf=int(r.get("loop_xf", 0)), loop_trend=float(r.get("loop_trend_db_s", 0.0)),
                         end=float(r["end"])))
    return out


def _build_map(main: list[TZone], low: list[TZone], lo: int, hi: int, split: int, prefer_down: bool = True) -> dict:
    """pitch -> [(layer_pos, [zones of that layer and root (round robins)])], choosing for every layer the
    nearest recorded root (ties: shift down, which keeps brass natural). Pitches below `split` use `low`."""
    table = {}
    for p in range(lo, hi + 1):
        src = low if p < split else main
        layers: dict[int, list[TZone]] = {}
        for z in src:
            layers.setdefault(z.layer_idx, []).append(z)
        entry = []
        for li, zs in sorted(layers.items()):
            roots = sorted({round(z.root) for z in zs})
            best = min(roots, key=lambda r: (abs(r - p), (r < p) if prefer_down else (r > p)))
            pool = sorted([z for z in zs if round(z.root) == best], key=lambda z: z.rr)
            alt_roots = sorted([r for r in roots if r != best], key=lambda r: abs(r - p))
            alt = [z for z in zs if alt_roots and round(z.root) == alt_roots[0] and abs(alt_roots[0] - p) <= 3]
            entry.append((pool[0].layer, pool, sorted(alt, key=lambda z: z.rr)))
        entry.sort(key=lambda t: t[0])
        table[p] = entry
    return table


@dataclass
class _Voice:
    e: NoteEvent
    player: int
    connected: bool = False      # legato: slurred from a previous note of this player
    slur_out: bool = False       # legato: the next note of this player slurs out of this one
    unison_rank: int = 0         # 0 = main player of the note; 1, 2 = extra players of an a2/a3 unison


class Trombones(Instrument):
    id = "trombones"
    name = "Trombones a3 (2 tenor + bass)"
    family = "brass"
    ranges = {"sustain": (34, 74), "legato": (34, 74), "marcato": (34, 74), "staccato": (34, 70)}
    max_polyphony = 3
    tail = 1.0
    unpitched = False

    REL = {"sustain": 0.30, "legato": 0.30, "marcato": 0.28, "staccato": 0.12}

    def __init__(self, **options):
        super().__init__(**options)
        osus, tsus = _zones("osus"), _zones("tsus")
        oshort, tstac = _zones("oshort"), _zones("tstac")
        self.sus_map = _build_map(osus, tsus, 34, 74, split=38)
        # pedal staccato (Bb1..C#2) only from the tenor's A#0 recordings; its other stac notes drift 20-90 cents
        self.short_map = _build_map(oshort, [z for z in tstac if round(z.root) == 34], 34, 70, split=38)
        self.art_gain = CAL.get("levels", {}).get("art_gain_db", {})
        self.pitch_gain = CAL.get("levels", {}).get("pitch_gain_db", {})
        self._steep_override = None

    # ---- validation: a2/a3 unisons use several players ------------------------------------------
    @staticmethod
    def players_of(e: NoteEvent) -> int:
        p = e.params.get("players")
        if p is None:
            p = 3 if e.params.get("a3") else (2 if e.params.get("a2") else 1)
        return int(p)

    def problems(self, notes):
        out = [m for m in super().problems(notes) if "simultaneous notes" not in m]
        for e in notes:
            k = self.players_of(e)
            if not 1 <= k <= 3:
                out.append(f"{self.id}: params.players={k} (1..3) at t={e.start:.2f}")
        pts = sorted([(e.start, self.players_of(e)) for e in notes] + [(e.end - 1e-4, -self.players_of(e)) for e in notes],
                     key=lambda p: (p[0], p[1]))
        cur = peak = 0
        at = 0.0
        for t, d in pts:
            cur += d
            if cur > peak:
                peak, at = cur, t
        if peak > self.max_polyphony:
            out.append(f"{self.id}: {peak} players needed at t={at:.2f} (max {self.max_polyphony}: 2 tenors + bass)")
        return out

    # ---- voice allocation --------------------------------------------------------------------------
    def _allocate(self, notes: list[NoteEvent]) -> list[_Voice]:
        voices: list[_Voice] = []
        busy_until = [-1.0, -1.0, -1.0]
        last_voice: list[_Voice | None] = [None, None, None]
        claimed: set[int] = set()
        for e in notes:
            k = self.players_of(e)
            legato = e.articulation == "legato" or bool(e.params.get("legato"))
            # slur source: a note of some player ending within 40 ms of this start (nearest pitch, same track)
            src = None
            if legato and k == 1:
                cands = [i for i, v in enumerate(last_voice) if v is not None and v.unison_rank == 0
                         and abs(v.e.end - e.start) < 0.04 and id(v) not in claimed
                         and (not e.track or not v.e.track or v.e.track == e.track)]
                if cands:
                    src = min(cands, key=lambda i: abs(last_voice[i].e.pitch - e.pitch))
            if "player" in e.params and k == 1:
                order = [int(e.params["player"]) % 3]
            elif src is not None:
                order = [src]
            else:
                # chord rank among the notes sounding at this start: top = 1st tenor, bottom = bass trombone
                sim = sorted({n.pitch for n in notes if n.start <= e.start + 1e-3 and n.end > e.start + 1e-3} | {e.pitch},
                             reverse=True)
                rank = sim.index(e.pitch)
                if len(sim) == 1:
                    pref = 2 if e.pitch < 46 else 0
                elif rank == len(sim) - 1:
                    pref = 2 if (len(sim) >= 3 or e.pitch < 53) else 1
                else:
                    pref = rank
                order = [pref] + [i for i in (0, 1, 2) if i != pref]
            free = [i for i in order if busy_until[i] <= e.start + 0.04]
            if k == 1:
                chosen = [(free or order)[0]]
            else:   # a2/a3 unison: free players first (in seat order)
                chosen = ([i for i in (0, 1, 2) if i in free] + [i for i in (0, 1, 2) if i not in free])[:k]
            for rank_u, pl in enumerate(chosen):
                v = _Voice(e=e, player=pl, unison_rank=rank_u)
                # slur from this player's previous note: the chosen source of a solo line, or - in a unison
                # line - every player's own previous note that ends where this one starts
                prev = last_voice[pl]
                slur = (src is not None and pl == src and rank_u == 0) or (
                    legato and k > 1 and prev is not None and abs(prev.e.end - e.start) < 0.04 and id(prev) not in claimed)
                if slur:
                    v.connected = True
                    prev.slur_out = True
                    claimed.add(id(prev))
                voices.append(v)
                busy_until[pl] = e.end
                last_voice[pl] = v
        return voices

    # ---- dynamics ------------------------------------------------------------------------------------
    @staticmethod
    def level_db(d: np.ndarray) -> np.ndarray:
        r = np.log10(np.maximum(d, 0.03) / D_REF)
        return np.where(r < 0, LEVEL_DB_PER_DECADE * r, LEVEL_TOP_DB_PER_DECADE * r)

    def ff_params(self, pitch: float) -> tuple[float, float]:
        """(steepening kappa, 2.5..9 kHz gain dB) at vel 127 for this pitch, fitted per register so that a
        sustained ff note matches the measured ff spectrum of the same horn (calibration.json "steep");
        held flat outside the fitted roots."""
        if self._steep_override is not None:
            return self._steep_override
        st = CAL.get("steep", {})
        ka, bd = st.get("kappa_by_root", {}), st.get("brass_db_by_root", {})
        if not ka:
            return STEEP_KAPPA_MAX, 0.0
        ks = sorted(float(k) for k in ka)
        k = float(np.interp(pitch, ks, [ka[str(int(r))] for r in ks]))
        b = float(np.interp(pitch, ks, [bd[str(int(r))] for r in ks]))
        return k, b

    @staticmethod
    def layer_weights(d: np.ndarray, pos: list[float]) -> np.ndarray:
        """(n_layers, n_ctrl) amplitude weights: one layer except inside a narrow morph zone around the
        midpoint between two layers (coherent, phase-aligned crossfade with equal gain)."""
        k = len(pos)
        w = np.zeros((k, len(d)))
        if k == 1:
            w[0] = 1.0
            return w
        P = np.asarray(pos)
        dc = np.clip(d, P[0], P[-1])
        idx = np.clip(np.searchsorted(P, dc, side="right") - 1, 0, k - 2)
        mid = 0.5 * (P[idx] + P[idx + 1])
        hi = smoothstep((dc - (mid - XFADE_HALF)) / (2 * XFADE_HALF))
        for j in range(k):
            w[j] = np.where(idx == j, 1.0 - hi, 0.0) + np.where(idx + 1 == j, hi, 0.0)
        return w

    @staticmethod
    def static_layer(d0: float, pos: list[float], switch: float = LAYER_SWITCH) -> tuple[int, tuple[int, float] | None]:
        """Layer a steady note plays, and (neighbour layer, fraction of the way toward it) for the
        spectral-envelope EQ. Between two layers the upper one takes over at LAYER_SWITCH."""
        P = np.asarray(pos)
        if len(P) == 1 or d0 <= P[0]:
            return 0, None
        if d0 >= P[-1]:
            return len(P) - 1, None
        k = int(np.searchsorted(P, d0, side="right") - 1)
        f = (d0 - P[k]) / (P[k + 1] - P[k])
        if f > switch:
            return k + 1, (k, 1.0 - f)
        return k, (k + 1, f)

    # ---- audio ---------------------------------------------------------------------------------------
    @staticmethod
    def play(z: TZone, pitch: float, n_out: int, skip: float, cents: float, one_shot: bool) -> np.ndarray:
        x = load_sample(z.path)
        step = 2.0 ** ((pitch - z.root + cents / 100.0) / 12.0)
        start = (z.start + skip) * SR
        need = int(start + n_out * step) + 64
        if need > len(x):
            if one_shot or z.loop_b <= z.loop_a:
                x = np.concatenate([x, np.zeros((need - len(x), 2), dtype=np.float32)])
            else:
                x = extend_loop(x, need, z.loop_a, z.loop_b, z.loop_xf, z.loop_trend)
        return resample(x, step, out_len=n_out, start=start)

    def _pick(self, pool: list[TZone], alt: list[TZone], key, unison_rank: int, rng) -> TZone:
        i = self._rr.get(key)
        if i is None:
            i = int(rng.integers(0, 1 << 16))
        if unison_rank == 0:
            self._rr[key] = i + 1
        j = i + unison_rank
        if unison_rank > 0 and len(pool) <= unison_rank and alt:
            return alt[(j) % len(alt)]
        return pool[j % len(pool)]

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        self._rr = {}
        voices = self._allocate(notes)
        for v in voices:
            buf, s0 = self._render_voice(v, rng)
            mix_into(out, buf, s0)
        # phase rotator (allpass dispersion): same magnitude spectrum, 5-7 dB lower crest factor on the
        # pulse-like low ff notes (the headroom the contract asks for without limiting)
        return phase_rotate(out)

    @staticmethod
    def _dyn_curve(e: NoteEvent, nb: int) -> np.ndarray:
        tb = np.arange(nb) * CTRL / SR
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            ex = np.interp(np.minimum(tb, e.duration), pts[:, 0], pts[:, 1])
        else:
            ex = np.ones(nb)
        return np.clip(float(e.velocity) / 127.0 * ex, 0.0, 1.0)

    def _marcato_attack(self, e: NoteEvent, p_int: int, d: np.ndarray, n_note: int, cents: float,
                        unison_rank: int, rng) -> np.ndarray:
        """The tongue of a marcato: the same horn's short note at the accent dynamic (sharp 20-60 ms attack,
        bright), held MARC_SHORT_HOLD and faded out over MARC_SHORT_FADE while the sustain takes over."""
        table = self.short_map[min(p_int, max(self.short_map))]
        pos = np.asarray([t[0] for t in table])
        li = int(np.argmin(np.abs(pos - d[0])))
        lp, pool, alt = table[li]
        z = self._pick(pool, alt, (p_int, li, True), unison_rank, rng)
        n = min(n_note, int((MARC_SHORT_HOLD + MARC_SHORT_FADE) * SR) + 8)
        y = self.play(z, e.pitch, n, 0.0, cents, True).astype(np.float64)
        y = tilt_shelf(y, np.full(n, np.clip(TILT_DB_PER_D * (d[0] - lp), -12.0, 6.0)))
        h = int(MARC_SHORT_HOLD * SR)
        env = np.zeros(n)
        env[:h] = 1.0
        f = n - h
        if f > 0:
            env[h:] = raised_cosine(f, False)
        out = np.zeros((n_note, 2))
        acc_db = MARC_SHORT_DB - MARC_SHORT_FF_CUT * float(smoothstep((e.velocity / 127.0 - STEEP_FROM) / (1.0 - STEEP_FROM)))
        out[:n] = y * (env * 10.0 ** ((z.gain_db + acc_db) / 20.0))[:, None]
        return out

    def _render_voice(self, v: _Voice, rng) -> tuple[np.ndarray, int]:
        e = v.e
        art = e.articulation
        if art == "legato" and not v.connected:
            art_r = "sustain"
        else:
            art_r = art
        short = art == "staccato"
        marcato = art == "marcato"
        p_int = int(round(e.pitch))
        table = (self.short_map if short else self.sus_map)[p_int]
        pos = [t[0] for t in table]
        # timing and gate
        if short:
            gate = float(np.clip(e.duration, 0.16, 0.6))
        elif v.slur_out:
            gate = e.duration + 0.012
        else:
            gate = e.duration
        rel = self.REL[art]
        if v.slur_out and not short:
            rel = 0.05
        n_note = int(np.ceil((gate + rel) * SR))
        gate_s = int(round(gate * SR))
        nb = n_note // CTRL + 2
        tb = np.arange(nb) * CTRL / SR
        d = self._dyn_curve(e, nb)
        d_lev = d
        acc_db = np.zeros(nb)
        if marcato:
            # accent: the attack is played as if MARC_PEAK_ADD louder (brighter layer, steepening) and
            # relaxes into a body played slightly softer; the level starts at the sustain level for this
            # velocity and settles MARC_BODY_DB lower (a hard tongue, not just a louder note)
            body = d * MARC_BODY_D
            peak = np.minimum(1.0, d + MARC_PEAK_ADD)
            d = body + (peak - body) * np.exp(-tb / MARC_TAU)
            acc_db = -MARC_BODY_DB * (1.0 - np.exp(-tb / MARC_TAU_LEVEL))
        eq_to = None
        if short or np.ptp(d) < 1e-6:
            # a steady dynamic (and every one-shot) plays ONE recording, EQ'd toward its neighbour layer
            # (below). Mixing two recordings on a held note phases as their pitch-flattened waveforms drift;
            # mixing two short notes smears the pitch (measured: up to 19 cents, each alone <= 3).
            # Layer morphing is for dynamics that move (expr, marcato).
            li, eq_to = self.static_layer(float(d[0]), pos, LAYER_SWITCH_SHORT if short else LAYER_SWITCH)
            W = np.zeros((len(pos), nb))
            W[li] = 1.0
        else:
            W = self.layer_weights(d, pos)
        # detune: player intonation + a little per-note scatter
        cents = PLAYER_CENTS[v.player] + float(rng.uniform(-0.8, 0.8)) + float(e.params.get("detune", 0.0))
        # legato entry skips the recorded attack (all layers by the same amount: keeps them phase-aligned)
        used = [li for li in range(len(pos)) if W[li].max() > 1e-3]
        if v.connected:
            skip = float(np.clip(max(table[li][1][0].attack for li in used) + 0.06, 0.10, 0.35))
        else:
            skip = 0.0
        buf = np.zeros((n_note, 2))
        shift_eff = np.zeros(nb)
        tt = np.arange(n_note)
        for li in used:
            lp, pool, alt = table[li]
            z = self._pick(pool, alt, (p_int, li, art_r == "staccato"), v.unison_rank, rng)
            self._last_zone = z
            y = self.play(z, e.pitch, n_note, skip, cents, short)
            g = W[li] * 10.0 ** (z.gain_db / 20.0)
            buf += y * np.interp(tt, tb * SR, g)[:, None]
            shift_eff += W[li] * (e.pitch - z.root)
        # timbre between layers: a steady note plays its nearest recording through an EQ that moves its
        # long-term spectrum toward the neighbouring layer by the fraction of the way the dynamic is
        # (measured 1/3-octave envelopes, calibration "env"); moving dynamics morph recordings instead.
        # Beyond the outer layers, a shelf keeps tracking the dynamic; transposition up is trimmed (bell
        # cutoff) and pp is darkened further; then steepening for f..ff
        P = np.asarray(pos)
        static = len(used) == 1 and (short or np.ptp(d) < 1e-6)
        dry = buf
        if static:
            if eq_to is not None:
                nb_i, frac = eq_to
                env = CAL.get("env", {})
                sets = env.get("sets", {})
                za, zb = self._last_zone, table[nb_i][1][0]
                try:
                    ea = sets[za.set][str(za.nominal)][str(za.layer_idx)]
                    eb = sets[zb.set][str(zb.nominal)][str(zb.layer_idx)]
                    f0n = midi_to_hz(e.pitch + cents / 100.0)
                    buf = apply_fir(buf, envelope_eq(f0n, ea, eb, frac, cut_db=36.0 if short else 24.0))
                except KeyError:
                    pass
            pos_eff = np.clip(d, P[0], P[-1])
        else:
            pos_eff = (W * P[:, None]).sum(axis=0)
        tilt = (TILT_DB_PER_D * (d - pos_eff) + TILT_SHIFT_DB_PER_ST * np.maximum(0.0, shift_eff - 2.0)
                - SOFT_DARK_DB_PER_D * np.maximum(0.0, SOFT_DARK_FROM - d))
        tilt = np.clip(tilt, -12.0, 6.0)
        buf = tilt_shelf(buf, np.interp(tt, tb * SR, tilt))
        ff = smoothstep((d - STEEP_FROM) / (1.0 - STEEP_FROM))
        if not short and ff.max() > 1e-3:
            kap, bdb = self.ff_params(e.pitch)
            buf = steepen(buf, np.interp(tt, tb * SR, kap * ff), REF_AMP)
            buf = brass_band(buf, np.interp(tt, tb * SR, bdb * ff), midi_to_hz(e.pitch + cents / 100.0))
        buf = loudness_match(buf, dry)
        if marcato:
            buf = buf + self._marcato_attack(e, p_int, d, n_note, cents, v.unison_rank, rng)
        if v.player == 2:
            buf = low_shelf(buf, 180.0, 2.0)
        # level: dynamic curve + calibration + player + slow breath variation (+-0.3 dB)
        lev = (self.level_db(d_lev) + acc_db + self.art_gain.get(art_r if art_r != "legato" else "sustain", 0.0)
               + self.pitch_gain.get("staccato" if short else "sustain", {}).get(str(p_int), 0.0) + PLAYER_GAIN_DB[v.player])
        if v.unison_rank > 0:
            lev = lev - 0.8
        amp = 10.0 ** (lev / 20.0)
        if not short and n_note > SR // 2:
            amp = amp * (1.0 + 0.035 * smooth_noise(nb, 0.7 * CTRL, rng, sr=SR))
        env = np.interp(tt, tb * SR, amp)
        # envelope: onset fade (legato: soft-tongue crossfade), release after the gate
        att = 0.035 if v.connected else 0.003
        a = max(1, int(att * SR))
        env[:a] *= raised_cosine(a, True)
        r = n_note - gate_s
        if r > 0:
            env[gate_s:] *= release_curve(r, 5.0 if not v.slur_out else 3.0)
        buf *= env[:, None]
        # placement inside the section image
        pan = PLAYER_PAN[v.player]
        buf[:, 0] *= np.sqrt(1.0 - pan)
        buf[:, 1] *= np.sqrt(1.0 + pan)
        delay = 0.0
        if v.player != 0 or v.unison_rank > 0:
            delay = PLAYER_DELAY_MS[v.player] * (1 + v.unison_rank * 0.6) + float(rng.uniform(0.0, 4.0))
        if v.connected:
            delay = 0.0
        s0 = int(round((e.start + delay / 1000.0) * SR))
        return buf, s0


INSTRUMENTS = {"trombones": lambda **kw: Trombones(**kw)}

# one player each: trombone_alto, trombone_tenor, trombone_bass (trombones_solo.py; `trombones` above is unchanged)
from trombones_solo import solo_factories  # noqa: E402

INSTRUMENTS.update(solo_factories(sys.modules[__name__]))
