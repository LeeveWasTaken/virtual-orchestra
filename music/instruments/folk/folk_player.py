"""The folk instruments: kalimba, mbira, dan tranh, folk harp, psaltery, strumstick, balafon (VCSL, see folk_takes.py).

One player for all of them. A note is ONE recorded take of the nearest tine / string / bar ("source"), read at the
rate that puts it on the note's pitch (the take's measured pitch is its root, so every note is in tune at A4 = 440
whatever the instrument's own tuning), normalised to -20 LUFS and then:

  * level       dyn_db(d), d = velocity/127 (x expr at the stroke): S_LO dB per unit d below velocity 96, S_HI
                above (a harder pluck adds brightness more than level; the single-note peak stays under -3 dBFS).
  * timbre      the recorded layer nearest to d (crossover dithered by +-0.04 so repeated notes near it vary),
                plus a high shelf of TILT_DB x (d - layer position) above SHELF_RATIO x f0. The shelf's own
                K-weighted loudness change is taken out again (from the take's spectrum), so velocity alone sets
                the level and loudness never steps down where the layer changes.
  * repeats     the same pitch again alternates between the nearest source and the second-nearest when that one
                is within RR_SPAN semitones (a real other string, shifted; the Kenyan kalimba and the mbiras have
                twin tines), and every stroke gets a seeded variation: +-0.25 dB, +-0.6 dB of tilt and a small
                comb (the finger or mallet never lands on the same spot; partials move by up to 2 dB, the
                fundamental's level is restored).
  * modes       ring  let it ring: the natural decay, fitted smoothly into duration + tail
                damp  rings while held, stopped at note-off (finger, palm, hand; T60 by register)
                stop  stopped right after the stroke (muted, darker)
                roll  repeated strokes on ONE source for the note's duration (balafon roll, dan tranh tremolo);
                      each stroke's dynamic follows velocity x expr, the two hands (down and up stroke) differ
                      by 0.4 dB and 1 dB of tilt; the stroke before is partly stopped by the next
                bow   the bowed psaltery: the recorded stroke (levelled), crossfade-looped when the note is
                      longer, level continuous with velocity x expr; at note-off the recording's own ending:
                      the bow leaves and the string rings on
  * re-pluck    a new stroke on the same pitch stops the old one (strings and tines; not the balafon).
  * dan tranh   the pitch glide of each pluck ("twang": a hard pluck starts sharp) is removed from the takes and
                put back bounded (params.twang); params.bend and params.vibrato press the string.
  * a transparent safety limiter (-1.5 dBFS) at the end, idle for single notes and ordinary chords.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field

import numpy as np
from scipy import signal

from core import SR
from core.dsp import biquad, mix_into
from core.instrument import Instrument, PlayabilityError
from core.resample import resample
from core.theory import midi_to_hz

from folk_common import (cents_positions, damper_gain, end_fit, glide_cents, glide_window_mean, interp_table,
                         load_calibration, loop_extend, resample_var, rise, safety_limiter)
from folk_takes import LAYER_POS, TINE_SETS, inventory, processed

D_REF = 96.0 / 127.0
_K_SOS = np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0), biquad("highpass", 38.0, 0.5, 0.0)])


@dataclass
class TakeInfo:
    key: str
    path: str
    nominal: int
    bowed: bool
    pos: float
    gain_db: float
    roots: dict            # pitch reference -> root (fractional MIDI): early | late | short | roll
    curve: tuple
    g0: float
    tau: float
    bow: dict = field(default_factory=dict)
    tine: bool = False

    def audio(self) -> np.ndarray:
        return processed(self.path, self.nominal, self.bowed, self.curve, self.tine)


@dataclass
class Source:
    """One tine / string / bar played one way: its takes by layer position."""
    string: str
    root: float
    takes: dict


class FolkInstrument(Instrument):
    family = "plucked"
    MODELS: dict = {}                 # model name -> sample set
    DEFAULT_MODEL = ""
    MODEL_RANGES: dict = {}           # model -> {articulation: (lo, hi)} when it differs from `ranges`
    ARTS: dict = {}                   # articulation -> (source art, mode, pitch reference)
    VARIANTS: tuple = ()              # params.mallet values (balafon); they replace the source art
    DEFAULT_VARIANT = ""
    S_LO, S_HI = 32.0, 6.0            # dB per unit d below / above velocity 96
    TILT_DB = 14.0                    # dB of high shelf per unit (d - layer position)
    TILT_RANGE = (-12.0, 8.0)
    SHELF_RATIO = 2.5
    RR_SPAN = 3.1
    DITHER = 0.04
    CHORD_SPREAD = 0.006
    DAMP_T60 = ((36, 0.45), (60, 0.30), (84, 0.18), (96, 0.14))
    STOP_GATE = ((36, 0.09), (60, 0.06), (96, 0.04))
    STOP_T60 = ((36, 0.22), (60, 0.14), (96, 0.09))
    STOP_TILT = -5.0
    STOP_DB = -4.0                    # a stopped note is calibrated this far under the reference level
    CHOKE = True
    END_FADE = 1.2
    BEND = False                      # params.bend / params.vibrato: the string is pressed (dan tranh)
    TWANG = False                     # put the pluck's pitch glide back (bounded)
    TWANG_MAX, TWANG_MEAN = 10.0, 2.5  # default bound: first excursion (cents), mean over the first 0.6 s (cents)
    ROLL_RATE = ((36, 9.0), (96, 12.0))
    ROLL_JITTER = 0.08
    ROLL_CONTACT = 0.35
    ROLL_ENDS = "damp"                # what the last stroke does at note-off: damp | ring
    ROLL_LAYER_MAX = 1.0              # the hardest recorded layer a roll's strokes may use (as a dynamic 0..1)
    OWN_TUNING = False
    JITTER_D, JITTER_DB, JITTER_TILT = 0.015, 0.25, 0.6
    COMB_DELTA, COMB_A = (0.04, 0.22), (0.06, 0.16)
    BOW_S_LO = 24.0
    MAX_BOWS = 2
    NOTE_PEAK = 10 ** (-3.15 / 20.0)  # one stroke never peaks above this (CONTRACT 5: single note <= -3 dBFS)
    CACHE_BYTES = 384 << 20
    LIMITER_RELEASE = 0.12

    def __init__(self, trims: bool = True, humanize: bool = True, limiter: bool = True, **options):
        super().__init__(**options)
        cal = load_calibration()
        self.humanize, self.limiter = humanize, limiter
        self._trims = cal.get("trims", {}).get(self.id, {}) if trims else {}
        fine = cal.get("take_cents", {}) if trims else {}
        self._sources: dict = {}
        sets = set(self.MODELS.values())
        paths = {t.key: t.path for t in inventory()}       # where the library is on THIS machine
        groups: dict = {}
        for key, c in cal.get("takes", {}).items():
            if c["set"] not in sets or key not in paths or c["art"] in ("trem", "vib"):
                continue
            base = c["nominal"] + c["c0"] / 100.0
            roots = {k: base + (c[f"c_{k}"] + fine.get(key, {}).get(k, 0.0)) / 100.0 for k in ("early", "late", "short")}
            roots["roll"] = base + (c["c_short"] + fine.get(key, {}).get("roll", fine.get(key, {}).get("short", 0.0))) / 100.0
            ti = TakeInfo(key=key, path=paths[key], nominal=c["nominal"], bowed=c["art"] == "bow", pos=LAYER_POS[c["layer"]],
                          gain_db=-20.0 - c["lufs_mmax"], roots=roots, curve=tuple(tuple(p) for p in c["curve"]),
                          g0=c["glide_g0"], tau=c["glide_tau"],
                          bow={k: c[k] for k in ("loop_a", "loop_b", "bow_end") if k in c}, tine=c["set"] in TINE_SETS)
            groups.setdefault((c["set"], c["art"], c["string"]), []).append(ti)
        for (s, art, string), tis in groups.items():
            src = Source(string, float(np.median([t.roots["late"] for t in tis])), {round(t.pos, 4): t for t in tis})
            self._sources.setdefault((s, art), []).append(src)
        for v in self._sources.values():
            v.sort(key=lambda s: s.root)
        self._own = {m: self._own_table(s) for m, s in self.MODELS.items()} if self.OWN_TUNING else {}
        self._order: dict = {}
        self._cache: OrderedDict = OrderedDict()
        self._cache_bytes = 0
        self._spec: dict = {}
        self.last_gr_db = 0.0

    # ---------------------------------------------------------------------------------------- description
    def describe(self) -> dict:
        d = super().describe()
        if len(self.MODELS) > 1:
            d["models"] = {m: {a: list(r) for a, r in self.model_ranges(m).items()} for m in self.MODELS}
            d["default_model"] = self.DEFAULT_MODEL
        if self.VARIANTS:
            d["mallets"] = list(self.VARIANTS)
        return d

    def model_ranges(self, model: str) -> dict:
        return self.MODEL_RANGES.get(model, self.ranges)

    def _own_table(self, set_: str) -> dict:
        """The instrument's own tuning: cents off equal temperament at each note it has (twins averaged)."""
        acc: dict = {}
        for src in self._sources.get((set_, "pluck"), []):
            acc.setdefault(int(round(src.root)), []).append(100.0 * (src.root - round(src.root)))
        return {str(k): float(np.mean(v)) for k, v in acc.items()}

    def own_tuning(self, model: str | None = None) -> dict:
        """{MIDI note: cents} of the model's own tuning (what params.tuning = "own" applies, interpolated)."""
        return {int(k): round(v, 1) for k, v in sorted(self._own.get(model or self.DEFAULT_MODEL, {}).items(), key=lambda kv: int(kv[0]))}

    # ---------------------------------------------------------------------------------------- validation
    def problems(self, notes):
        out = []
        default = self.model_ranges(self.DEFAULT_MODEL)
        for e in notes:
            m = e.params.get("model", self.DEFAULT_MODEL)
            if m not in self.MODELS:
                out.append(f"{self.id}: params.model '{m}' not available (have {list(self.MODELS)}) at t={e.start:.2f}")
                continue
            rng = self.model_ranges(m)
            if rng is not default and e.articulation in rng and not (rng[e.articulation][0] <= e.pitch <= rng[e.articulation][1]):
                lo, hi = rng[e.articulation]
                out.append(f"{self.id}: pitch {e.pitch} outside the {m} model's {e.articulation} range {lo}..{hi} at t={e.start:.2f}")
            v = e.params.get("mallet")
            if v is not None and v not in self.VARIANTS:
                out.append(f"{self.id}: params.mallet '{v}' not available (have {list(self.VARIANTS)}) at t={e.start:.2f}")
            r = e.params.get("rate")
            if r is not None and not (4.0 <= float(r) <= 30.0):
                out.append(f"{self.id}: params.rate {r} outside 4..30 strokes/s at t={e.start:.2f}")
            t = e.params.get("tuning")
            if t not in (None, "et", "own") or (t == "own" and not self.OWN_TUNING):
                out.append(f"{self.id}: params.tuning '{t}' not available at t={e.start:.2f}")
            b = e.params.get("bend")
            if b:
                if not self.BEND:
                    out.append(f"{self.id}: params.bend is for the dan tranh only at t={e.start:.2f}")
                elif min(p[1] for p in b) < -2.0 or max(p[1] for p in b) > 4.0:
                    out.append(f"{self.id}: params.bend outside -2..+4 semitones at t={e.start:.2f}")
        # ranges of the default model, polyphony, durations: the base class (notes of another model are checked
        # against that model's range above, so they are given a pitch inside the default range here)
        if any(e.params.get("model", self.DEFAULT_MODEL) != self.DEFAULT_MODEL for e in notes) and self.MODEL_RANGES:
            from dataclasses import replace
            chk = []
            for e in notes:
                m = e.params.get("model", self.DEFAULT_MODEL)
                if m != self.DEFAULT_MODEL and m in self.MODELS and e.articulation in default:
                    lo, hi = default[e.articulation]
                    chk.append(replace(e, pitch=float(np.clip(e.pitch, lo, hi))))
                else:
                    chk.append(e)
            out += super().problems(chk)
        else:
            out += super().problems(notes)
        bowed = [e for e in notes if self.ARTS.get(e.articulation, ("", "", ""))[1] == "bow"]
        pts = sorted([(e.start, 1) for e in bowed] + [(e.end - 1e-4, -1) for e in bowed], key=lambda p: (p[0], p[1]))
        cur = 0
        for t, dd in pts:
            cur += dd
            if cur > self.MAX_BOWS:
                out.append(f"{self.id}: {cur} bowed notes at once at t={t:.2f} (two bows at most)")
                break
        return out

    # ---------------------------------------------------------------------------------------- levels
    def dyn_db(self, d: float) -> float:
        d = float(np.clip(d, 0.0, 1.0))
        return self.S_LO * (d - D_REF) if d < D_REF else self.S_HI * (d - D_REF)

    def trim_db(self, group: str, kind: str, pitch: float, rank: int = 0) -> float:
        t = self._trims.get(group, {}).get(kind)
        if not t:
            return 0.0
        if kind in ("ring", "stop"):
            t = t.get(str(rank)) or t.get("0", {})
        return interp_table(t, pitch)

    def _tab(self, table, pitch: float) -> float:
        return float(np.interp(pitch, [a for a, _ in table], [b for _, b in table]))

    # ---------------------------------------------------------------------------------------- sources
    def choose(self, set_: str, art: str, pitch: float, rank: int) -> tuple[Source, int]:
        """(source, rank used): the nearest source, or the second-nearest within RR_SPAN."""
        k = (set_, art, round(pitch, 2))
        cands = self._order.get(k)
        if cands is None:
            srcs = self._sources[(set_, art)]
            order = sorted(srcs, key=lambda s: (abs(s.root - pitch), s.root))
            cands = [order[0]]
            if len(order) > 1 and abs(order[1].root - pitch) <= self.RR_SPAN:
                cands.append(order[1])
            self._order[k] = cands
        r = rank % len(cands)
        return cands[r], r

    def layer(self, src: Source, d: float, rng, roll: bool = False) -> TakeInfo:
        if roll:                           # the strokes of a tremolo are light: never the hardest layer
            d = min(d, self.ROLL_LAYER_MAX)
        levels = sorted(src.takes)
        pick = levels[0]
        for a, b in zip(levels, levels[1:]):
            mid = 0.5 * (a + b) + (float(rng.uniform(-self.DITHER, self.DITHER)) if (self.humanize and rng is not None) else 0.0)
            if d >= mid:
                pick = b
        return src.takes[pick]

    def play(self, ti: TakeInfo, step: float, need: int, g: float = 0.0, tau: float = 0.1) -> np.ndarray:
        """The take read at `step` (plus a pitch offset g * exp(-t / tau) cents), first `need` output samples
        (shorter if the take ends). Cached per (take, step, g, tau); the cache grows with the longest note asked
        for, and an output sample never depends on how many were computed."""
        key = (ti.key, round(step, 10), round(g, 3), round(tau, 4))
        x = ti.audio()
        n_full = max(1, int((len(x) - 1) / (step * 2 ** (max(g, 0.0) / 1200))))
        need = min(need, n_full)
        y = self._cache.get(key)
        if y is not None and len(y) >= need:
            self._cache.move_to_end(key)
            return y[:need]
        m = min(n_full, max(need, 2 * (len(y) if y is not None else 0), SR))
        if abs(g) < 0.05:
            new = resample(x, step, out_len=m, start=0.0)
        else:
            new = resample_var(x, cents_positions(step, glide_cents(m, g, tau)))
        if y is not None:
            self._cache_bytes -= y.nbytes
        self._cache[key] = new
        self._cache.move_to_end(key)
        self._cache_bytes += new.nbytes
        while self._cache_bytes > self.CACHE_BYTES and len(self._cache) > 1:
            self._cache_bytes -= self._cache.popitem(last=False)[1].nbytes
        return new[:need]

    def shelf_loudness_db(self, ti: TakeInfo, step: float, fc: float, gain_db: float) -> float:
        """K-weighted loudness change (dB) a high shelf (fc, gain) causes on this take read at `step`, from the
        spectrum of the take's first 0.4 s: what the shelf would add to the note's momentary loudness."""
        sp = self._spec.get(ti.key)
        if sp is None:
            x = ti.audio()[: int(0.4 * SR)].astype(np.float64).mean(axis=1)
            f, p = signal.welch(x, SR, nperseg=min(4096, max(256, len(x))))
            sp = self._spec[ti.key] = (f, p)
        f, p = sp
        fo = f * step
        ok = (fo < 0.49 * SR) & (fo > 20.0)
        fo, p = fo[ok], p[ok]
        k2 = np.abs(signal.sosfreqz(_K_SOS, worN=fo, fs=SR)[1]) ** 2
        s2 = np.abs(signal.sosfreqz(biquad("highshelf", fc, 0.7, gain_db), worN=fo, fs=SR)[1]) ** 2
        return float(10.0 * np.log10(np.sum(p * k2 * s2) / max(np.sum(p * k2), 1e-30)))

    # ---------------------------------------------------------------------------------------- one stroke
    def _expr_at(self, e, t: float) -> float:
        if not e.expr:
            return 1.0
        pts = np.asarray(e.expr, dtype=float)
        return float(np.interp(min(t, e.duration), pts[:, 0], pts[:, 1]))

    def _next_rank(self, rr: dict, e) -> int:
        if "rank" in e.params:
            return int(e.params["rank"])
        k = round(float(e.pitch), 2)
        r = rr.get(k, 0)
        rr[k] = r + 1
        return r

    def target_pitch(self, e, model: str) -> float:
        p = float(e.pitch) + float(e.params.get("detune", 0.0)) / 100.0
        if e.params.get("tuning") == "own":
            p += interp_table(self._own.get(model, {}), float(e.pitch)) / 100.0
        return p

    def stroke(self, e, set_: str, art: str, mode: str, ref: str, group: str, d: float, rank: int, n_out: int, rng,
               cents: np.ndarray | None = None, tilt_db: float = 0.0) -> tuple[np.ndarray, int]:
        """One pluck / stroke: the take on pitch, with level, timbre and its seeded variation. (audio float64
        (<= n_out, 2), rank used). `cents`: extra pitch curve per output sample (bend, vibrato)."""
        model = e.params.get("model", self.DEFAULT_MODEL)
        p = self.target_pitch(e, model)
        src, r = self.choose(set_, art, float(e.pitch), rank)
        ti = self.layer(src, d, rng, mode == "roll")
        if "_take" in e.params:
            ti = next(t for s in self._sources[(set_, art)] for t in s.takes.values() if t.key == e.params["_take"])
        if mode == "stop":                 # a stopped note is tuned as it sounds: per pitch and source
            t = self._trims.get(group, {}).get("stop_cents", {})
            p += interp_table(t.get(str(r)) or t.get("0", {}), float(e.pitch)) / 100.0
        step = 2.0 ** ((p - ti.roots[ref]) / 12.0)
        g, tau = 0.0, 0.1
        if self.TWANG and ti.g0 > 0 and mode in ("ring", "damp"):
            tau = ti.tau / step
            w = e.params.get("twang")
            if w is None:
                g = min(ti.g0, self.TWANG_MAX)
                mean = glide_window_mean(g, tau)
                g *= min(1.0, self.TWANG_MEAN / max(mean, 1e-9))
            else:
                g = float(np.clip(w, 0.0, 1.5)) * ti.g0
        if cents is None:
            y = self.play(ti, step, n_out, g, tau).astype(np.float64)
        else:
            x = ti.audio()
            pos = cents_positions(step, cents[:n_out] + glide_cents(min(n_out, len(cents)), g, tau))
            pos = pos[: max(1, int(np.searchsorted(pos, len(x) - 1)))]        # the take ends: so does the note
            y = resample_var(x, pos).astype(np.float64)
        f0 = midi_to_hz(p)
        jit_db = jit_tilt = 0.0
        if self.humanize:
            jit_db = float(np.clip(rng.normal(0.0, self.JITTER_DB), -2 * self.JITTER_DB, 2 * self.JITTER_DB))
            jit_tilt = float(np.clip(rng.normal(0.0, self.JITTER_TILT), -2 * self.JITTER_TILT, 2 * self.JITTER_TILT))
            # where the finger / mallet lands: y + a * y(t - delta periods); the fundamental's level is restored
            delta = float(rng.uniform(*self.COMB_DELTA))
            a = float(rng.uniform(*self.COMB_A)) * (1.0 if rng.random() < 0.5 else -1.0)
            dsh = int(round(delta / f0 * SR))
            if 1 <= dsh < len(y):
                ys = np.zeros_like(y)
                ys[dsh:] = y[:-dsh]
                y = (y + a * ys) / abs(1.0 + a * np.exp(-2j * np.pi * f0 * dsh / SR))
        kind = "stop" if mode == "stop" else "ring"
        lvl = self.dyn_db(d) + ti.gain_db + self.trim_db(group, kind, float(e.pitch), r) + jit_db
        tilt = self.TILT_DB * (d - ti.pos) + jit_tilt + tilt_db + (self.STOP_TILT if mode == "stop" else 0.0) + float(e.params.get("bright", 0.0))
        tilt = float(np.clip(tilt, *self.TILT_RANGE))
        if abs(tilt) > 0.05:
            fc = float(np.clip(self.SHELF_RATIO * f0, 500.0, 7000.0))
            lvl -= self.shelf_loudness_db(ti, step, fc, tilt)
            y = signal.sosfilt(biquad("highshelf", fc, 0.7, tilt), y, axis=0)
        y *= 10 ** (lvl / 20.0)
        pk = float(np.abs(y).max()) if len(y) else 0.0
        if pk > self.NOTE_PEAK:            # a hard, bright stroke whose click would pass -3 dBFS: hold the click
            y, _ = safety_limiter(y, threshold_db=20 * np.log10(self.NOTE_PEAK), knee_db=0.5, lookahead=0.0015, release=0.010)
        return y, r

    # ---------------------------------------------------------------------------------------- notes
    def _pitch_curve(self, e, n: int, rng) -> np.ndarray | None:
        """Bend and vibrato of one note as cents per output sample (None when there is neither)."""
        return None

    def _single(self, e, set_, art, mode, ref, group, n_fit: int, rng, rr: dict, choke_at: float | None) -> np.ndarray:
        d = (e.velocity / 127.0) * self._expr_at(e, 0.0)
        if self.humanize:
            d *= float(np.exp(rng.normal(0.0, self.JITTER_D)))
        d = float(np.clip(d, 0.004, 1.0))
        rank = self._next_rank(rr, e)
        ring = mode == "ring" or (mode == "damp" and e.params.get("ring"))
        gate, t60 = n_fit, 1.0
        if mode == "stop":
            gate = int(round(min(e.duration, self._tab(self.STOP_GATE, e.pitch)) * SR))
            t60 = float(e.params.get("damp", self._tab(self.STOP_T60, e.pitch)))
        elif not ring:
            gate = int(round(e.duration * SR))
            t60 = float(e.params.get("damp", self._tab(self.DAMP_T60, e.pitch)))
        n_note = n_fit if ring else min(n_fit, gate + int((1.75 * t60 + 0.05) * SR))
        if choke_at is not None:
            n_note = min(n_note, int(round((choke_at + 0.012) * SR)))
        n_note = max(n_note, 16)
        y, _ = self.stroke(e, set_, art, mode, ref, group, d, rank, n_note, rng, self._pitch_curve(e, n_note, rng))
        g = end_fit(len(y), n_fit, self.END_FADE)
        if not ring:
            g *= damper_gain(len(y), gate, t60, onset=0.012 if mode == "stop" else 0.02)
        if choke_at is not None:           # the same string is plucked again: the finger stops it as it lands
            c1 = int(round((choke_at + 0.012) * SR))
            c0 = max(0, c1 - int(0.022 * SR))
            if c0 < len(y):
                k = min(len(y), c1) - c0
                g[c0:c0 + k] *= rise(c1 - c0)[::-1][:k]
                g[c0 + k:] = 0.0
        return y * g[:, None]

    def roll_rate(self, pitch: float) -> float:
        return self._tab(self.ROLL_RATE, pitch)

    def _roll(self, e, set_, art, ref, group, n_fit: int, rng, rr: dict) -> np.ndarray:
        rate = float(e.params.get("rate", self.roll_rate(e.pitch)))
        dt = 1.0 / rate
        times, t = [0.0], dt
        while t <= e.duration - 0.5 * dt:
            times.append(t)
            t += dt * (1.0 + (float(rng.uniform(-self.ROLL_JITTER, self.ROLL_JITTER)) if self.humanize else 0.0))
        ring = self.ROLL_ENDS == "ring"
        gate = int(round(e.duration * SR))
        t60 = float(e.params.get("damp", self._tab(self.DAMP_T60, e.pitch)))
        n_buf = n_fit if ring else min(n_fit, gate + int((1.75 * t60 + 0.05) * SR))
        buf = np.zeros((n_buf, 2))
        nr0 = int(max(0.02, 0.4 * dt) * SR)
        ramp = 1.0 - (1.0 - self.ROLL_CONTACT) * (0.5 - 0.5 * np.cos(np.pi * (np.arange(nr0) + 0.5) / nr0))
        trim = self.trim_db(group, "roll", float(e.pitch))
        rank = self._next_rank(rr, e)      # one string / bar for the whole roll: the strokes differ by hand and seed
        for k, tk in enumerate(times):
            hand = k % 2
            d = (e.velocity / 127.0) * self._expr_at(e, tk) * (0.975 if hand else 1.0)
            if self.humanize:
                d *= float(np.exp(rng.normal(0.0, self.JITTER_D)))
            d = float(np.clip(d, 0.004, 1.0))
            s = int(round(tk * SR))
            if s >= n_buf:
                break
            y, _ = self.stroke(e, set_, art, "roll", ref, group, d, rank, n_buf - s, rng, tilt_db=-1.0 * hand)
            if k and self.ROLL_CONTACT < 1.0:      # the plectrum / mallet takes energy out of what still rings
                nr = min(len(ramp), n_buf - s)
                buf[s:s + nr] *= ramp[:nr, None]
                buf[s + nr:] *= self.ROLL_CONTACT
            mix_into(buf, y * 10 ** ((trim - 0.4 * hand) / 20.0), s)
        g = end_fit(n_buf, n_fit, self.END_FADE)
        if not ring:
            g *= damper_gain(n_buf, gate, t60)
        return buf * g[:, None]

    def _bowed(self, e, set_, group, n_fit: int) -> np.ndarray:
        """A bowed note: the (levelled) recorded stroke for as long as the note is held, looped beyond the
        stroke; at note-off the bow leaves as it does in the recording and the string rings on (80 ms
        equal-power crossfade into the take's own ending). params.damp stops the ring (T60 in seconds)."""
        srcs = self._sources[(set_, "bow")]
        src = min(srcs, key=lambda s: (abs(s.root - e.pitch), s.root))
        ti = next(iter(src.takes.values()))
        if "_take" in e.params:
            ti = next(t for s in srcs for t in s.takes.values() if t.key == e.params["_take"])
        x = ti.audio()
        p = self.target_pitch(e, self.DEFAULT_MODEL)
        step = 2.0 ** ((p - ti.roots["late"]) / 12.0)
        be, la, lb = (int(ti.bow[k] * SR) for k in ("bow_end", "loop_a", "loop_b"))
        xr = int(0.08 * SR)
        gate = int(round(e.duration * SR))
        body_len = max(xr + 1, int(gate * step) + xr)        # bowing lasts xr into the crossfade
        body = loop_extend(x[:be], la, lb, body_len, int(0.25 * SR)) if body_len > be - xr else x[:body_len]
        tail = x[be - xr:]
        u = (np.arange(xr) + 0.5) / xr
        joint = body[-xr:] * np.cos(0.5 * np.pi * u)[:, None] + tail[:xr] * np.sin(0.5 * np.pi * u)[:, None]
        src_x = np.concatenate([body[:-xr], joint, tail[xr:]])
        n_note = max(16, min(n_fit, int((len(src_x) - 1) / step)))
        y = resample(src_x, step, out_len=n_note, start=0.0).astype(np.float64)
        tb = np.arange(0, n_note + 256, 256) / SR          # bow pressure: velocity x expr at control rate
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            ex = np.interp(np.minimum(tb, e.duration), pts[:, 0], pts[:, 1])
        else:
            ex = np.ones(len(tb))
        d = np.clip((e.velocity / 127.0) * ex, 0.0, 1.0)
        lvl = np.where(d < D_REF, self.BOW_S_LO * (d - D_REF), self.S_HI * (d - D_REF))
        lvl = lvl + ti.gain_db + self.trim_db(group, "bow", float(e.pitch))
        g = np.interp(np.arange(n_note), tb * SR, 10 ** (lvl / 20.0)) * end_fit(n_note, n_fit, self.END_FADE)
        if "damp" in e.params:
            g *= damper_gain(n_note, gate, float(e.params["damp"]), onset=0.05)
        return y * g[:, None]

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        nstart: dict = {}
        for e in notes:
            k = round(e.start, 3)
            nstart[k] = nstart.get(k, 0) + 1
        # the next stroke on the same pitch (same string / tine) stops this one
        next_same = [None] * len(notes)
        if self.CHOKE:
            last: dict = {}
            for i in range(len(notes) - 1, -1, -1):
                k = round(float(notes[i].pitch), 2)
                if k in last:
                    next_same[i] = notes[last[k]].start
                last[k] = i
        rr: dict = {}
        for i, e in enumerate(notes):
            model = e.params.get("model", self.DEFAULT_MODEL)
            set_ = self.MODELS[model]
            art, mode, ref = self.ARTS[e.articulation]
            if self.VARIANTS and mode != "bow":
                art = e.params.get("mallet", self.DEFAULT_VARIANT)
            group = art if self.VARIANTS else (model if len(self.MODELS) > 1 else art)
            spread = float(rng.uniform(0.0, self.CHORD_SPREAD)) if (self.humanize and nstart[round(e.start, 3)] > 1) else 0.0
            s0 = int(round((e.start + spread) * SR))
            n_fit = max(1, min(n - s0, int(round((e.duration + self.tail) * SR))))
            choke = None
            if next_same[i] is not None and next_same[i] > e.start + 0.03:
                choke = next_same[i] - e.start - spread
                if choke * SR >= n_fit:
                    choke = None
            if mode == "roll":
                buf = self._roll(e, set_, art, ref, group, n_fit, rng, rr)
            elif mode == "bow":
                buf = self._bowed(e, set_, group, n_fit)
            else:
                buf = self._single(e, set_, art, mode, ref, group, n_fit, rng, rr, choke)
            mix_into(out, buf, s0)
        self.last_gr_db = 0.0
        if self.limiter:
            out, self.last_gr_db = safety_limiter(out, threshold_db=-1.5, release=self.LIMITER_RELEASE)
        return out


