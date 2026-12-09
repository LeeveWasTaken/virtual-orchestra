"""Solo violin: one player, close (VSCO 2 CE "Solo Violin", calibrated).

    from core.registry import create
    vln = create("violin_solo")
    audio = vln.render(notes, seed=0)          # (n, 2) float32, dry

Articulations: sustain, legato, marcato, tremolo (bowed lines: chained, shaped, released), staccato (the
spiccato recordings) and pizzicato (one-shots). One take sounds at a time: the soft or the loud recording of
a note is chosen by the note's loudest dynamic and everything in between is level, a shelf above the 8th
harmonic and the vibrato depth; two takes of one player are never blended (that would be two violins).
README.md has the ranges, params, measurements and what could not be judged.
"""
from __future__ import annotations

import itertools
import sys
import zlib
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if str(HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(HERE.parents[1]))

from core import SR  # noqa: E402
from core.dsp import mix_into  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.instrument import Instrument  # noqa: E402
import solo_violin_takes as T  # noqa: E402
from solo_violin_engine import (CTRL, limit, positions, raised, release_shape, shelf, smoothstep,  # noqa: E402
                                vresample)
from solo_violin_takes import D_F, D_P, D_REF, D_SWITCH  # noqa: E402

# ---------------------------------------------------------------------------------------------- the knobs
GAMMA_LO, GAMMA_HI = 1.8, 2.0                 # loudness law: level = 20 g log10(d / D_REF) dB (below / above)
REF_LUFS = -24.0                              # every prepared take is brought to this loudness first
ART_DB = {"sus": 4.0, "trem": 4.0, "spic": 1.5, "pizz": 1.0}   # then to the target of its articulation
FAMILY = {"sustain": "sus", "legato": "sus", "marcato": "sus", "tremolo": "trem",
          "staccato": "spic", "pizzicato": "pizz"}
BOWED = ("sus", "trem")
RELEASE = {"sus": 0.18, "trem": 0.14}         # s, after note-off (the bow leaves the string)
SHORT_MAX = {"spic": 1.0, "pizz": 1.6}        # s, longest ring of a one-shot before its fade
SHORT_FADE = {"spic": 0.20, "pizz": 0.30}
PEAK_CEILING_DB = -3.5                        # a single one-shot never peaks above this (dBFS)
LIMIT_DB = -1.5                               # safety limiter on the sum (idle for one note and for double stops)
RR_MAX = 3.5                                  # semitones: the other recording used when a note is repeated
REPEAT_WINDOW = 0.6                           # s: a note is "repeated" when the same pitch ended this recently
LEGATO_WINDOW = 0.04                          # CONTRACT: start within 40 ms of the previous note's end
PORTA_MAX = 1.0                               # semitones the new note slides in from, at params.portamento 0.35
PORTA_OUT = 0.5                               # the old note bends half as far
DOUBLE_STOP_DB = -1.5                         # each note of a double stop (the bow's force is shared)
SHELF_MIN, SHELF_MAX = -14.0, 10.0            # dB, limits of the dynamic shelf
KV_MAX = 1.8                                  # the recorded vibrato is never widened by more than this
OPEN_STRINGS = (55, 62, 69, 76)
TOP_KEY = 96                                  # the highest recorded pitch (C7); above it the C7 takes are stretched
MARCATO_DB = (4.5, 2.5)                       # accent above the sustain level at d <= D_REF / at d = 1
MARCATO_BODY_DB = -1.0                        # the body after the accent


def _crc(*parts) -> int:
    return zlib.crc32("|".join(str(p) for p in parts).encode())


def level_db(d) -> np.ndarray:
    """Dynamic 0..1 -> level in dB against velocity 96 (the loudness law, README)."""
    r = np.maximum(np.asarray(d, dtype=float), 1e-4) / D_REF
    return 20.0 * np.where(r <= 1.0, GAMMA_LO, GAMMA_HI) * np.log10(r)


def shelf_comp_db(g_db, k_hi: float) -> np.ndarray:
    """Loudness the shelf adds (K-weighted): the upper band holds the share k_hi of the take's loudness."""
    return 10.0 * np.log10(1.0 - k_hi + k_hi * 10 ** (np.asarray(g_db, dtype=float) / 10.0))


