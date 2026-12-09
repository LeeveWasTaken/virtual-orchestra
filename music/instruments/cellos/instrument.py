"""Cello section (`cellos`) for the GRAVELUCK orchestra, built on VSCO 2 CE cello-ensemble samples (CC0).

Articulations: sustain, legato, staccato (spiccato), pizzicato, tremolo. See README.md for ranges, params,
measurements and the self-critique. Calibration data (tuning, alignment, levels) lives in calibration.json,
written by cellos_calibrate.py.

How a note is played (render_notes, adapted from core.sampler.Sampler.render_notes; copied, not edited):
  1. dynamic d(t) = velocity/127 * expr(t); level = slope * (d - 96/127) dB (26 dB/unit below velocity 96,
     20 above), so velocity 96 is the calibrated -20 LUFS reference and the curve is linear in dB.
  2. two recorded dynamic layers ('p' and 'f' files) are crossfaded with equal power around d(t) (timbre
     follows a crescendo continuously); a first-order high shelf darkens below mp and adds bite at ff.
     Short notes play ONE layer per note, drawn with the equal-power weights as probabilities (no smeared
     double attacks).
  3. every zone is played at its measured pitch (YIN tuning, per file), aligned on its measured onset:
     short notes put their perceptual attack time exactly on the event start (the faint bow scrape before it
     sounds up to 45 ms early, per zone), so a spiccato ostinato locks to the grid; sustained notes start
     where their energy starts.
  4. short notes: each rendered note's perceptual attack is measured and placed exactly on the event start
     (the calibrated per-file alignment, corrected by at most 15 ms for transposition and tone);
     round robin over the file's own RRs plus the nearest neighbouring zone, never the same
     sample twice in a row, plus small deterministic variation of level, tuning, brightness and attack trim;
     a later short note re-bows/re-plucks and chokes the previous one's ring (pizz: same pitch only).
  5. long notes beyond the recorded sustain are extended by random-point splicing of the sample's stable,
     level-flattened region (equal-power joins, no loop period: no pulsing).
  6. legato (articulation 'legato' or params.legato, start within 40 ms of the previous note's end): the
     new note enters past its attack and its recorded start accent, with an 80 ms equal-power crossfade
     against the old one.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(HERE.parents[1]))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core import SR  # noqa: E402
from core.dsp import mix_into, raised_cosine, release_curve  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.paths import cache_dir  # noqa: E402
from core.resample import resample  # noqa: E402
from core.sampler import CTRL, ArtSpec, Sampler, Zone  # noqa: E402
from core.samples import load_sample  # noqa: E402
from cellos_dsp import attack_points, flatten_region, splice_extend, tame_accent, tilt  # noqa: E402
from cellos_samples import inventory  # noqa: E402

CAL_PATH = HERE / "calibration.json"
D_REF = 96.0 / 127.0
LOWEST = 36
_AUDIO: dict[str, np.ndarray] = {}      # sample audio per zone key (process-wide; sus/trem memory-mapped)
_PREP_VERSION = "v3"                     # bump when the preprocessing changes
FILE_FADE = int(0.0008 * SR)             # samples: ramp over the file's own first 0.8 ms (31 files start hot)


@dataclass
class CZone(Zone):
    key: str = ""
    fam: str = ""
    nominal: int = 60          # sounding MIDI key of the file (zone centre)
    align: float = 0.0         # alignment point in the file (s)
    attack_end: float = 0.1    # s in the file: the attack is over (legato entries start after it)
    loop_a: float = 0.0        # stable sustain region (s in the file) used for splicing long notes
    loop_b: float = 0.0
    sus_db: float = -30.0
    accent_db: float = 0.0
    accent_end: float = 0.0    # s in the file: the recorded start accent is over


@dataclass
class CArt(ArtSpec):
    fam: str = "sus"
    short: bool = False
    preroll: float = 0.004       # s of file kept before the energy start (silence before the sound)
    gate_min: float = 0.0        # short notes: sounding length = clip(duration, gate_min, gate_max)
    gate_max: float = 1e9
    choke_delay: float = 0.02    # a later short note chokes this one: fade starts this long after its start
    choke_fade: float = 0.06
    choke_same_pitch: bool = False
    legato_xf: float = 0.10      # s, equal-power crossfade at a legato junction
    var_level_db: float = 0.0    # per-note random variation (std); short notes only
    var_cents: float = 0.0
    var_tilt_db: float = 0.0
    var_trim: float = 0.0        # s, random extra trim of the pre-onset part (attack shape varies, timing not)
    rr_neighbors: bool = False   # borrow the nearest neighbouring zone as an extra round robin
    tilt_lo_db: float = -7.0     # high-shelf gain at d = 0 (darker when soft) ...
    tilt_knee: float = 0.5       # ... reached linearly below this dynamic
    tilt_hi_db: float = 2.0      # high-shelf gain at d = 1 (bite at ff) ...
    tilt_hi_knee: float = 0.85   # ... above this dynamic
    tilt_fc: float = 1800.0
    dyn_hi_db: float = 20.0      # level slope above velocity 96 (dB per unit of d); below it: dyn_range_db
    layer_pos: dict = field(default_factory=lambda: {"p": 0.30, "f": 0.85})


def load_calibration(path: Path = CAL_PATH) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def build_zones(fam: str, cal: dict, spec: CArt, calibrating: bool = False) -> list[CZone]:
    """Zones of one articulation family. Each dynamic layer covers the keyboard on its own (split at the
    midpoints between its roots); the lowest zone of a layer reaches at most 2 semitones below its root
    when it is not the instrument's lowest note (the other layer covers the rest)."""
    infos = [s for s in inventory() if s.fam == fam and cal["samples"][s.key]["use"]]
    zones = []
    for layer in ("p", "f"):
        ls = [s for s in infos if s.layer == layer]
        roots = sorted({cal["samples"][s.key]["root"] for s in ls})
        for s in ls:
            c = cal["samples"][s.key]
            r = c["root"]
            i = roots.index(r)
            lo = (roots[i - 1] + r) / 2 if i > 0 else (r - 2 if r > LOWEST else 0)
            hi = (roots[i + 1] + r) / 2 if i < len(roots) - 1 else 127
            z = CZone(path=s.path, root=r + c["cents"] / 100.0, lokey=lo, hikey=hi, layer=spec.layer_pos[layer],
                      gain_db=0.0 if calibrating else float(c.get("gain_db", 0.0)), rr=s.rr,
                      start=c["energy_start"] - spec.preroll, key=s.key, fam=fam, nominal=r, align=c["align"])
            if fam in ("sus", "trem"):
                z.attack_end = c["attack_end"]
                z.loop_a, z.loop_b = c["loop"]
                z.sus_db, z.accent_db, z.accent_end = c["sus_db"], c["accent_db"], c["accent_end"]
            zones.append(z)
    return zones