# ------------------------------------------------------------------------------------------ the ids
class Kalimba(FolkInstrument):
    id = "kalimba"
    name = "Kalimba (VCSL: Kenya, 13 tines; Tanzania, 21 tines)"
    family = "plucked"
    MODELS = {"kenya": "kalimba_ke", "tanzania": "kalimba_tz"}
    DEFAULT_MODEL = "kenya"
    ARTS = {"hit": ("pluck", "ring", "early"), "sustain": ("pluck", "damp", "late"), "staccato": ("pluck", "stop", "short")}
    ranges = {"hit": (56, 84), "sustain": (56, 84), "staccato": (56, 84)}                 # G#3..C6
    MODEL_RANGES = {"tanzania": {"hit": (43, 90), "sustain": (43, 90), "staccato": (43, 90)}}   # G2..F#6
    max_polyphony = 6
    tail = 4.0
    END_FADE = 1.5
    OWN_TUNING = True
    TILT_DB = 16.0
    DAMP_T60 = ((43, 0.22), (60, 0.16), (90, 0.10))
    STOP_GATE = ((43, 0.07), (60, 0.05), (90, 0.03))
    STOP_T60 = ((43, 0.16), (60, 0.11), (90, 0.07))


class Mbira(FolkInstrument):
    id = "mbira"
    name = "Mbira (VCSL: dzaVadzimu nyamaropa 24 tines; mavembe 22; nyunga nyunga 19)"
    family = "plucked"
    MODELS = {"nyamaropa": "mbira_nyamaropa", "mavembe": "mbira_mavembe", "nyunga": "mbira_nyunga"}
    DEFAULT_MODEL = "nyamaropa"
    ARTS = {"hit": ("pluck", "ring", "early"), "sustain": ("pluck", "damp", "late"), "staccato": ("pluck", "stop", "short")}
    ranges = {"hit": (46, 86), "sustain": (46, 86), "staccato": (46, 86)}                 # A#2..D6
    MODEL_RANGES = {"mavembe": {"hit": (45, 80), "sustain": (45, 80), "staccato": (45, 80)},      # A2..G#5
                    "nyunga": {"hit": (51, 79), "sustain": (51, 79), "staccato": (51, 79)}}       # D#3..G5
    max_polyphony = 6
    tail = 5.0
    END_FADE = 1.5
    OWN_TUNING = True
    TILT_DB = 16.0
    DAMP_T60 = ((45, 0.24), (60, 0.17), (86, 0.11))
    STOP_GATE = ((45, 0.07), (60, 0.05), (86, 0.035))
    STOP_T60 = ((45, 0.16), (60, 0.11), (86, 0.07))