@dataclass
class Zone:
    art: str
    file: str
    key: int
    layer: str
    rr: int
    gain_db: float              # brings the prepared take to REF_LUFS
    cents: float                # one-shots: measured tuning; sustained: 0 (the pitch curve holds it)
    off_db: float               # static shelf gain that puts the take on the colour law
    k_hi: float
    t_body: float = 0.0         # sustained: from here the tone is established
    t_m14: float = 0.0          # ... the attack is within 14 dB of the steady level (a note starts here)
    t_m6: float = 0.0           # ... within 6 dB (a marcato note starts here)
    vib_amp: float = 0.0        # sustain: the take's own vibrato (cents, half width)
    peak_db: float = -99.0      # one-shots: peak of the prepared take
    cal: dict = field(default_factory=dict, repr=False)

    @property
    def d(self) -> float:
        return D_P if self.layer == "p" else D_F

    def audio(self) -> np.ndarray:
        return T.take(self.file)


@lru_cache(maxsize=1)
def zones() -> dict[str, list[Zone]]:
    out: dict[str, list[Zone]] = {}
    for s in T.calibration()["samples"]:
        if s["excluded"]:
            continue
        sus = s["art"] in BOWED
        out.setdefault(s["art"], []).append(Zone(
            art=s["art"], file=s["file"], key=s["key"], layer=s["layer"], rr=s["rr"],
            gain_db=REF_LUFS - s["lufs"], cents=0.0 if sus else s["cents"], off_db=s["off_db"], k_hi=s["k_hi"],
            t_body=s.get("t_body", 0.0), t_m14=s.get("t_m14", 0.0), t_m6=s.get("t_m6", 0.0),
            vib_amp=s.get("vib_amp", 0.0), peak_db=s.get("peak_db", -99.0), cal=s))
    return out