class Cellos(Sampler):
    id = "cellos"
    name = "Cello section"
    family = "strings"
    ranges = {"sustain": (36, 79), "legato": (36, 79), "staccato": (36, 79), "pizzicato": (36, 79),
              "tremolo": (36, 79)}
    max_polyphony = 3
    tail = 3.0

    def __init__(self, calibration: dict | None = None, **options):
        super().__init__(**options)
        cal = calibration if calibration is not None else load_calibration()
        calibrating = calibration is not None and "gain_db" not in next(iter(cal["samples"].values()))
        sus = CArt(zones=[], fam="sus", attack=0.003, release=0.40, release_shape=4.5, dyn_range_db=26.0,
                   preroll=0.004, legato_xf=0.08, tilt_lo_db=-10.0, tilt_knee=0.55, tilt_fc=1200.0)
        trem = CArt(zones=[], fam="trem", attack=0.003, release=0.35, release_shape=4.5, dyn_range_db=24.0,
                    preroll=0.004, tilt_lo_db=-10.0, tilt_knee=0.55, tilt_fc=1200.0)
        spic = CArt(zones=[], fam="spic", short=True, one_shot=True, attack=0.002, release=0.20, release_shape=3.0,
                    gate_min=0.10, gate_max=0.40, choke_delay=0.02, choke_fade=0.06, dyn_range_db=24.0,
                    dyn_hi_db=16.0, preroll=0.003, var_level_db=0.5, var_cents=0.8, var_tilt_db=0.6,
                    var_trim=0.0015, rr_neighbors=True, layer_pos={"p": 0.35, "f": 0.80},
                    tilt_lo_db=-12.0, tilt_knee=0.6, tilt_hi_db=3.0, tilt_hi_knee=0.8, tilt_fc=1500.0)
        pizz = CArt(zones=[], fam="pizz", short=True, one_shot=True, attack=0.001, release=0.30, release_shape=3.0,
                    gate_min=2.5, gate_max=2.5, choke_delay=0.015, choke_fade=0.08, choke_same_pitch=True,
                    dyn_range_db=24.0, dyn_hi_db=10.0, preroll=0.003, var_level_db=0.5, var_cents=0.8,
                    var_tilt_db=0.5, var_trim=0.0015, rr_neighbors=True, layer_pos={"p": 0.35, "f": 0.80},
                    tilt_lo_db=-18.0, tilt_knee=0.65, tilt_hi_db=4.0, tilt_hi_knee=0.75, tilt_fc=400.0)
        for spec in (sus, trem, spic, pizz):
            spec.zones = build_zones(spec.fam, cal, spec, calibrating)
        spic.gain_db = float(cal.get("art_gain_db", {}).get("staccato", 0.0))
        pizz.gain_db = float(cal.get("art_gain_db", {}).get("pizzicato", 0.0))
        self.arts = {"sustain": sus, "legato": sus, "tremolo": trem, "staccato": spic, "pizzicato": pizz}
        self._zone_by_key = {z.key: z for spec in (sus, trem, spic, pizz) for z in spec.zones}
        self._rr_state: dict = {}

    # ---- levels and tone --------------------------------------------------------------------------
    def dyn_gain_db(self, d, spec):
        x = np.clip(d, 0.0, 1.0) - D_REF
        return np.where(x < 0, spec.dyn_range_db * x, spec.dyn_hi_db * x)

    @staticmethod
    def tilt_db(d: np.ndarray, spec: CArt) -> np.ndarray:
        lo = spec.tilt_lo_db * np.clip((spec.tilt_knee - d) / spec.tilt_knee, 0, 1)
        hi = spec.tilt_hi_db * np.clip((d - spec.tilt_hi_knee) / (1 - spec.tilt_hi_knee), 0, 1)
        return lo + hi

    # ---- sample audio -----------------------------------------------------------------------------
    @staticmethod
    def audio(z: CZone) -> np.ndarray:
        """The zone's file at 48 kHz. Sustained families are preprocessed once: the start accents of the
        recordings tamed (trem 'f' files begin 8-15 dB hot, loud sustains 3-6 dB: kept to +2.5 / +2 dB, a
        natural weight without re-accenting every note), slow swells of the stable sustain region flattened
        (so splices and long notes do not pulse). The result is cached on disk (music/.cache/cellos/, git-
        ignored) and memory-mapped, so a long render keeps only the pages it plays in RAM."""
        x = _AUDIO.get(z.key)
        if x is not None:
            return x
        if z.fam not in ("sus", "trem"):
            x = load_sample(z.path)
        else:
            st = Path(z.path).stat()
            sig = f"{_PREP_VERSION}|{Path(z.path).resolve()}|{st.st_size}|{int(st.st_mtime)}|{SR}|{z.fam}|"                   f"{z.sus_db:.3f}|{z.accent_db:.3f}|{z.loop_a:.4f}|{z.loop_b:.4f}"
            cpath = cache_dir("cellos") / (hashlib.sha1(sig.encode()).hexdigest()[:20] + ".npy")
            if not cpath.exists():
                raw = load_sample.__wrapped__(z.path)      # bypass core's in-RAM LRU: we keep our own copy
                if z.fam == "trem" and z.accent_db > 3.0:
                    raw = tame_accent(raw, z.sus_db, allow_db=2.5)
                elif z.fam == "sus" and z.accent_db > 2.0:
                    raw = tame_accent(raw, z.sus_db, allow_db=2.0)
                raw = np.ascontiguousarray(flatten_region(raw, z.loop_a, z.loop_b, amount=0.6), dtype=np.float32)
                tmp = cpath.with_suffix(f".{os.getpid()}.tmp.npy")
                np.save(tmp, raw)
                try:
                    os.replace(tmp, cpath)
                except OSError:
                    tmp.unlink(missing_ok=True)
            x = np.load(cpath, mmap_mode="r")
        _AUDIO[z.key] = x
        return x

    def play(self, z: CZone, spec: CArt, pos0: float, step: float, n_out: int, rng) -> np.ndarray:
        x = self.audio(z)
        need = int(pos0 * SR + n_out * step) + 64
        if spec.fam in ("sus", "trem") and need > int(z.loop_b * SR):
            x = splice_extend(x, need, int(z.loop_a * SR), int(z.loop_b * SR), rng)
        elif need > len(x):
            x = np.concatenate([x, np.zeros((need - len(x), 2), dtype=np.float32)])
        return resample(x, step, out_len=n_out, start=pos0 * SR)

    # ---- round robin ------------------------------------------------------------------------------
    def choose(self, spec: CArt, zs: list[CZone], lv: float, pitch: float, rng) -> CZone:
        pool = [z for z in zs if abs(z.layer - lv) < 1e-6]
        best = min(abs(z.nominal - pitch) for z in pool)
        own = sorted([z for z in pool if abs(z.nominal - pitch) <= best + 1e-6], key=lambda z: (z.nominal, z.rr))
        nbrs: list[CZone] = []
        if spec.rr_neighbors and len(own) < 3:
            keys = {z.key for z in own}
            others = [z for z in spec.zones if abs(z.layer - lv) < 1e-6 and z.key not in keys
                      and abs(z.nominal - pitch) <= 3.0]
            if others:
                dn = min(abs(z.nominal - pitch) for z in others)
                nbrs = sorted([z for z in others if abs(z.nominal - pitch) <= dn + 1e-6], key=lambda z: (z.nominal, z.rr))
        key = (spec.fam, round(lv, 3), round(float(pitch), 2))
        st = self._rr_state.get(key)
        if st is None:
            st = {"order": [], "pos": 0, "last": None, "nb": int(rng.integers(0, 1 << 16))}
            self._rr_state[key] = st
        if st["pos"] >= len(st["order"]):
            # one cycle = every own round robin once (+ one neighbour, rotating), shuffled, no repeat across cycles
            cyc = [z.key for z in own]
            if nbrs:
                cyc.append(nbrs[st["nb"] % len(nbrs)].key)
                st["nb"] += 1
            order = [cyc[k] for k in rng.permutation(len(cyc))]
            if len(order) > 1 and order[0] == st["last"]:
                order[0], order[1] = order[1], order[0]
            st["order"], st["pos"] = order, 0
        k = st["order"][st["pos"]]
        st["pos"] += 1
        st["last"] = k
        return self._zone_by_key[k]

    # ---- note structure -----------------------------------------------------------------------------
    def _legato_links(self, notes):
        N = len(notes)
        ends = np.array([e.end for e in notes])
        starts = np.array([e.start for e in notes])
        fam = [self.arts[e.articulation].fam for e in notes]
        connected = np.zeros(N, dtype=bool)
        xout = np.zeros(N, dtype=bool)
        for i, e in enumerate(notes):
            if fam[i] != "sus" or not self.is_legato(e):
                continue
            near = np.nonzero((np.abs(ends - e.start) < 0.04) & (starts < e.start - 0.02))[0]
            near = [j for j in near if fam[j] == "sus"]
            if near:
                connected[i] = True
                xout[near] = True
        return connected, xout

    def _chokes(self, notes):
        N = len(notes)
        starts = np.array([e.start for e in notes])
        res: list[float | None] = [None] * N
        for i, e in enumerate(notes):
            spec = self.arts[e.articulation]
            if not spec.short:
                continue
            j = int(np.searchsorted(starts, e.start + 0.03))
            horizon = e.start + spec.gate_max + spec.release
            while j < N and starts[j] < horizon:
                f = notes[j]
                if self.arts[f.articulation].fam == spec.fam and (not spec.choke_same_pitch or abs(f.pitch - e.pitch) < 0.5):
                    res[i] = float(starts[j] - e.start)
                    break
                j += 1
        return res

    # ---- rendering --------------------------------------------------------------------------------------
    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        self._rr_state = {}
        connected, xout = self._legato_links(notes)
        chokes = self._chokes(notes)
        for i, e in enumerate(notes):
            nrng = np.random.default_rng(int(rng.integers(0, 2 ** 62)))
            buf, off = self.render_note(e, bool(connected[i]), bool(xout[i]), chokes[i], nrng, rng)
            mix_into(out, buf, int(round((e.start - off) * SR)))
        return out

    def render_note(self, e: NoteEvent, connected: bool, xout: bool, choke: float | None, nrng, rng):
        spec: CArt = self.arts[e.articulation]
        novar = bool(e.params.get("_novar"))

        def var(sd):
            return 0.0 if novar or sd <= 0 else float(np.clip(nrng.normal(0, sd), -2 * sd, 2 * sd))
        v_lvl, v_cents, v_tilt = var(spec.var_level_db), var(spec.var_cents), var(spec.var_tilt_db)
        v_trim = 0.0 if novar or spec.var_trim <= 0 else float(nrng.uniform(0, spec.var_trim))
        cents = float(e.params.get("detune", 0.0)) + v_cents

        # zones and layers
        forced = e.params.get("_zone")
        if forced:
            zs = [self._zone_by_key[forced]]
        else:
            zs = self.candidates(spec, e.pitch)
        levels = self.layers(zs)
        chosen = [self.choose(spec, zs, lv, e.pitch, rng) if not forced else zs[0] for lv in levels]
        # (both layers advance their round-robin cycles even when a short note sounds only one of them)
        steps = [2.0 ** ((e.pitch + cents / 100.0 - z.root) / 12.0) for z in chosen]

        # timeline (seconds relative to the event start)
        if spec.short:
            gate = float(np.clip(e.duration, spec.gate_min, spec.gate_max))
            end = gate + spec.release
            t_choke = None
            if choke is not None and choke + spec.choke_delay < end:
                t_choke = choke + spec.choke_delay
                end = min(end, t_choke + spec.choke_fade)
        else:
            gate = e.duration
            end = gate + (spec.legato_xf if xout else spec.release)
            t_choke = None
        # each layer's alignment point sits `lead` output-seconds into its audio; the note buffer starts at the
        # event start minus the largest lead, every layer is placed so its alignment point hits the event start
        leads = [0.0 if connected else (z.align - z.start - v_trim) / st for z, st in zip(chosen, steps)]
        pre = max(leads)
        n_note = int(np.ceil((pre + end) * SR)) + 1

        # dynamics at control rate, on the note's own clock
        nb = n_note // CTRL + 2
        tb = np.arange(nb) * CTRL / SR - pre
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            ex = np.interp(np.clip(tb, 0.0, e.duration), pts[:, 0], pts[:, 1])
        else:
            ex = np.ones(nb)
        d = np.clip(float(e.velocity) / 127.0 * ex, 0.005, 1.0)
        if forced:
            weights = [np.ones_like(d)]
        elif spec.short and len(levels) > 1:
            # short notes: ONE recording per note. Crossfading a fast and a slow attack smears the stroke
            # (a 10-20 ms flam); instead the layer is drawn with the equal-power weights as probabilities,
            # so the p/f mix of a passage follows velocity while every single attack stays clean
            w0 = np.array([w[0] for w in self._layer_weights(d[:1], levels, True)]) ** 2
            pick = int(np.searchsorted(np.cumsum(w0 / w0.sum()), nrng.uniform(0, 1)))
            pick = min(pick, len(levels) - 1)
            weights = [np.ones_like(d) if j == pick else np.zeros_like(d) for j in range(len(levels))]
        else:
            weights = self._layer_weights(d, levels, spec.xfade_layers)
        level_db = self.dyn_gain_db(d, spec) + spec.gain_db + v_lvl
        xs = np.arange(n_note)
        buf = np.zeros((n_note, 2), dtype=np.float64)
        for w, z, step, lead in zip(weights, chosen, steps, leads):
            if w.max() < 1e-3:
                continue
            if connected:     # enter past the attack AND the recorded start accent: a slur, not a new stroke
                pos0 = max(z.attack_end, z.accent_end, z.align + 0.05) + 0.08
            else:
                pos0 = z.start + v_trim
            o = int(round((pre - lead) * SR))
            y = self.play(z, spec, pos0, step, n_note - o, nrng).astype(np.float64)
            if pos0 * SR < FILE_FADE:
                # the note plays from the very start of the file (the pre-roll reaches before it); many VSCO
                # files are trimmed so tightly that their first sample is already -17..-40 dB under the peak:
                # ramp the file's first 0.8 ms in (raised cosine in file time) so the note starts from silence
                k = min(len(y), int(np.ceil((FILE_FADE - pos0 * SR) / step)) + 2)
                fpos = pos0 * SR + np.arange(k) * step
                y[:k] *= (0.5 - 0.5 * np.cos(np.pi * np.clip(fpos / FILE_FADE, 0.0, 1.0)))[:, None]
            g = w * 10.0 ** ((level_db + z.gain_db) / 20.0)
            buf[o:] += y * np.interp(xs[o:], (tb + pre) * SR, g)[:, None]

        # tone: darker when soft, a little bite at ff (+ per-note variation for short notes)
        hf = self.tilt_db(d, spec) + v_tilt
        buf = tilt(buf, np.interp(xs, (tb + pre) * SR, hf), spec.tilt_fc)

        # short notes: measure this note's own perceptual attack time and put it exactly on the event start.
        # The calibrated per-file alignment is right at the file's own key; transposition (in-between keys,
        # borrowed neighbour zones), the tone shelf and the attack-trim variation move it by a few ms.
        if spec.short and not connected and not e.params.get("_noalign"):
            ap = attack_points(buf, 0.0, min(n_note / SR, pre + 0.45))
            if np.isfinite(ap["pat"]):
                pre += float(np.clip(ap["pat"] - pre, -0.015, 0.015))

        # envelope
        env = np.ones(n_note)
        if connected:
            a = max(1, int(spec.legato_xf * SR))
            k = min(a, n_note)
            env[:k] = np.sin(0.5 * np.pi * (np.arange(k) + 0.5) / a)
        else:
            a = max(1, int(spec.attack * SR))
            k = min(a, n_note)
            env[:k] = raised_cosine(a, True)[:k]
        g0 = min(n_note, int(round((pre + gate) * SR)))
        r = n_note - g0
        if r > 0:
            if xout and not spec.short:
                xf = max(1, int(spec.legato_xf * SR))
                tt = np.arange(r)
                env[g0:] *= np.where(tt < xf, np.cos(0.5 * np.pi * (tt + 0.5) / xf), 0.0)
            else:
                env[g0:] *= release_curve(r, spec.release_shape)
        if t_choke is not None:
            c0 = int(round((pre + t_choke) * SR))
            cf = max(1, int(spec.choke_fade * SR))
            if c0 < n_note:
                seg = env[c0:]
                fade = np.zeros(len(seg))
                m = min(cf, len(seg))
                fade[:m] = raised_cosine(cf, False)[:m]
                env[c0:] = seg * fade
        buf *= env[:, None]
        return buf, pre


INSTRUMENTS = {"cellos": lambda **kw: Cellos(**kw)}