class DanTranh(FolkInstrument):
    id = "dan_tranh"
    name = "Dan tranh (VCSL: 16 steel strings, mf / f / ff)"
    family = "plucked"
    MODELS = {"default": "dan_tranh"}
    DEFAULT_MODEL = "default"
    ARTS = {"sustain": ("pluck", "damp", "late"), "vibrato": ("pluck", "damp", "late"), "staccato": ("pluck", "stop", "short"),
            "tremolo": ("pluck", "roll", "roll")}
    ranges = {"sustain": (45, 85), "vibrato": (45, 85), "staccato": (45, 85), "tremolo": (45, 85)}     # A2..C#6
    max_polyphony = 8
    tail = 5.0
    END_FADE = 1.5
    BEND = True
    TWANG = True
    TILT_DB = 12.0
    DAMP_T60 = ((45, 0.40), (60, 0.28), (85, 0.16))
    ROLL_RATE = ((45, 9.5), (85, 10.5))       # measured on the recorded tremolos: 8.3-12.8, median 9.3 strokes/s
    ROLL_JITTER = 0.12
    ROLL_CONTACT = 0.35
    ROLL_LAYER_MAX = 0.75             # tremolo strokes use mf and f takes (the ff plucks glide up to 220 cents)
    VIB_RATE, VIB_DEPTH, VIB_ONSET = 6.8, 60.0, 0.12   # measured: median 6.8 Hz; 34-175 cents peak to peak at mf

    def _pitch_curve(self, e, n, rng):
        bend = e.params.get("bend")
        vib = e.params.get("vibrato", e.articulation == "vibrato")
        if not bend and not vib:
            return None
        t = np.arange(n) / SR
        c = np.zeros(n)
        if bend:
            pts = np.asarray(bend, dtype=float)
            c += 100.0 * np.interp(t, pts[:, 0], pts[:, 1])
        if vib:
            depth = self.VIB_DEPTH if vib is True else float(vib)
            rate = float(e.params.get("vib_rate", self.VIB_RATE)) * (1.0 + (float(rng.uniform(-0.03, 0.03)) if self.humanize else 0.0))
            on = np.clip(t / self.VIB_ONSET, 0.0, 1.0)
            c += 0.5 * depth * on * on * (3 - 2 * on) * np.sin(2 * np.pi * rate * t)
        return c


