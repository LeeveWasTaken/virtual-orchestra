"""GRAVELUCK violin section (violins I / violins II): VSCO 2 CE "Violin Section" samples, calibrated.

    from core.registry import create
    vln = create("violins")                    # or create("violins", part=2) for violins II
    audio = vln.render(notes, seed=0)          # (n, 2) float32, dry

Articulations: sustain, legato, marcato, tremolo (sustained: chained, extended, released), staccato
(spiccato samples), pizzicato (one-shots). See README.md for ranges, params and measurements.
"""
from __future__ import annotations

import itertools
import json
import sys
import zlib
from dataclasses import dataclass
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
from violins_calib import COND  # noqa: E402
from violins_engine import (CTRL, conditioned, extend, positions, raised, release_shape, tilt,  # noqa: E402
                            vresample)

CAL = json.loads((HERE / "calibration.json").read_text(encoding="utf-8"))

# ---------------------------------------------------------------------------------------------- tuning knobs
LAYER_POS = {"v1": 0.30, "v2": 0.80}          # dynamic position of the soft (p) and loud (f) recordings
SHORT_LAYER_POS = {"v1": 0.45, "v2": 0.66}    # one-shots: narrow blend zone (no flams from two attacks)
D_REF = 96 / 127                              # the dynamic the calibration refers to (velocity 96)
GAMMA_LO, GAMMA_HI = 1.8, 1.0                 # level law: amp = (d / D_REF) ** gamma (below / above D_REF)
GAMMA_HI_SHORT = 0.3                          # one-shots above D_REF (their crest factor is 5 dB higher)
REF_SUS = -24.0                               # every conditioned sustained sample is normalised to this (LUFS M)
REF_SHORT = -24.0                             # every one-shot: momentary max normalised to this
ART_TRIM_DB = {"sus": 3.2, "trem": 1.4, "spic": -2.5, "pizz": -0.6}   # -> -20 LUFS (sustain, vel 96)
TILT_DB_PER_D = {"sus": 9.0, "trem": 12.0, "spic": 12.0, "pizz": 14.0}   # dB of upper band per unit dynamic
RELEASE = {"sus": 0.42, "trem": 0.30}         # s, release after note-off (bow leaves the string)
SHORT_MAX = {"spic": 1.1, "pizz": 1.6}        # s, one-shots play out up to this, then a fade
SHORT_FADE = {"spic": 0.25, "pizz": 0.35}
FAMILY = {"sustain": "sus", "legato": "sus", "marcato": "sus", "tremolo": "trem",
          "staccato": "spic", "pizzicato": "pizz"}
RR_MAX = 4.2                                  # sustained round robin: second sample at most this far (semitones)
ALT_MAX = 5.5                                 # violins II: alternative sample at most this far (semitones)
DECOR_OFFSET = 2.3                            # s: violins II read a shared file this much later (after the attack)
MARCATO_BITE_DB = 0.5                         # marcato: crisp spiccato take layered on the attack, rel. to a staccato
PORTA_MAX = 2.0                               # semitones: the longest slide-in at the default portamento
PORTA_OUT = 0.5                               # the outgoing note bends half as far as the incoming one slides
LEGATO_WINDOW = 0.04                          # CONTRACT: start within 40 ms of the previous note's end


@dataclass
class Zone:
    art: str
    file: str
    key: int
    root: float             # measured sounding pitch (MIDI, fractional)
    layer: str
    rr: int
    gain_db: float
    onset: float
    end: float | None
    t_attack: float
    keep: float
    hi_db: float = 0.0
    accent_db: float = 3.0

    @property
    def sustained(self) -> bool:
        return self.art in ("sus", "trem")

    def audio(self) -> np.ndarray:
        return conditioned(self.file, self.onset, self.end, self.t_attack, self.keep, self.sustained, self.hi_db,
                           accent_db=self.accent_db, shape=None if self.sustained else self.art)


