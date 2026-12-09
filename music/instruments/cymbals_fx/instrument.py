"""GRAVELUCK orchestra: cymbals (clash, suspended, bell, tam-tam, gong) and cinematic fx (riser, reverse
swell, impact, iron impact, downlifter). Key-mapped (unpitched) instruments, see CONTRACT.md section 4 and
README.md in this folder.

    from core.registry import create
    cym = create("cymbals"); fx = create("fx")
    audio = cym.render([NoteEvent(51, 0.0, 2.5, 96, "swell"), NoteEvent(49, 2.5, 0.5, 110, "hit")])

Velocity changes level (40*log10(v/96) dB around the -20 LUFS reference) AND brightness (the player picks
the next brighter recorded layer and darkens it with a high shelf down to the played velocity; the shelf's
loudness loss is compensated from the zone's measured K-weighted spectrum, so loudness follows velocity
smoothly while timbre changes).
"""
from __future__ import annotations

import json
import sys
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _p in (str(HERE.parents[1]), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import numpy as np

from core import SR
from core.dsp import butter, mix_into, raised_cosine
from core.instrument import Instrument
from core.reverb import convolve, hall_ir
from core.sampler import ArtSpec, Sampler

import cymbals_fx_catalog as cat
import cymbals_fx_synth as syn
from cymbals_fx_dsp import (CUT_STEPS, apply_shelf, end_fade, gate_tail, kweight_loss_db, kweighted_power, level_db,
                            limit, place_peak, prepared, prepend_loop, swell_shape, tail_fit)

CAL = json.loads((HERE / "calibration.json").read_text(encoding="utf-8")) if (HERE / "calibration.json").exists() else {"zones": {}, "key_trim_db": {}}

KEYMAP_CYMBALS = {
    49: {"name": "clash cymbals a2 (crash)", "arts": ("hit", "choke"),
         "notes": "choke: rings for the note's duration, then is damped (~0.3 s to silence); also damps earlier clashes still ringing"},
    51: {"name": "suspended cymbal, soft mallets", "arts": ("hit", "roll", "swell"),
         "notes": "roll lasts the duration (expr = crescendo/diminuendo, layers morph); swell = roll crescendo whose peak is the event END"},
    53: {"name": "suspended cymbal bell (ping, tuned to A5)", "arts": ("hit",), "notes": ""},
    52: {"name": "tam-tam", "arts": ("hit", "swell"), "notes": "slow broadband bloom (~0.3-0.5 s); swell = mallet-roll crescendo peaking at the event END"},
    54: {"name": "gong (low partial tuned to D3)", "arts": ("hit",), "notes": ""},
}
KEYMAP_FX = {
    60: {"name": "riser", "arts": ("swell",), "notes": "noise sweep + Shepard rise on D/A + tremolo, peaks at the event END"},
    61: {"name": "reverse swell", "arts": ("swell",), "notes": "reversed cymbal + its reversed hall bloom, peaks at the event END"},
    36: {"name": "cinematic impact", "arts": ("hit",), "notes": "sub boom D2->D1 + taiko/bass drum body + noise crack + short hall bloom; one-shot"},
    38: {"name": "iron impact", "arts": ("hit",), "notes": "anvil + iron clank + a D-minor bell ring (D3 D4 F4 A4 D5 ...); one-shot"},
    40: {"name": "downlifter / whoosh down", "arts": ("hit",), "notes": "falling noise + falling D/A Shepard + D5->D3 glide; length = duration"},
}

MAX_CUT_DB = 20.0          # strongest velocity darkening (high shelf at 2.5 kHz)
RESTRIKE_DB = 4.0          # a new stroke on a still-ringing plate takes this much of the old ring away
VOICE_CEIL_DB = -3.5       # per-voice transient ceiling (single note at velocity 127: peak <= -3 dBFS)
VOICE_RELEASE = 0.010      # v4: 80 -> 10 ms, the ceiling only touches the strike, not the ring after it
BUS_CEIL_DB = -2.0         # output ceiling: loudest chord < -1 dBFS and true peak < -0.5 dBTP with margin (inter-sample overs ~0.9 dB)
CTRL = 64


class Zone:
    def __init__(self, zd: dict, cal: dict):
        self.zd, self.cal = zd, cal
        self.lib, self.rel, self.layer, self.rr, self.kind = zd["lib"], zd["rel"], zd["layer"], zd["rr"], zd["kind"]
        self.hp = zd.get("hp")
        self.shift = cal.get("shift", 0.0)
        self.gain_db = cal.get("gain_db", 0.0)
        self.onset = cal.get("onset", 0.0)
        self.end = cal.get("end", 1e9)
        self.bands = tuple(cal.get("bands", [1.0]))
        self.hf = cal.get("hf_db", 0.0)
        self.peak_t = cal.get("peak_t", 0.0)
        self.shelf_hz = zd.get("shelf_hz", 2500.0)
        self.bright = zd.get("bright")
        self.cen_table = cal.get("cen_table")

    def cut_for(self, v: float) -> float:
        """Shelf cut (dB) that brings this recording's centroid down to the group's target for velocity v."""
        c_lo, c_hi, _ = self.bright
        target = c_lo * (c_hi / c_lo) ** (float(v) / 127.0)
        tab = np.asarray(self.cen_table)                     # decreasing with the cut
        if target >= tab[0]:
            return 0.0
        if target <= tab[-1]:
            return float(CUT_STEPS[-1])
        return float(np.interp(-target, -tab, np.asarray(CUT_STEPS, dtype=float)))

    def audio(self) -> np.ndarray:
        return prepared(self.lib, self.rel, self.shift, self.hp)

    def release_audio(self) -> np.ndarray:
        return prepared(self.lib, self.zd["release"], self.shift, self.hp)

    def name(self) -> str:
        return Path(self.rel).name


class ZoneSet:
    def __init__(self, group: str):
        self.group = group
        self.zones = [Zone(zd, CAL["zones"].get(cat.zone_id(zd), {})) for zd in cat.GROUPS[group]]
        self.layers = sorted({z.layer for z in self.zones})
        self.hf = {L: float(np.mean([z.hf for z in self.zones if z.layer == L])) for L in self.layers}

    def _rr(self, pool, key, rr_state, rng):
        idx = rr_state.get(key)
        if idx is None:
            idx = int(rng.integers(0, 1 << 16))
        rr_state[key] = idx + 1
        return pool[idx % len(pool)]

    def pick(self, v: float, rr_state: dict, key, rng) -> tuple[Zone, float]:
        """Next brighter layer at/above v (round robin within it) and the shelf cut (dB) that darkens it
        down to v (interpolating the measured HF share between this layer and the one below)."""
        i = next((k for k, L in enumerate(self.layers) if L >= v), len(self.layers) - 1)
        L = self.layers[i]
        pool = sorted([z for z in self.zones if z.layer == L], key=lambda z: z.rr)
        z = self._rr(pool, (self.group, key, L), rr_state, rng)
        if z.bright and z.cen_table:
            return z, z.cut_for(v)
        if v >= L:
            cut = 0.0
        elif i == 0:
            cut = 10.0 * (L - v) / L
        else:
            P = self.layers[i - 1]
            cut = (L - v) / (L - P) * max(0.0, self.hf[L] - self.hf[P])
        return z, float(min(MAX_CUT_DB, cut))


@lru_cache(maxsize=None)
def zoneset(group: str) -> ZoneSet:
    return ZoneSet(group)


def _trim(iid: str, key: int, art: str) -> float:
    return float(CAL.get("key_trim_db", {}).get(f"{iid}:{key}:{art}", 0.0))


def play_zone(z: Zone, cut: float, n_avail: int, max_len: float | None = None) -> np.ndarray:
    """The zone's stroke from its onset to where it meets the noise floor (faded there), darkened by `cut`,
    normalised to -20 LUFS momentary-max (zone gain + shelf loudness compensation), fitted into n_avail."""
    arr = z.audio()
    s0 = int(round(z.onset * SR))
    e0 = min(len(arr), int(round(z.end * SR)))
    if max_len is not None:
        e0 = min(e0, s0 + int(max_len * SR))
    y = np.array(arr[s0: min(e0, s0 + n_avail + int(6 * SR))], dtype=np.float64)
    if len(y) == e0 - s0:
        y = end_fade(y, min(int(1.2 * SR), int(0.3 * len(y))))
    y = tail_fit(y, n_avail)
    y = apply_shelf(y, cut, z.shelf_hz)
    return y * 10 ** ((z.gain_db + kweight_loss_db(z.bands, cut, z.shelf_hz)) / 20.0)


def _layer_weights(p: np.ndarray, levels: list[float]) -> list[np.ndarray]:
    """Equal-power crossfade weights between adjacent layers at positions p (velocity units)."""
    lv = np.asarray(levels, dtype=float)
    if len(lv) == 1:
        return [np.ones_like(p)]
    pc = np.clip(p, lv[0], lv[-1])
    idx = np.clip(np.searchsorted(lv, pc, side="right") - 1, 0, len(lv) - 2)
    frac = (pc - lv[idx]) / (lv[idx + 1] - lv[idx])
    return [np.where(idx == j, np.cos(frac * np.pi / 2), 0.0) + np.where(idx + 1 == j, np.sin(frac * np.pi / 2), 0.0)
            for j in range(len(lv))]


class KeyMapped(Instrument):
    family = "percussion"
    unpitched = True
    KEYMAP: dict = {}

    def problems(self, notes):
        out = super().problems(notes)
        for e in notes:
            if e.articulation not in self.ranges:
                continue
            k = int(round(e.pitch))
            if abs(e.pitch - k) > 1e-6 or k not in self.KEYMAP or e.articulation not in self.KEYMAP[k]["arts"]:
                have = {kk: list(v["arts"]) for kk, v in self.KEYMAP.items()}
                out.append(f"{self.id}: key {e.pitch} has no '{e.articulation}' (key map {have}) at t={e.start:.2f}")
        return out

    def describe(self) -> dict:
        d = super().describe()
        d["keymap"] = {k: {"name": v["name"], "articulations": list(v["arts"])} for k, v in self.KEYMAP.items()}
        return d

    # ---- shared swell player (sample crescendo, peak pinned to the event end) -------------------------
    def swell_from_samples(self, group: str, e, rng, n_avail: int, rr: dict, trim_db: float,
                           cut_scale: float = 12.0) -> np.ndarray:
        zs = zoneset(group)
        D = float(e.duration)
        d_n = int(round(D * SR))

        def cost(z):
            return (z.peak_t - D) if z.peak_t >= D else 2.0 * (D - z.peak_t)
        best = min(cost(z) for z in zs.zones)
        pool = sorted([z for z in zs.zones if cost(z) <= best + 0.6], key=lambda z: (round(cost(z), 3), z.rr))
        z = zs._rr(pool, (group, "swell", round(D, 2)), rr, rng)
        arr = z.audio()
        p_n = int(round(z.peak_t * SR))
        on_n = int(round(z.onset * SR))
        end_n = min(len(arr), int(round(z.end * SR)))
        if d_n - p_n > int(0.6 * SR) - on_n:          # the recording is too short: loop its quiet early roll
            seg_len = int(min(2.0 * SR, max(0.5 * SR, (p_n - on_n) / 3)))
            extra = d_n - p_n + on_n + int(0.3 * SR)
            arr, sh = prepend_loop(arr[:end_n], extra, on_n, seg_len, int(0.25 * SR))
            p_n += sh
            end_n += sh
        n_nat = d_n + (end_n - p_n)
        y = place_peak(arr, p_n, d_n, min(n_nat, n_avail + int(6 * SR)))
        if len(y) == n_nat:
            y = end_fade(y, min(int(1.5 * SR), int(0.25 * (n_nat - d_n))))
        y = tail_fit(y, n_avail)
        cut = cut_scale * (1.0 - e.velocity / 127.0) ** 1.2
        y = apply_shelf(y, cut, z.shelf_hz)
        y = swell_shape(y, d_n)
        g = z.gain_db + trim_db + level_db(e.velocity) + kweight_loss_db(z.bands, cut, z.shelf_hz)
        return y * 10 ** (g / 20.0)


# =========================================================================================== cymbals
class Cymbals(KeyMapped):
    id = "cymbals"
    name = "Cymbals: clash a2, suspended cymbal (+ bell), tam-tam, gong"
    KEYMAP = KEYMAP_CYMBALS
    ranges = {"hit": (49, 54), "choke": (49, 49), "roll": (51, 51), "swell": (51, 52)}
    max_polyphony = 4
    tail = 16.0
    PLATE = {49: "clash", 51: "sus", 53: "sus", 52: "tamtam", 54: "gong"}   # physical instrument per key

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2))
        rr: dict = {}
        voices = []
        for e in notes:
            s = int(round(e.start * SR))
            n_avail = n - s
            k = int(round(e.pitch))
            art = e.articulation
            tr = _trim(self.id, k, art)
            if k == 49:
                z, cut = zoneset("clash").pick(e.velocity, rr, k, rng)
                y = play_zone(z, cut, n_avail)
                if art == "choke":
                    y = self.choke(y, int(round(e.duration * SR)))
            elif k == 51 and art == "hit":
                z, cut = zoneset("sus_hit").pick(e.velocity, rr, k, rng)
                y = play_zone(z, cut, n_avail)
            elif k == 51 and art == "roll":
                y = self.roll(e, rng, n_avail, rr)
            elif k == 51 and art == "swell":
                y = self.swell_from_samples("sus_swell", e, rng, n_avail, rr, 0.0)
            elif k == 53:
                z, cut = zoneset("bell").pick(e.velocity, rr, k, rng)
                y = play_zone(z, cut, n_avail)
            elif k == 52 and art == "hit":
                z, cut = zoneset("tamtam").pick(e.velocity, rr, k, rng)
                y = play_zone(z, cut, n_avail)
            elif k == 52 and art == "swell":
                y = self.swell_from_samples("tamtam_swell", e, rng, n_avail, rr, 0.0)
            elif k == 54:
                z, cut = zoneset("gong").pick(e.velocity, rr, k, rng)
                y = play_zone(z, cut, n_avail)
            else:  # pragma: no cover (problems() rejects these)
                continue
            if art not in ("roll", "swell"):
                y = y * 10 ** ((tr + level_db(e.velocity) + rng.normal(0.0, 0.3)) / 20.0)
            else:
                y = y * 10 ** (tr / 20.0)
            y = limit(y, VOICE_CEIL_DB, release=VOICE_RELEASE)
            voices.append((s, y, self.PLATE[k], e))
        # one plate, several strokes: a new stroke takes some of the old ring; a choke damps the whole pair
        for i, (s, y, plate, e) in enumerate(voices):
            g = np.ones(len(y))
            for (s2, _, plate2, e2) in voices[i + 1:]:
                if plate2 != plate or s2 <= s:
                    continue
                at = s2 - s
                if at < len(y):
                    r = int(0.06 * SR)
                    step = np.ones(len(y) - at)
                    step[: min(r, len(step))] = 1 - (1 - 10 ** (-RESTRIKE_DB / 20)) * raised_cosine(min(r, len(step)), True)
                    step[min(r, len(step)):] = 10 ** (-RESTRIKE_DB / 20)
                    g[at:] *= step
                if e2.articulation == "choke":
                    off = s2 + int(round(e2.duration * SR)) - s
                    if 0 < off < len(y):
                        g[off:] *= self.choke_env(len(y) - off)
            g = np.maximum(g, 10 ** (-12 / 20) * (g > 0))
            mix_into(out, y * g[:, None], s)
        return gate_tail(limit(out, BUS_CEIL_DB))

    # ---- articulations ---------------------------------------------------------------------------------
    @staticmethod
    def choke_env(n: int, tau: float = 0.075) -> np.ndarray:
        t = np.arange(n) / SR
        k = min(n, int(0.015 * SR))
        w = np.ones(n)
        w[:k] = raised_cosine(k, True)
        g = (1 - w) + w * np.exp(-t / tau)
        g[t > 0.6] = 0.0
        f = min(n, int(0.03 * SR))
        i0 = min(n, int(0.57 * SR))
        g[i0: i0 + f] *= raised_cosine(len(g[i0: i0 + f]), False)
        return g

    def choke(self, y: np.ndarray, d_n: int) -> np.ndarray:
        """Hand damping at note-off: highs die first (tau 35 ms), the body a little later (tau 80 ms)."""
        if d_n >= len(y):
            return y
        lo = butter(y, "low", 3000.0, 2)
        hi = y - lo
        m = len(y) - d_n
        lo[d_n:] *= self.choke_env(m, 0.08)[:, None]
        hi[d_n:] *= self.choke_env(m, 0.035)[:, None]
        return (lo + hi)[: d_n + int(0.62 * SR)]

    def roll(self, e, rng, n_avail: int, rr: dict) -> np.ndarray:
        zs = zoneset("sus_roll")
        sets = sorted({z.rr for z in zs.zones})
        sid = zs._rr(sets, ("sus_roll", "set"), rr, rng)
        zones = sorted([z for z in zs.zones if z.rr == sid], key=lambda z: z.layer)
        d_n = max(1, int(round(e.duration * SR)))
        xf = int(0.08 * SR)
        nb = (d_n + xf) // CTRL + 2
        tb = np.arange(nb) * CTRL / SR
        ex = np.interp(np.minimum(tb, e.duration), *np.asarray(e.expr, dtype=float).T) if e.expr else np.ones(nb)
        p = np.clip(e.velocity * ex, 1.0, 127.0)
        w = _layer_weights(p, [z.layer for z in zones])
        lv = 40.0 * np.log10(p / 96.0)
        spec = ArtSpec(zones=[], loop_from=0.3, loop_to=0.92, loop_xfade=0.35)
        roll = np.zeros((d_n + xf, 2))
        idx = np.arange(d_n + xf)
        for j, z in enumerate(zones):
            if w[j].max() < 1e-3:
                continue
            arr = z.audio()
            s0 = int(z.cal["sus_off"] * SR)
            seg = np.asarray(arr[s0: s0 + d_n + xf], dtype=np.float64)
            if len(seg) < d_n + xf:
                seg = Sampler.extend(np.asarray(arr[s0:]), d_n + xf, spec).astype(np.float64)[: d_n + xf]
            gdb = lv + z.gain_db
            g = np.interp(idx, tb * SR, w[j] * 10 ** (gdb / 20.0))
            roll += seg * g[:, None]
        a = min(len(roll), int(0.04 * SR))
        roll[:a] *= raised_cosine(a, True)[:, None]
        roll[d_n:] *= np.sqrt(raised_cosine(xf, False))[:, None]
        # the recorded release where the roll stops, weighted like the roll at note-off
        j_end = min(d_n // CTRL, nb - 1)
        rel_parts = []
        for j, z in enumerate(zones):
            wj = w[j][j_end]
            if wj < 1e-3:
                continue
            r = np.asarray(z.release_audio(), dtype=np.float64)
            r = r[: int(z.cal["rel_end"] * SR)]
            r = end_fade(r, int(0.3 * len(r)))
            rel_parts.append(r * wj * 10 ** ((lv[j_end] + z.cal["rel_gain_db"]) / 20.0))
        n_rel = max([len(r) for r in rel_parts] + [0])
        y = np.zeros((max(d_n + xf, d_n + n_rel), 2))
        y[: d_n + xf] += roll
        fin = np.sqrt(raised_cosine(xf, True))[:, None]
        for r in rel_parts:
            r = r.copy()
            r[:xf] *= fin[: len(r[:xf])]
            y[d_n: d_n + len(r)] += r
        return tail_fit(y, n_avail)


# =========================================================================================== fx
SUB_AMP = 0.11             # v2: 0.20 -> 0.11, the sub was 76 % of the impact's energy (now ~51 %)
CRACK_AMP = 0.24           # v2: 0.08 -> 0.24, the crack/air sat 28-30 dB under the total (now ~17-20 dB)
BODY_DB = 4.0
BD_DB = -2.0
BODY_CEIL_DB = -11.0       # transient glue on the drum body (its recordings have a 16-18 dB crest factor)
BLOOM_DB = -7.0
RING_AMP = 0.05
CLANK_DB = -10.0
ANVIL_DB = -2.0
REV_WET_DB = -4.0


@lru_cache(maxsize=8)
def _reversed_bloom(zid: str) -> tuple[np.ndarray, np.ndarray]:
    """(reversed sound, forward sound), both starting at the stroke's loudest 50 ms (its bloom peak): the
    reversed cymbal + reversed hall tail swells INTO the peak, the forward part leaves it (mirror image)."""
    zd = next(zd for zd in cat.REVERSE_SRC if cat.zone_id(zd) == zid)
    z = Zone(zd, CAL["zones"].get(zid, {}))
    arr = z.audio()
    s0 = int(round((z.onset + z.peak_t) * SR))
    fwd = np.array(arr[s0: int(z.end * SR)], dtype=np.float64)
    fwd = end_fade(fwd, int(1.0 * SR))
    wet = convolve(fwd, hall_ir(2.6)) * 10 ** (REV_WET_DB / 20.0)
    wet[: len(fwd)] += fwd
    return np.ascontiguousarray(wet[::-1]), fwd


class Fx(KeyMapped):
    id = "fx"
    name = "Cinematic fx: riser, reverse swell, impact, iron impact, downlifter"
    family = "fx"
    KEYMAP = KEYMAP_FX
    ranges = {"swell": (60, 61), "hit": (36, 40)}
    max_polyphony = 8
    tail = 6.0

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2))
        rr: dict = {}
        for e in notes:
            s = int(round(e.start * SR))
            n_avail = n - s
            k = int(round(e.pitch))
            tr = _trim(self.id, k, e.articulation)
            v = float(e.velocity)
            if k == 60:
                y = self.normalised(self.synth_bright(syn.riser(e.duration, v, rng), v))
            elif k == 61:
                y = self.reverse(e, rng, rr)
            elif k == 36:
                y = self.impact(e, rng, rr)
            elif k == 38:
                y = self.iron(e, rng, rr)
            elif k == 40:
                y = self.normalised(self.synth_bright(syn.downlifter(e.duration, v, rng), v))
            else:  # pragma: no cover
                continue
            y = tail_fit(y, n_avail)
            y = y * 10 ** ((tr + level_db(v) + (rng.normal(0.0, 0.25) if k in (36, 38) else 0.0)) / 20.0)
            mix_into(out, limit(y, VOICE_CEIL_DB, release=VOICE_RELEASE), s)
        return gate_tail(limit(out, BUS_CEIL_DB))

    @staticmethod
    def normalised(y: np.ndarray, target: float = -20.0) -> np.ndarray:
        """Scale a swell/whoosh so its momentary-max loudness is `target` whatever its duration (v2: a 1 s
        riser was 5 dB quieter than a 7.5 s one); velocity then sets the level around it."""
        from core.analysis import lufs_momentary_max
        return y * 10 ** ((target - lufs_momentary_max(y)) / 20.0)

    @staticmethod
    def synth_bright(y: np.ndarray, v: float) -> np.ndarray:
        """Velocity darkening for the synthesised fx (shelf at 3 kHz, up to 14 dB), loudness-compensated."""
        cut = 14.0 * (1.0 - v / 127.0)
        if cut < 0.05:
            return y
        p0 = kweighted_power(y)
        y2 = apply_shelf(y, cut, 3000.0)
        return y2 * np.sqrt(p0 / max(kweighted_power(y2), 1e-30))

    @staticmethod
    def _reverse_core(z: Zone, D: float, cut: float) -> np.ndarray:
        rev, fwd = _reversed_bloom(cat.zone_id(z.zd))
        d_n = int(round(D * SR))
        post = int(0.7 * SR)
        y = np.zeros((d_n + post, 2))
        seg = rev[-d_n:] if len(rev) >= d_n else rev
        y[d_n - len(seg): d_n] = seg
        t = np.arange(post) / SR
        y[d_n:] += fwd[:post] * np.exp(-t / 0.06)[:, None]          # a soft landing, mirror of the swell
        y[-int(0.05 * SR):] *= raised_cosine(int(0.05 * SR), False)[:, None]
        y = apply_shelf(y, cut, z.shelf_hz)
        return swell_shape(y, d_n, range_db=40.0, gamma=1.3)

    def reverse(self, e, rng, rr) -> np.ndarray:
        zs = zoneset("reverse")
        z = zs._rr(sorted(zs.zones, key=lambda q: q.rr), ("reverse",), rr, rng)
        cut = 12.0 * (1.0 - e.velocity / 127.0) ** 1.2
        return self.normalised(self._reverse_core(z, float(e.duration), cut))

    def impact(self, e, rng, rr) -> np.ndarray:
        v = float(e.velocity)
        L = int(3.0 * SR)
        zb, cb = zoneset("impact_body").pick(v, rr, 36, rng)
        zd, cd = zoneset("impact_bd").pick(v, rr, 36, rng)
        dry = np.zeros((L, 2))
        b = limit(play_zone(zb, cb, L), BODY_CEIL_DB, lookahead=0.002, release=0.06) * 10 ** (BODY_DB / 20.0)
        dry[: len(b)] += b
        d = play_zone(zd, cd, L) * 10 ** (BD_DB / 20.0)
        dry[: len(d)] += d
        dry += syn.noise_crack(v, rng, 3.0) * CRACK_AMP
        bloom = convolve(dry, hall_ir(2.2, 0.03))[: int(4.5 * SR)] * 10 ** (BLOOM_DB / 20.0)
        sub = syn.sub_boom(v, rng, 3.0) * SUB_AMP
        y = np.zeros((int(4.5 * SR), 2))
        y[:L] += dry + sub[:, None]
        y += bloom
        return end_fade(y, int(1.0 * SR))

    def iron(self, e, rng, rr) -> np.ndarray:
        v = float(e.velocity)
        L = int(5.5 * SR)
        y = np.zeros((L, 2))
        za, ca = zoneset("anvil").pick(v, rr, 38, rng)
        a = play_zone(za, ca, L) * 10 ** (ANVIL_DB / 20.0)
        y[: len(a)] += a
        zc, _ = zoneset("clank").pick(100, rr, 38, rng)
        c = play_zone(zc, 12.0 * (1.0 - v / 127.0), L) * 10 ** (CLANK_DB / 20.0)
        y[: len(c)] += c
        y += syn.iron_ring(v, rng, 5.5) * RING_AMP
        return y


INSTRUMENTS = {"cymbals": lambda **kw: Cymbals(**kw), "fx": lambda **kw: Fx(**kw)}
KEYMAP = {"cymbals": {k: list(v["arts"]) for k, v in KEYMAP_CYMBALS.items()},
          "fx": {k: list(v["arts"]) for k, v in KEYMAP_FX.items()}}