class FolkHarp(FolkInstrument):
    id = "folk_harp"
    name = "Folk harp (VCSL: 29 strings, two dynamics)"
    family = "plucked"
    MODELS = {"default": "folk_harp"}
    DEFAULT_MODEL = "default"
    ARTS = {"sustain": ("pluck", "damp", "late"), "staccato": ("pluck", "stop", "short")}
    ranges = {"sustain": (36, 93), "staccato": (40, 93)}        # C2..A6; a stopped bass string under E2 is a thud
    max_polyphony = 8
    tail = 6.0
    END_FADE = 2.0
    TWANG = True
    TILT_DB = 14.0
    DAMP_T60 = ((36, 0.50), (60, 0.30), (93, 0.14))


class Psaltery(FolkInstrument):
    id = "psaltery"
    name = "Bowed psaltery (VCSL: 11 strings; bowed, spiccato, plucked)"
    family = "plucked"
    MODELS = {"default": "psaltery"}
    DEFAULT_MODEL = "default"
    ARTS = {"sustain": ("bow", "bow", "late"), "staccato": ("spic", "ring", "early"), "pizzicato": ("pluck", "ring", "early")}
    ranges = {"sustain": (69, 91), "staccato": (69, 91), "pizzicato": (69, 91)}       # A4..G6
    max_polyphony = 4
    tail = 5.0
    END_FADE = 1.5
    CHOKE = False
    TILT_DB = 12.0