def _zones() -> dict[str, list[Zone]]:
    out: dict[str, list[Zone]] = {}
    for s in CAL["samples"]:
        art = s["art"]
        sustained = art in ("sus", "trem")
        ta, keep, acc = COND.get((art, s["layer"]), (0.0, 0.0, 3.0))
        ref = REF_SUS if sustained else REF_SHORT
        out.setdefault(art, []).append(Zone(
            art=art, file=s["file"], key=s["key"], root=s["key"] + s["cents"] / 100.0, layer=s["layer"],
            rr=s["rr"], gain_db=ref - s["lufs_cond"], onset=s["onset_s"],
            end=s["usable_end_s"] if sustained else s["end_s"], t_attack=ta, keep=keep, hi_db=s["hi_db"],
            accent_db=acc))
    return out


ZONES = _zones()


def _crc(*parts) -> int:
    return zlib.crc32("|".join(str(p) for p in parts).encode())


def level_amp(d: np.ndarray, short: bool = False) -> np.ndarray:
    """Dynamic 0..1 -> amplitude (1 at velocity 96). Square-ish law below the reference (pp is really soft,
    niente at 0), gentler above it (ff keeps headroom; ff is carried by brightness as much as by level)."""
    r = np.maximum(np.asarray(d, dtype=float), 0.0) / D_REF
    return np.where(r <= 1.0, r ** GAMMA_LO, r ** (GAMMA_HI_SHORT if short else GAMMA_HI))


def tilt_fc(pitch: float) -> float:
    """Split frequency of the dynamic brightness: about the 3rd harmonic (1-3.5 kHz)."""
    return float(np.clip(3.0 * 440.0 * 2 ** ((pitch - 69) / 12), 1000.0, 3500.0))


def hi_gain_db(d: np.ndarray, fam: str) -> np.ndarray:
    """Dynamic brightness (dB on the band above tilt_fc, ~3rd harmonic), on top of the layer crossfade: a
    bowed or plucked string gains upper partials with bow pressure / pluck force. 0 dB at velocity 96. The
    sustain layers already differ in timbre (the loud takes are +3..5 dB brighter in harmonics 6-24), the
    tremolo, spiccato and pizzicato layers hardly (measured, README), so those get a steeper slope."""
    d = np.asarray(d, dtype=float)
    return np.clip(TILT_DB_PER_D[fam] * (d - D_REF), -10.0, 4.0)


def slide(porta: float, interval: float) -> float:
    """Semitones the incoming legato note slides in from: porta x interval, at most PORTA_MAX at the default
    porta 0.5 (a leap is a quick shift, not a glissando); a larger params.portamento raises the cap in
    proportion (1.0: up to 4 semitones, an expressive slide)."""
    return float(np.sign(interval) * min(abs(porta * interval), PORTA_MAX * max(1.0, porta / 0.5)))


def layer_weights(d: np.ndarray, pos: dict) -> dict[str, np.ndarray]:
    """Equal-power crossfade between the two recorded dynamics (different takes: uncorrelated)."""
    lo, hi = pos["v1"], pos["v2"]
    u = np.clip((np.asarray(d, dtype=float) - lo) / (hi - lo), 0.0, 1.0)
    return {"v1": np.cos(0.5 * np.pi * u), "v2": np.sin(0.5 * np.pi * u)}