@lru_cache(maxsize=128)
def pitch_curves(file: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Control-rate curves of a sustained take: slow pitch (cents off its key: tuning and drift), vibrato
    (cents), and the vibrato's local half width (cents, 0.5 s window, never under 1)."""
    s = T.by_file()[file]
    cal = T.calibration()
    n = len(T.take(file)) // CTRL + 2
    slow = T.curve(s["slow"], cal["slow_rate"], n)
    if "vib" in s:
        vib = T.curve(s["vib"], cal["vib_rate"], n)
        w = max(3, int(0.5 * SR / CTRL))
        amp = np.sqrt(2.0 * np.convolve(vib ** 2, np.ones(w) / w, mode="same"))
        amp = np.maximum(amp, 1.0)
    else:
        vib, amp = np.zeros(n), np.ones(n)
    return slow, vib, amp


class SoloViolin(Instrument):
    id = "violin_solo"
    name = "Solo violin (VSCO 2 CE)"
    family = "strings"
    ranges = {"sustain": (55, 100), "legato": (55, 100), "marcato": (55, 100), "tremolo": (55, 100),
              "staccato": (55, 100), "pizzicato": (55, 93)}
    max_polyphony = 2
    tail = 2.0

    def __init__(self, player: int | None = None, trims: bool | dict = True, layer: str | None = None,
                 rank: int | None = None, slot: int | None = None, humanize: bool = True, ceiling: bool = True,
                 **options):
        """player=2: the second violinist (the other recording of every pitch, the one-shots' cycle one take
        later, other places in the takes); also chosen by a track name ending in 2 / ii / _b or by
        params.player. The other options are for the calibration and the tests: trims=False plays without the measured level
        trims, layer forces one take (p or f), rank the nearest (0) or the other (1) recording of a bowed
        note, slot the place in a one-shot's cycle; humanize=False removes the per-note +-1.5 cents and
        +-0.3 dB; ceiling=False removes the one-shots' peak ceiling."""
        super().__init__(**options)
        cal = T.calibration()
        self.trims = trims if isinstance(trims, dict) else (cal.get("trims", {}) if trims else {})
        self.colour = cal["colour"]
        self.player = player
        self.force_layer = layer
        self.force_rank = rank
        self.force_slot = slot
        self.human = 1.0 if humanize else 0.0
        self.ceiling = ceiling
        self.used: list = []
        self.last_gr_db = 0.0              # what the safety limiter took off in the last render (dB)

    # ------------------------------------------------------------------------------------------ playability
    def problems(self, notes: list[NoteEvent]) -> list[str]:
        """The base checks plus the double stop: two bowed notes together need two neighbouring strings."""
        out = super().problems(notes)
        bowed = sorted([e for e in notes if FAMILY.get(e.articulation) in BOWED], key=lambda e: e.start)
        for i, a in enumerate(bowed):
            for b in bowed[i + 1:]:
                if b.start >= a.end - 0.05:
                    break
                if min(a.end, b.end) - b.start < 0.05:
                    continue
                lo, hi = sorted((a.pitch, b.pitch))
                if hi < 62:
                    out.append(f"{self.id}: double stop {lo}+{hi} at t={b.start:.2f}: both notes lie on the G string only")
                elif hi - lo > 16 and round(lo) not in OPEN_STRINGS:
                    out.append(f"{self.id}: double stop {lo}+{hi} at t={b.start:.2f}: wider than a tenth without an open string")
                elif hi - lo > 24:
                    out.append(f"{self.id}: double stop {lo}+{hi} at t={b.start:.2f}: wider than two octaves")
        return out

    # ------------------------------------------------------------------------------------------ takes
    def _player(self, e: NoteEvent) -> int:
        """1 or 2: params.player, else the instrument's option, else the track name (as the violins do it)."""
        if "player" in e.params:
            return 2 if int(e.params["player"]) == 2 else 1
        if self.player is not None:
            return 2 if int(self.player) == 2 else 1
        t = (e.track or "").lower().rstrip()
        return 2 if (t.endswith("2") or t.endswith("ii") or t.endswith("_b")) else 1

    @staticmethod
    def is_legato(e: NoteEvent) -> bool:
        return e.articulation == "legato" or bool(e.params.get("legato"))

    def _layer(self, d_peak: float) -> str:
        if self.force_layer:
            return self.force_layer
        return "f" if d_peak >= D_SWITCH else "p"

    def _keys(self, art: str, pitch: float) -> list[int]:
        """Recorded pitches of an articulation, nearest first. The open G (55) has no vibrato and rings: it
        plays G3 only, and G3 has no other recording."""
        ks = sorted({z.key for z in zones()[art]}, key=lambda k: (abs(k - pitch), k))
        if art == "sus":
            if round(pitch) == 55:
                return [55]
            ks = [k for k in ks if k != 55]
        return ks

    def _zone(self, art: str, layer: str, pitch: float, rank: int) -> tuple[Zone, int]:
        """(take, rank used). rank 1 = the second-nearest recorded pitch, when it is within RR_MAX."""
        ks = self._keys(art, pitch)
        if self.force_rank is not None:
            rank = self.force_rank
        use = 1 if (rank == 1 and len(ks) > 1 and abs(ks[1] - pitch) <= RR_MAX) else 0
        zs = [z for z in zones()[art] if z.key == ks[use] and z.rr == 0]
        z = next((q for q in zs if q.layer == layer), None) or zs[0]
        return z, use

    def _ctrim(self, fam: str, layer: str, pitch: float, rank: int) -> float:
        """Measured colour trim (dB on the upper band) that puts this recording on its pitch's colour."""
        return float(self.trims.get("colour", {}).get(fam, {}).get(str(int(round(pitch))), {}).get(f"{layer}{rank}", 0.0))

    def _trim(self, fam: str, layer: str, pitch: float, rank: int, d) -> np.ndarray:
        """Measured level trim (dB) for this pitch, asked-for take and recording (bowed: rank; one-shots:
        slot of the cycle), interpolated over the dynamic."""
        row = self.trims.get(fam, {}).get(str(int(round(pitch))), {}).get(f"{layer}{rank}")
        if not row:
            return np.zeros(np.shape(d))
        return np.interp(d, row["d"], row["db"])

    # ------------------------------------------------------------------------------------------ chains
    def _chains(self, notes: list[NoteEvent]) -> list[list[int]]:
        """Bowed notes grouped into lines: a legato note joins the bowed note of the same kind that ended
        within 40 ms of its start. Two lines at once (double stops) are matched without crossing, by the
        smallest total interval."""
        nxt: dict[int, int] = {}
        has_prev: set[int] = set()
        leg = [i for i, e in enumerate(notes) if FAMILY[e.articulation] in BOWED and self.is_legato(e)]
        groups: list[list[int]] = []
        for i in leg:
            if groups and notes[i].start - notes[groups[-1][0]].start < LEGATO_WINDOW:
                groups[-1].append(i)
            else:
                groups.append([i])
        for g in groups:
            cand = {}
            for i in g:
                e = notes[i]
                fam = FAMILY[e.articulation]
                cand[i] = [None] + [j for j, f in enumerate(notes) if j != i and j not in nxt
                                    and FAMILY[f.articulation] == fam and abs(f.end - e.start) < LEGATO_WINDOW
                                    and f.start < e.start - 1e-6]
            best, best_key = None, None
            for combo in itertools.product(*[cand[i] for i in g]):
                js = [j for j in combo if j is not None]
                if len(js) != len(set(js)):
                    continue
                pairs = [(i, j) for i, j in zip(g, combo) if j is not None]
                cross = sum(1 for (i1, j1), (i2, j2) in itertools.combinations(pairs, 2)
                            if (notes[i1].pitch - notes[i2].pitch) * (notes[j1].pitch - notes[j2].pitch) < 0)
                cost = sum(abs(notes[i].pitch - notes[j].pitch) for i, j in pairs)
                key = (-len(pairs), cross, cost)
                if best_key is None or key < best_key:
                    best, best_key = pairs, key
            for i, j in best or []:
                nxt[j] = i
                has_prev.add(i)
        chains = []
        for i, e in enumerate(notes):
            if FAMILY[e.articulation] in BOWED and i not in has_prev:
                c = [i]
                while c[-1] in nxt:
                    c.append(nxt[c[-1]])
                chains.append(c)
        return chains

    # ------------------------------------------------------------------------------------------ render
    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        self.used = []                     # (note index, family, layer, file, rank) of the last render
        seed = int(rng.integers(0, 2 ** 31 - 1))
        duck = self._double_stop_curve(notes, n)
        last: dict = {}                    # pitch -> (end time, rank) of its last re-articulated bowed note
        for chain in self._chains(notes):
            self._render_chain(out, notes, chain, seed, duck, last)
        rr_state: dict = {}
        for i, e in enumerate(notes):
            if FAMILY[e.articulation] not in BOWED:
                self._render_short(out, e, i, seed, rr_state)
        out, self.last_gr_db = limit(out, LIMIT_DB)
        return out

    @staticmethod
    def _double_stop_curve(notes, n) -> np.ndarray:
        """Control-rate gain (dB): DOUBLE_STOP_DB while two bowed notes sound, eased over 40 ms."""
        nb = n // CTRL + 2
        cnt = np.zeros(nb + 1)
        for e in notes:
            if FAMILY[e.articulation] in BOWED and e.duration > 0.08:
                a = int((e.start + 0.03) * SR / CTRL)
                b = int((e.end - 0.03) * SR / CTRL)
                if b > a:
                    cnt[min(a, nb)] += 1
                    cnt[min(b, nb)] -= 1
        g = np.where(np.cumsum(cnt)[:nb] >= 2, DOUBLE_STOP_DB, 0.0)
        if not g.any():
            return g
        w = np.hanning(int(0.04 * SR / CTRL) | 1)
        return np.convolve(g, w / w.sum(), mode="same")

    # ---- vibrato ---------------------------------------------------------------------------------------
    def _vib_target(self, pitch: float, d: np.ndarray, t_note: np.ndarray, dur: float, joined: bool,
                    amount: float) -> np.ndarray:
        """Half width (cents) the vibrato should have: the player's own depth at this pitch and dynamic (the
        fits over the soft and loud takes), small on short notes, starting small and growing over the first
        half second of a note (it carries on through a slur), a little wider late in a long note."""
        cp, cf = self.colour["sus"]["vib_fit_p"], self.colour["sus"]["vib_fit_f"]
        ap, af = np.exp(np.polyval(cp, pitch)), np.exp(np.polyval(cf, pitch))
        base = ap + (af - ap) * np.clip((d - D_P) / (D_F - D_P), -0.3, 1.3)
        m_dur = 0.1 + 0.9 * smoothstep((dur - 0.12) / 0.5)
        v0, rise = (0.5, 0.25) if joined else (0.2, 0.40)
        shape = v0 + (1 - v0) * smoothstep((t_note - 0.05) / rise)
        late = 1.0 + 0.15 * smoothstep((t_note - 1.0) / 1.5)
        # above the last recording the take is played faster and its vibrato with it: keep it narrow there
        stretch = max(0.4, 1.0 - 0.15 * max(0.0, pitch - TOP_KEY))
        return np.maximum(base, 0.0) * m_dur * shape * late * stretch * amount

    # ---- bowed lines -----------------------------------------------------------------------------------
    def _render_chain(self, out, notes, chain, seed, duck, last) -> None:
        c = [notes[i] for i in chain]
        k = len(c)
        fam = FAMILY[c[0].articulation]
        release = float(np.clip(c[-1].params.get("release", RELEASE[fam]), 0.03, self.tail - 0.1))
        # bow direction of a repeated note: the other recording, so two strokes are never the same audio
        p0 = round(float(c[0].pitch))
        base_rank = 1 if self._player(c[0]) == 2 else 0
        prev = last.get((fam, p0, base_rank))
        rank0 = 1 - prev[1] if (prev and c[0].start - prev[0] < REPEAT_WINDOW) else base_rank
        # transitions between the notes of the line
        win = []                                 # (t_lo, t_hi, slide amount, dip dB)
        for i in range(1, k):
            iv = abs(c[i].pitch - c[i - 1].pitch)
            W = float(np.clip(0.035 + 0.005 * iv, 0.035, 0.09)) * float(c[i].params.get("glide", 1.0))
            W = max(0.02, min(W, 0.8 * c[i - 1].duration + 0.02, 0.8 * c[i].duration))
            porta = float(c[i].params.get("portamento", 0.35 if iv > 0 else 0.0))
            dip = 1.5 if iv == 0 else min(1.2, 0.3 + 0.08 * iv)
            win.append((c[i].start - 0.5 * W, c[i].start + 0.5 * W, porta, dip))
        t0 = c[0].start
        t1 = c[-1].end + release
        nb = int(np.ceil((t1 - t0) * SR / CTRL)) + 2
        tb = t0 + np.arange(nb) * CTRL / SR
        masks = []
        for i in range(k):
            m = np.ones(nb)
            if i > 0:
                lo, hi = win[i - 1][:2]
                m *= raised((tb - lo) / (hi - lo))
            if i < k - 1:
                lo, hi = win[i][:2]
                m *= 1.0 - raised((tb - lo) / (hi - lo))
            masks.append(m)
        d = np.zeros(nb)                         # the line's dynamic
        for i, e in enumerate(c):
            tr = np.clip(tb - e.start, 0.0, e.duration)
            ex = np.interp(tr, *np.asarray(e.expr, dtype=float).T) if e.expr else np.ones(nb)
            d += masks[i] * np.clip(e.velocity / 127.0 * ex, 0.0, 1.0)
        prev_read: tuple | None = None           # (file, read position s at the segment's end)
        for i, e in enumerate(c):
            s_t = t0 if i == 0 else win[i - 1][0]
            e_t = win[i][1] if i < k - 1 else t1
            n_seg = int(round((e_t - s_t) * SR))
            if n_seg <= 0:
                continue
            a = int(round((s_t - t0) * SR / CTRL))
            b = min(nb, int(np.ceil((e_t - t0) * SR / CTRL)) + 1)
            tbs = tb[a:b]
            ts = s_t + np.arange(n_seg) / SR
            nrng = np.random.default_rng([seed, chain[i], _crc(fam, 2) if base_rank else _crc(fam)])
            # the take: by the note's loudest dynamic
            pk = float(np.max(np.asarray(e.expr, dtype=float)[:, 1])) if e.expr else 1.0
            layer = self._layer(float(np.clip(e.velocity / 127.0 * pk, 0.0, 1.0)))
            z, rank = self._zone(fam, layer, float(e.pitch), rank0 if i == 0 else base_rank)
            self.used.append((chain[i], fam, z.layer, z.file, rank))
            # written pitch with the slides of the transitions
            p = np.full(len(tbs), float(e.pitch))
            if i > 0:
                lo, hi, porta, _ = win[i - 1]
                p -= self._slide(porta, e.pitch - c[i - 1].pitch) * (1.0 - raised((tbs - lo) / (hi - lo)))
            if i < k - 1:
                lo, hi, porta, _ = win[i]
                p += PORTA_OUT * self._slide(porta, c[i + 1].pitch - e.pitch) * raised((tbs - lo) / (hi - lo))
            cents = float(e.params.get("detune", 0.0)) + self.human * float(nrng.uniform(-1.5, 1.5))
            base = 2.0 ** ((p - z.key + cents / 100.0) / 12.0)
            db = d[a:b]
            # where the take is read from
            marc = e.articulation == "marcato" and i == 0
            if i == 0:
                if z.layer == "f":             # the loud take's own attack, from where it has come up
                    skip = max(0.0, (z.t_m6 if marc else max(z.t_m14, z.t_m6 - 0.03)) - 0.004) + float(nrng.uniform(0.0, 0.003))
                else:                            # the soft take swells for a second: start in its tone
                    skip = z.t_body + 0.02 + float(nrng.uniform(0.0, 0.12)) + (1.7 if (base_rank and rank == 0) else 0.0)
            else:
                skip = max(z.t_body, 0.15) + 0.2 + float(nrng.uniform(0.0, 0.5))
                if base_rank and rank == 0:      # the second player on the first player's recording: elsewhere
                    skip += 1.7
                if prev_read and prev_read[0] == z.file and abs(prev_read[1] - skip) < 0.7:
                    skip = prev_read[1] + 0.9
            slow, vib, vamp = pitch_curves(z.file)
            src = z.audio()
            need = skip * SR + float(base.sum()) * CTRL * 1.02 + 4 * CTRL
            if need > len(src) - 0.3 * SR:
                src, slow, vib, vamp = self._rebow(z, src, slow, vib, vamp, int(need + 0.5 * SR), nrng)
            # vibrato depth and tuning: one resampling pass (fixed point over the read position)
            t_note = np.maximum(tbs - e.start, 0.0)
            if fam == "sus" and z.vib_amp >= 2.5:
                target = self._vib_target(float(e.pitch), db, t_note, e.duration, i > 0,
                                          float(e.params.get("vibrato", 1.0)))
            else:
                target = None
            step = base.copy()
            idx = np.arange(len(slow), dtype=float)
            for _ in range(3):
                posb = skip * SR + np.concatenate([[0.0], np.cumsum(step[:-1])]) * CTRL
                q = posb / CTRL
                corr = np.interp(q, idx, slow)
                if target is not None:
                    kv = np.clip(target / np.interp(q, idx, vamp), 0.0, KV_MAX)
                    corr = corr + (1.0 - kv) * np.interp(q, idx, vib)
                step = base * 2.0 ** (-corr / 1200.0)
            steps = np.interp(ts, tbs, step)
            ds = np.interp(ts, tbs, db)
            pos = positions(steps, skip * SR)
            y = vresample(src, pos).astype(np.float64)
            prev_read = (z.file, pos[-1] / SR)
            # dynamics: colour, level
            tn = ts - e.start
            acc = self._marcato(ds, tn) if marc else None
            g_sh = (z.off_db + self._ctrim(fam, layer, float(e.pitch), rank)
                    + self.colour[fam]["slope_db_per_d"] * (ds - z.d))
            if acc is not None:
                g_sh = g_sh + 0.6 * np.maximum(acc, 0.0)
            g_sh = np.clip(g_sh, SHELF_MIN, SHELF_MAX)
            y = shelf(y, float(e.pitch), g_sh)
            lv = (level_db(ds) + z.gain_db + ART_DB[fam] - shelf_comp_db(g_sh, z.k_hi)
                  + self._trim(fam, layer, float(e.pitch), rank, ds) + np.interp(ts, tb_all(duck), duck)
                  + self.human * float(nrng.uniform(-0.3, 0.3)))
            if acc is not None:
                lv = lv + acc
            env = np.ones(n_seg)
            if i == 0:
                if "attack" in e.params:
                    att = float(e.params["attack"])
                elif z.layer == "f":
                    att = 0.006
                else:
                    att = 0.012 if marc else 0.03 + 0.07 * (1.0 - float(np.clip(ds[0] / D_SWITCH, 0.0, 1.0)))
                na = max(1, min(n_seg, int(att * SR)))
                env[:na] = raised((np.arange(na) + 0.5) / na)
            else:
                lo, hi, _, dip = win[i - 1]
                u = np.clip((ts - lo) / (hi - lo), 0.0, 1.0)
                env *= np.sin(0.5 * np.pi * u) * 10 ** (-dip * np.sin(np.pi * u) / 20)
            if i < k - 1:
                lo, hi, _, dip = win[i]
                u = np.clip((ts - lo) / (hi - lo), 0.0, 1.0)
                env *= np.cos(0.5 * np.pi * u) * 10 ** (-dip * np.sin(np.pi * u) / 20)
            else:
                g = int(round((e.end - s_t) * SR))
                if g < n_seg:
                    env[g:] *= release_shape(n_seg - g)
            y *= (10 ** (lv / 20) * env)[:, None]
            mix_into(out, y, int(round(s_t * SR)))
        last[(fam, p0, base_rank)] = (c[0].end, rank0)

    @staticmethod
    def _slide(porta: float, interval: float) -> float:
        """Semitones the incoming note of a slur slides in from: porta x interval, at most PORTA_MAX at the
        default 0.35 (a finger change, not a glissando); a larger params.portamento raises the cap."""
        return float(np.sign(interval) * min(abs(porta * interval), PORTA_MAX * max(1.0, porta / 0.35)))

    @staticmethod
    def _marcato(ds: np.ndarray, tn: np.ndarray) -> np.ndarray:
        """Accent in dB over the sustain level: the bow bites (100 ms), then the note sits a little lower."""
        t = np.maximum(tn, 0.0)
        top = np.interp(ds, [D_REF, 1.0], MARCATO_DB)
        return top * np.exp(-t / 0.10) + MARCATO_BODY_DB * (1.0 - np.exp(-t / 0.20))

    @staticmethod
    def _rebow(z: Zone, src, slow, vib, vamp, need: int, rng):
        """A note longer than the recording: change the bow. The line jumps back to another place in the
        take's sustained part with an 80 ms (tremolo 150 ms) equal-power crossfade, at least 1.5 s away from
        what it leaves, where the vibrato is at the same point of its swing (best of 24 seeded tries). The
        pitch curves are spliced at the same places."""
        xf = int((0.15 if z.art == "trem" else 0.08) * SR) // CTRL * CTRL
        lo = int((max(z.t_body, 0.2) + 0.6) * SR) // CTRL * CTRL
        n = (len(src) - int(0.3 * SR)) // CTRL * CTRL
        fin = np.sin(0.5 * np.pi * (np.arange(xf) + 0.5) / xf)[:, None]
        fout = np.cos(0.5 * np.pi * (np.arange(xf) + 0.5) / xf)[:, None]
        cb = xf // CTRL
        cin = (np.arange(cb) + 0.5) / cb
        audio = [np.asarray(src[:n], dtype=np.float32)]
        curves = [np.stack([slow, vib, vamp])[:, : n // CTRL].copy()]
        total, end_src = n, n
        while total < need:
            seg = int(rng.uniform(4.0, 7.0) * SR) // CTRL * CTRL
            seg = min(seg, n - lo)
            if seg < 3 * xf:
                break
            j0 = (end_src - xf) // CTRL                       # control index where the old material fades
            best, best_cost = lo, 1e9
            for _ in range(24):
                s = int(rng.uniform(lo, max(lo + 1, n - seg))) // CTRL * CTRL
                if abs(s - (end_src - xf)) < int(1.5 * SR):
                    continue
                j = s // CTRL
                jj, j1 = min(j + 8, len(vib) - 1), min(j0 + 8, len(vib) - 1)
                cost = abs(vib[j] - vib[j0]) + abs((vib[jj] - vib[j]) - (vib[j1] - vib[j0]))
                if cost < best_cost:
                    best, best_cost = s, cost
            s = best
            piece = np.asarray(src[s: s + seg], dtype=np.float32)
            audio[-1] = np.concatenate([audio[-1][:-xf], audio[-1][-xf:] * fout + piece[:xf] * fin]).astype(np.float32)
            audio.append(piece[xf:])
            cv = np.stack([slow, vib, vamp])[:, s // CTRL: (s + seg) // CTRL]
            curves[-1][:, -cb:] = curves[-1][:, -cb:] * (1 - cin) + cv[:, :cb] * cin
            curves.append(cv[:, cb:])
            total += seg - xf
            end_src = s + seg
        a = np.concatenate(audio)
        cv = np.concatenate(curves, axis=1)
        return a, cv[0], cv[1], cv[2]

    # ---- one-shots -------------------------------------------------------------------------------------
    def _render_short(self, out, e: NoteEvent, idx: int, seed: int, rr_state: dict) -> None:
        fam = FAMILY[e.articulation]
        second = self._player(e) == 2
        nrng = np.random.default_rng([seed, idx, _crc(fam, 2) if second else _crc(fam)])
        d0 = float(np.clip(e.velocity / 127.0 * (e.expr[0][1] if e.expr else 1.0), 0.0, 1.0))
        layer = self._layer(d0)
        z, slot = self._pick(fam, layer, float(e.pitch), rr_state, second)
        self.used.append((idx, fam, z.layer, z.file, slot))
        fade = SHORT_FADE[fam]
        hold = float(np.clip(e.params.get("hold", SHORT_MAX[fam]), 0.05, self.tail - fade - 0.02))
        cents = float(e.params.get("detune", 0.0)) + self.human * float(nrng.uniform(-1.5, 1.5)) - z.cents
        step = 2.0 ** ((e.pitch - z.key + cents / 100.0) / 12.0)
        src = z.audio()
        nn = max(0, min(int((hold + fade) * SR), int(len(src) / step) - 64))
        if nn <= 0:
            return
        y = vresample(src, positions(np.full(nn, step), 0.0)).astype(np.float64)
        g_sh = float(np.clip(z.off_db + self._ctrim(fam, layer, float(e.pitch), slot)
                             + self.colour[fam]["slope_db_per_d"] * (d0 - z.d), SHELF_MIN, SHELF_MAX))
        y = shelf(y, float(e.pitch), g_sh)
        lv = (float(level_db(d0)) + z.gain_db + ART_DB[fam] - float(shelf_comp_db(g_sh, z.k_hi))
              + float(self._trim(fam, layer, float(e.pitch), slot, d0)) + self.human * float(nrng.uniform(-0.3, 0.3)))
        # headroom: a single one-shot stays under the peak ceiling (the level law flattens there)
        pk = 20 * np.log10(float(np.abs(y).max()) + 1e-12) + lv
        over = pk - PEAK_CEILING_DB
        if self.ceiling and over > -3.0:         # soft knee over the last 3 dB
            lv -= over + 3.0 - 3.0 * np.tanh((over + 3.0) / 3.0)
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            y *= (np.interp(np.minimum(np.arange(nn) / SR, e.duration), pts[:, 0], pts[:, 1]) / max(pts[0, 1], 1e-3))[:, None]
        if nn >= int((hold + fade) * SR):
            nf = int(fade * SR)
            y[-nf:] *= release_shape(nf, 4.0)[:, None]
        mix_into(out, y * 10 ** (lv / 20), int(round((e.start + float(nrng.uniform(0.0, 0.002))) * SR)))

    def _pick(self, fam: str, layer: str, pitch: float, rr_state: dict, second: bool = False) -> tuple[Zone, int]:
        """The take of a one-shot: a cycle over the takes of the nearest recorded pitch and, when it is within
        RR_MAX, of the second nearest (own 1, other 1, own 2, other 2), never the same take twice running.
        The second player is one take further on in the cycle. Returns (take, slot in the cycle)."""
        zs = zones()[fam]
        keys = sorted({z.key for z in zs}, key=lambda k: (abs(k - pitch), k))

        def of(key):
            own = sorted([z for z in zs if z.key == key and z.layer == layer], key=lambda z: z.rr)
            return own or sorted([z for z in zs if z.key == key], key=lambda z: z.rr)
        own = of(keys[0])
        other = of(keys[1]) if (len(keys) > 1 and abs(keys[1] - pitch) <= RR_MAX) else []
        if self.force_rank == 0:
            other = []
        pool = [z for pair in itertools.zip_longest(own, other) for z in pair if z is not None]
        key = (fam, layer, round(pitch), second)
        k = rr_state.get(key, 0) + (1 if second else 0)
        rr_state[key] = rr_state.get(key, 0) + 1
        slot = (k if self.force_slot is None else self.force_slot) % len(pool)
        return pool[slot], slot


@lru_cache(maxsize=8)
def _tb(n: int) -> np.ndarray:
    return np.arange(n) * CTRL / SR


def tb_all(curve: np.ndarray) -> np.ndarray:
    return _tb(len(curve))


INSTRUMENTS = {"violin_solo": lambda **kw: SoloViolin(**kw)}