class Strumstick(FolkInstrument):
    id = "strumstick"
    name = "Strumstick (VCSL: three strings, finger-plucked, three dynamics)"
    family = "plucked"
    MODELS = {"default": "strumstick"}
    DEFAULT_MODEL = "default"
    ARTS = {"sustain": ("pluck", "damp", "late"), "staccato": ("pluck", "stop", "short")}
    ranges = {"sustain": (50, 83), "staccato": (50, 83)}        # D3..B5
    max_polyphony = 3
    tail = 5.0
    END_FADE = 1.5
    TWANG = True
    TILT_DB = 12.0
    STOP_TILT = 0.0               # see README: darkening a stopped note of the wound string confuses pitch meters
    DAMP_T60 = ((50, 0.32), (64, 0.24), (83, 0.15))


class Balafon(FolkInstrument):
    id = "balafon"
    name = "Balafon (VCSL: 6 bars; traditional, hard and soft mallets x three dynamics)"
    family = "mallets"
    MODELS = {"default": "balafon"}
    DEFAULT_MODEL = "default"
    VARIANTS = ("trad", "hard", "soft")
    DEFAULT_VARIANT = "trad"
    ARTS = {"hit": ("trad", "ring", "early"), "roll": ("trad", "roll", "early")}
    ranges = {"hit": (60, 91), "roll": (60, 91)}                # C4..G6
    max_polyphony = 4
    tail = 1.5
    END_FADE = 0.5
    CHOKE = False
    RR_SPAN = 3.6
    TILT_DB = 10.0
    ROLL_RATE = ((60, 11.0), (91, 14.0))
    ROLL_JITTER = 0.06
    ROLL_CONTACT = 0.8
    ROLL_ENDS = "ring"
    LIMITER_RELEASE = 0.05