class Violins(Instrument):
    id = "violins"
    name = "Violin section (VSCO 2 CE)"
    family = "strings"
    ranges = {"sustain": (55, 91), "legato": (55, 91), "marcato": (55, 91), "tremolo": (55, 91),
              "staccato": (55, 88), "pizzicato": (55, 88)}
    max_polyphony = 3
    tail = 2.0

    def __init__(self, part: int | None = None, **options):
        super().__init__(**options)
        self.part = part

    # ------------------------------------------------------------------------------------------ helpers
    def _part_of(self, e: NoteEvent) -> int:
        if "part" in e.params:
            return 2 if int(e.params["part"]) == 2 else 1
        if self.part is not None:
            return 2 if int(self.part) == 2 else 1
        t = (e.track or "").lower().rstrip()
        return 2 if (t.endswith("2") or t.endswith("ii") or t.endswith("_b")) else 1

    @staticmethod
    def _zone(art: str, layer: str, pitch: float, part: int) -> Zone:
        """Nearest recorded pitch. Violins II prefer the second-nearest recording when it is at most
        ALT_MAX semitones away, so the two sections do not play the very same file in unison (no comb
        filtering); where there is none (the top fifth above the last sample), see _render_chain."""
        zs = [z for z in ZONES[art] if z.layer == layer and z.rr == 0]
        zs.sort(key=lambda z: (abs(z.root - pitch), z.root))
        if part == 2 and len(zs) > 1 and abs(zs[1].root - pitch) <= ALT_MAX:
            return zs[1]
        return zs[0]

    @staticmethod
    def _zone_rr(art: str, layer: str, pitch: float, part: int, k: int) -> Zone:
        """Zone for the k-th re-articulation of this pitch. Cycle [nearest, second-nearest] when the second
        is within RR_MAX semitones (violins II: [second, nearest]: in unison the two sections are always on
        different files); otherwise the fixed choice of _zone."""
        zs = [z for z in ZONES[art] if z.layer == layer and z.rr == 0]
        zs.sort(key=lambda z: (abs(z.root - pitch), z.root))
        if len(zs) > 1 and abs(zs[1].root - pitch) <= RR_MAX:
            return zs[(k + (1 if part == 2 else 0)) % 2]
        return Violins._zone(art, layer, pitch, part)

    @staticmethod
    def is_legato(e: NoteEvent) -> bool:
        return e.articulation == "legato" or bool(e.params.get("legato"))

    # ------------------------------------------------------------------------------------------ chains
    def _chains(self, notes: list[NoteEvent]) -> list[list[int]]:
        """Group sustained notes into legato chains (one bowed line each). A legato note links to the
        not-yet-linked sustained note of the same family that ended within 40 ms of its start (nearest pitch
        wins when several voices end together)."""
        nxt: dict[int, int] = {}
        has_prev: set[int] = set()
        leg = [i for i, e in enumerate(notes) if FAMILY[e.articulation] in ("sus", "trem") and self.is_legato(e)]
        # notes that start together (divisi) are linked together: the assignment with the most links, then
        # no crossed voices, then the smallest total interval wins (octave doublings stay in their octave)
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
            if FAMILY[e.articulation] in ("sus", "trem") and i not in has_prev:
                c = [i]
                while c[-1] in nxt:
                    c.append(nxt[c[-1]])
                chains.append(c)
        return chains

    # ------------------------------------------------------------------------------------------ render
    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        self.used = []                     # (note index, articulation family, layer, file) of the last render
        seed = int(rng.integers(0, 2 ** 31 - 1))
        self._sus_rr: dict = {}            # re-articulated sustained notes: round-robin counter per pitch
        for chain in self._chains(notes):
            self._render_chain(out, notes, chain, seed)
        rr_state: dict = {}
        for i, e in enumerate(notes):
            if FAMILY[e.articulation] in ("spic", "pizz"):
                self._render_short(out, e, i, seed, rr_state)
        return out

    # ---- sustained lines ----------------------------------------------------------------------------
    def _render_chain(self, out: np.ndarray, notes: list[NoteEvent], chain: list[int], seed: int) -> None:
        c = [notes[i] for i in chain]
        k = len(c)
        fam = FAMILY[c[0].articulation]
        part = self._part_of(c[0])
        release = float(np.clip(c[-1].params.get("release", RELEASE[fam]), 0.05, self.tail - 0.1))
        # round robin for re-articulated notes: alternate between the nearest and the second-nearest
        # recording (violins II run the cycle one step later, so unisons stay on different files)
        rr_key = (fam, round(float(c[0].pitch)))
        rr_k = self._sus_rr.get(rr_key, 0)
        self._sus_rr[rr_key] = rr_k + 1
        # transition windows between consecutive notes
        win = []                                 # (t_lo, t_hi, porta, dip)
        for i in range(1, k):
            iv = abs(c[i].pitch - c[i - 1].pitch)
            scale = float(c[i].params.get("glide", 1.0))
            W = float(np.clip(0.07 + 0.008 * iv, 0.07, 0.16)) * scale
            W = min(W, 0.8 * c[i - 1].duration + 0.04, 0.8 * c[i].duration)
            W = max(W, 0.03)
            T = c[i].start
            porta = float(c[i].params.get("portamento", 0.5 if iv > 0 else 0.0))
            dip = 1.5 if iv == 0 else min(1.2, 0.3 + 0.1 * iv)
            win.append((T - 0.4 * W, T + 0.6 * W, porta, dip))
        t0 = c[0].start
        t1 = c[-1].end + release
        nb = int(np.ceil((t1 - t0) * SR / CTRL)) + 2
        tb = t0 + np.arange(nb) * CTRL / SR
        # partition-of-unity masks (linear) -> chain dynamic d(t)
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
        d = np.zeros(nb)
        for i, e in enumerate(c):
            tr = np.clip(tb - e.start, 0.0, e.duration)
            if e.expr:
                pts = np.asarray(e.expr, dtype=float)
                ex = np.interp(tr, pts[:, 0], pts[:, 1])
            else:
                ex = np.ones(nb)
            d += masks[i] * np.clip(e.velocity / 127.0 * ex, 0.0, 1.0)
        prev_read: dict[str, tuple[str, float]] = {}   # layer -> (file, read position (s) at segment end)
        for i, e in enumerate(c):
            s_t = t0 if i == 0 else win[i - 1][0]
            e_t = (win[i][1] if i < k - 1 else t1)
            a = int(round((s_t - t0) * SR / CTRL))
            b = min(nb, int(np.ceil((e_t - t0) * SR / CTRL)) + 1)
            n_seg = int(round((e_t - s_t) * SR))
            if n_seg <= 0:
                continue
            ts = s_t + np.arange(n_seg) / SR
            # pitch curve of this segment (control rate -> per sample)
            tbs = tb[a:b]
            p = np.full(len(tbs), float(e.pitch))
            # legato: the outgoing note bends PORTA_OUT x porta of the interval towards the new one while
            # it fades, the incoming one slides in from (1 - porta) of the interval away; with porta < 1
            # they never sit on the same pitch during the crossfade (no phase-dependent level wobble) and
            # the ear hears a short, smeared section slide (players never shift exactly together)
            if i > 0:
                lo, hi, porta, _ = win[i - 1]
                u = raised((tbs - lo) / (hi - lo))
                p -= slide(porta, e.pitch - c[i - 1].pitch) * (1.0 - u)
            if i < k - 1:
                lo, hi, porta, _ = win[i]
                u = raised((tbs - lo) / (hi - lo))
                p += PORTA_OUT * slide(porta, c[i + 1].pitch - e.pitch) * u
            ps = np.interp(ts, tbs, p)
            ds = np.interp(ts, tbs, d[a:b])
            nrng = np.random.default_rng([seed, chain[i], _crc(part, fam)])
            cents = float(e.params.get("detune", 0.0)) + float(nrng.uniform(-1.0, 1.0))
            weights = layer_weights(ds, LAYER_POS)
            buf = np.zeros((n_seg, 2))
            for layer in ("v1", "v2"):
                w = weights[layer]
                if w.max() < 1e-3:
                    continue
                z = self._zone_rr(fam, layer, float(e.pitch), part, rr_k)
                self.used.append((chain[i], fam, layer, z.file))
                # violins II on the same file as violins I would (top of the range): read it DECOR_OFFSET
                # later once the attack is over, and start the attack 20 ms in (only the attack overlaps)
                shared = part == 2 and z.file == self._zone_rr(fam, layer, float(e.pitch), 1, rr_k).file
                step = 2.0 ** ((ps - z.root + cents / 100.0) / 12.0)
                if i == 0:
                    skip = float(nrng.uniform(0.0, 0.010)) + (0.02 if shared else 0.0)
                    if e.articulation == "marcato":
                        skip += 0.06
                else:
                    skip = z.t_attack + 0.05 + float(nrng.uniform(0.0, 0.4)) + (DECOR_OFFSET if shared else 0.0)
                    pr = prev_read.get(layer)
                    if pr is not None and pr[0] == z.file and abs(pr[1] - skip) < 0.7:
                        skip = pr[1] + 0.9 if pr[1] + 0.9 < 4.0 + DECOR_OFFSET else max(z.t_attack + 0.05, pr[1] - 0.9)
                src = z.audio()
                late = DECOR_OFFSET if (shared and i == 0) else 0.0
                need = int((skip + late) * SR + step.sum()) + 128
                if need > len(src):
                    src = extend(src, need, loop_lo=z.t_attack + 0.6, rng=nrng)
                pos = positions(step, skip * SR)
                y = vresample(src, pos)
                if late:
                    xa, xb = z.t_attack + 0.05, z.t_attack + 0.35
                    u = np.clip((np.arange(n_seg) / SR - xa) / (xb - xa), 0.0, 1.0)
                    yb = vresample(src, pos + late * SR)
                    y = y * np.cos(0.5 * np.pi * u)[:, None] + yb * np.sin(0.5 * np.pi * u)[:, None]
                    pos = pos + late * SR
                buf += y * (w * 10 ** (z.gain_db / 20))[:, None]
                prev_read[layer] = (z.file, (pos[-1] / SR))
            # level, brightness, envelope
            gain_db = ART_TRIM_DB[fam] + float(nrng.uniform(-0.4, 0.4))
            amp = level_amp(ds) * 10 ** (gain_db / 20)
            buf = tilt(buf, hi_gain_db(ds, fam), tilt_fc(e.pitch), 2)
            env = np.ones(n_seg)
            if i == 0:
                att = float(e.params.get("attack", 0.012 if e.articulation == "marcato" else 0.005))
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
            if e.articulation == "marcato" and i == 0:
                self._marcato_accent(buf, env, ts - s_t, e, part, nrng)
            buf *= (amp * env)[:, None]
            if e.articulation == "marcato" and i == 0:
                self._marcato_spic(buf, e, part, nrng)
            mix_into(out, buf, int(round(s_t * SR)))

    # ---- marcato: sustain body + a spiccato bite + accent envelope ------------------------------------
    @staticmethod
    def _marcato_accent(buf, env, t, e, part, rng):
        t = np.maximum(t, 0.0)
        acc = 1.0 + 0.5 * np.exp(-t / 0.10)                       # +3.5 dB bite, gone by ~0.35 s
        body = 0.75 + 0.25 * np.exp(-t / 0.30)                    # then the bow eases off: -2.5 dB after ~1 s
        env *= acc * body

    def _marcato_spic(self, buf, e, part, rng):
        d = float(np.clip(e.velocity / 127.0 * (e.expr[0][1] if e.expr else 1.0), 0.0, 1.0))
        p = float(min(e.pitch, 88))
        ws = layer_weights(np.array([d]), SHORT_LAYER_POS)
        for layer in ("v1", "v2"):
            w = float(ws[layer][0])
            if w < 1e-3:
                continue
            z = self._zone("spic", layer, p, part)
            rr = int(rng.integers(0, 2))
            z = next((q for q in ZONES["spic"] if q.key == z.key and q.layer == layer and q.rr == rr), z)
            src = z.audio()
            nn = min(len(buf), int(0.5 * SR))
            step = np.full(nn, 2.0 ** ((e.pitch - z.root) / 12.0))
            y = vresample(src, positions(step, 0.0))
            y *= release_shape(nn, 3.0)[:, None] ** 0.5
            g = w * 10 ** ((z.gain_db + ART_TRIM_DB["spic"] + MARCATO_BITE_DB) / 20) * float(level_amp(np.array([d]), True)[0])
            buf[:nn] += y * g

    # ---- one-shots ------------------------------------------------------------------------------------
    def _render_short(self, out, e: NoteEvent, idx: int, seed: int, rr_state: dict) -> None:
        fam = FAMILY[e.articulation]
        part = self._part_of(e)
        nrng = np.random.default_rng([seed, idx, _crc(part, fam)])
        d0 = float(np.clip(e.velocity / 127.0 * (e.expr[0][1] if e.expr else 1.0), 0.0, 1.0))
        ws = layer_weights(np.array([d0]), SHORT_LAYER_POS)
        fade = SHORT_FADE[fam]
        max_len = float(np.clip(e.params.get("hold", SHORT_MAX[fam]), 0.05, self.tail - fade - 0.02))
        n_note = int((max_len + fade) * SR)
        buf = np.zeros((n_note, 2))
        cents = float(e.params.get("detune", 0.0)) + float(nrng.uniform(-1.5, 1.5))
        for layer in ("v1", "v2"):
            w = float(ws[layer][0])
            if w < 1e-3:
                continue
            z = self._pick_rr(fam, layer, float(e.pitch), part, rr_state, nrng)
            self.used.append((idx, fam, layer, z.file))
            src = z.audio()
            step = 2.0 ** ((e.pitch - z.root + cents / 100.0) / 12.0)
            start = float(nrng.uniform(0.0, 0.003)) * SR
            avail = int((len(src) - start) / step) - 64
            nn = max(0, min(n_note, avail))
            if nn <= 0:
                continue
            y = vresample(src, positions(np.full(nn, step), start))
            buf[:nn] += y * (w * 10 ** (z.gain_db / 20))
        gain_db = ART_TRIM_DB[fam] + float(nrng.uniform(-0.5, 0.5))
        amp = float(level_amp(np.array([d0]), short=True)[0]) * 10 ** (gain_db / 20)
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            tt = np.arange(n_note) / SR
            ex = np.interp(np.minimum(tt, e.duration), pts[:, 0], pts[:, 1]) / max(pts[0, 1], 1e-3)
            buf *= ex[:, None]
        buf = tilt(buf, np.full(n_note, float(hi_gain_db(np.array([d0]), fam)[0])), tilt_fc(e.pitch), 2)
        nf = int(fade * SR)
        buf[n_note - nf:] *= release_shape(nf, 4.0)[:, None]
        jitter = float(nrng.uniform(0.0, 0.008))      # divisi players never pluck / bounce quite together
        mix_into(out, buf * amp, int(round((e.start + jitter) * SR)))

    def _pick_rr(self, fam, layer, pitch, part, rr_state, rng) -> Zone:
        """Round robin over 4 takes: the 2 recorded round robins of the nearest sample + the 2 of the
        neighbouring sample (when it is within 3.5 semitones), never the same take twice in a row."""
        zs = [z for z in ZONES[fam] if z.layer == layer]
        keys = sorted({z.key for z in zs}, key=lambda k: (abs(k - pitch), k))
        own = sorted([z for z in zs if z.key == keys[0]], key=lambda z: z.rr)
        nb = sorted([z for z in zs if z.key == keys[1]], key=lambda z: z.rr) if (
            len(keys) > 1 and abs(keys[1] - pitch) <= 3.5) else []
        pool = [z for pair in zip(own, nb) for z in pair] if nb else own     # own0, nb0, own1, nb1
        # a fixed cycle per pitch; violins II run it half a cycle later, so two sections playing the same
        # rhythm in unison always sound different takes (never the same file twice: no comb filtering)
        key = (fam, layer, round(pitch))
        k = rr_state.get(key, 0)
        rr_state[key] = k + 1
        off = len(pool) // 2 if part == 2 else 0
        return pool[(k + off) % len(pool)]


INSTRUMENTS = {"violins": lambda **kw: Violins(**kw)}
