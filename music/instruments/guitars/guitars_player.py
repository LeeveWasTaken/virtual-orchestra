"""The three guitars: guitar_electric, guitar_acoustic, guitar_classical (recordings: guitars_takes.py).

A guitar, not a keyboard with guitar samples:

  * every note lives on a STRING (guitars_fingering.py). It rings for its written duration and is then stopped
    (the finger lifts: STOP_T60); with `params.ring` it rings on until its string is plucked again or the
    sound has died. A pluck on a string that still sounds ends the old note there (CHOKE).
  * one pluck = ONE recorded take of that note (never a mix of two takes: two plucks of one string beat against
    each other), retuned by sinc resampling from its measured pitch. The recorded layer is chosen by the
    dynamic d = velocity/127 (x expr at the pluck), with a seeded dither of DITHER around the layer borders;
    the first pluck of a note is its own first take, repeats go round the takes of that layer (and of the
    neighbouring semitone or fret where a layer has few), never the same take twice in a row.
  * colour: a tilt equaliser (guitars_takes.tilt_sos) adds the share of the measured difference to the next
    recorded layer that the dynamic asks for, so the colour is continuous across the layers and keeps moving
    below the softest and above the loudest one.
  * level: every pluck is set to its target loudness by MEASURING the equalised take (momentary max, as the
    contract defines the reference): -20 LUFS at velocity 96, S_LO dB per unit d below, S_HI above.
  * chords: `params.strum` = "down" (low string first) or "up" spreads the notes that start together over the
    strings, `strum_ms` per string (default from the dynamic), seeded jitter; the written time is the FIRST
    string. Without it a chord is plucked together (0-4 ms apart, the fingers).
  * a chord shares the stroke: each of n notes that start together is lowered by CHORD_SHARE x 10 log10(n) dB,
    so six strings strummed are about 4 dB louder than one string plucked, not 8.
  * staccato: an ordinary pluck stopped after STAC_GATE (the electric guitar's recorded staccato takes are not
    used: once damped they wander by up to 214 cents, and they have one dynamic). mute: palm mute, darker from
    the start, the upper partials gone within MUTE_DARK, decaying in MUTE_T60. legato: a hammer-on or pull-off
    from the previous note on the same string (electric: the recorded hammer-ons; others: a softer take with
    the pluck noise taken off). dead (acoustic): the recorded left-hand-muted strings, unpitched; the pitch
    only chooses the string.
  * a transparent safety limiter (-1.5 dBFS) at the end, idle for single notes and ordinary strums.

Output: the recordings are mono (a pickup, one microphone, an anechoic room); both channels carry the same signal.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass

import numpy as np
from scipy import signal

from core import SR
from core.dsp import biquad, mix_into
from core.instrument import Instrument
from core.resample import resample
from core.theory import midi_to_name

import guitars_takes as gt
from guitars_common import LN1000, end_fit, load_calibration, rise, safety_limiter, stop_gain
from guitars_fingering import OPEN, finger

D_REF = 96.0 / 127.0
REF_LUFS = -20.0
_K_SOS = np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0), biquad("highpass", 38.0, 0.5, 0.0)])


def mmax_lufs(x: np.ndarray) -> float:
    """Momentary-max loudness (BS.1770 K-weighting, 400 ms windows every 50 ms) of a mono signal that will sound
    on both channels: what core.analysis.lufs_momentary_max reports for the rendered note."""
    z = signal.sosfilt(_K_SOS, np.asarray(x, dtype=np.float64)) ** 2
    w, h = int(0.4 * SR), int(0.05 * SR)
    if len(z) < w:
        z = np.concatenate([z, np.zeros(w - len(z))])
    c = np.concatenate([[0.0], np.cumsum(z)])
    st = np.arange(0, len(z) - w + 1, h)
    return float(-0.691 + 10 * np.log10(2.0 * ((c[st + w] - c[st]) / w).max() + 1e-20))


@dataclass
class TK:
    take: gt.Take
    root: float          # measured pitch (MIDI): the period of the waveform over the first 1.6 s
    lufs: float
    root_early: float = 0.0      # the same over the first 0.2 s (a hard pluck starts sharp): short notes
    root_mute: float = 0.0       # the same of the low-passed take (what a palm mute leaves)


@dataclass
class Voice:
    e: object
    idx: int
    string: int
    fret: int
    slur_from: int = -1
    t_on: float = 0.0            # s: when the string is plucked (strum offset included)
    t_stop: float | None = None  # s: when the note is stopped (None = rings)
    t_cut: float | None = None   # s: when its string is plucked again
    cut_legato: bool = False     # the next note on the string is slurred from this one
    db: float = 0.0
    take: str = ""
    layer: str = ""
    tilt: float = 0.0


class Guitar(Instrument):
    SRC = ""
    family = "plucked"
    max_polyphony = 6
    tail = 2.0
    MAX_FRET = 19
    S_LO, S_HI = 26.0, 8.0        # dB per unit d below / above velocity 96
    DITHER = 0.06                 # width (in d) of the seeded crossover between two recorded layers
    TILT_FLOOR = 0.0              # dB: least tilt between two recorded layers (our model where the takes show none)
    TILT_LOW, TILT_TOP = 9.0, 5.0     # dB: how far the tilt may go on below the softest / above the loudest layer
    STOP_T60 = ((40, 0.16), (60, 0.11), (86, 0.07))      # s: a stopped string, by pitch
    CHOKE_PRE, CHOKE = 0.006, 0.012   # s: a re-plucked string is stopped from 6 ms before the new pluck, in 12 ms
    SLUR_PRE, SLUR = 0.004, 0.016     # s: a slurred-from note makes way for the hammer-on
    STAC_GATE = ((40, 0.14), (86, 0.10))
    STAC_T60 = 0.22
    STAC_DB = -1.0                # staccato level re the sustain law (dB), before the note is cut short
    MUTE_T60 = ((40, 0.50), (55, 0.36), (70, 0.24), (86, 0.16))
    MUTE_TILT, MUTE_DB = -8.0, -2.0
    MUTE_DARK = 0.07              # palm mute: after 70 ms only what lies below guitars_takes.MUTE_LP x the fundamental is left
    CHORD_SHARE = 0.5             # each of n notes struck together is lowered by this x 10 log10(n) dB
    LEGATO_DB = -2.0              # a hammer-on is softer than a pluck at the same velocity
    LEGATO_POS = 0.55
    LEGATO_D = 0.85               # derived legato: the take of a pluck this much softer ...
    LEGATO_SOFT = 0.030           # ... with the first 30 ms low-passed in (the pluck noise taken off)
    DEAD_DB = -5.0
    STRUM_MS = ((0.25, 18.0), (0.95, 6.0))     # ms per string, by dynamic
    STRUM_JITTER = 0.25
    STRUM_FALL = 1.2              # dB the last string of a strum is softer than the first
    CHORD_SPREAD = 0.004          # s: notes plucked together land 0-4 ms apart
    JITTER_D, JITTER_DB = 0.015, 0.25
    END_FADE = 1.0
    PEAK_MAX = -3.3               # dBFS: a single pluck never peaks above this (a 1.5 ms limiter on the attack)
    CACHE_BYTES = 300 << 20       # retuned takes kept per instance (least recently used dropped first)
    HAS_DEAD = False

    def __init__(self, humanize: bool = True, limiter: bool = True, **options):
        super().__init__(**options)
        self.humanize, self.limiter = humanize, limiter
        cal = load_calibration()
        meas = cal["takes"][self.SRC]
        col = cal["colour"][self.SRC]
        excluded = col["excluded"]
        self.layers = sorted(gt.LAYER_POS[self.SRC], key=gt.LAYER_POS[self.SRC].get)
        self.pos = [gt.LAYER_POS[self.SRC][ly] for ly in self.layers]
        self._tilt = [{int(p): max(float(v), self.TILT_FLOOR) for p, v in col["tilt"][f"{a}>{b}"].items()}
                      for a, b in zip(self.layers[:-1], self.layers[1:])]
        takes = {"electric": gt.electric_takes, "acoustic": gt.acoustic_takes,
                 "classical": lambda: gt.classical_takes(cal["iowa"])}[self.SRC]()
        self.ord: dict = {}            # slot -> layer -> [TK]
        self.kinds: dict = {"hammer": {}, "dead": {}}
        for t in takes:
            short = t.key.split("/", 1)[1]
            m = meas.get(short)
            if m is None or short in excluded or t.kind in ("rel", "stac"):
                continue
            c = m.get("cents", 0.0)
            early, mute = m.get("cents_e", c) - c, m.get("cents_m", c) - c
            if not -12.0 <= early <= 30.0:         # measured -9..+26 cents (a hard pluck starts sharp); beyond: the reading failed
                early = 3.0
            if abs(mute) > 20.0:
                mute = 0.0
            tk = TK(t, t.midi + c / 100.0, m["lufs"], t.midi + (c + early) / 100.0, t.midi + (c + mute) / 100.0)
            if t.kind == "ord":
                self.ord.setdefault(self._slot(t.midi, t.string), {}).setdefault(t.layer, []).append(tk)
            elif t.kind == "dead":
                self.kinds["dead"].setdefault(t.string, []).append(tk)
            else:
                self.kinds[t.kind].setdefault(t.midi, []).append(tk)
        self._sampled = sorted({s if isinstance(s, int) else OPEN[s[0]] + s[1] for s in self.ord})
        self._cache: OrderedDict = OrderedDict()
        self._cache_bytes = 0
        self.last_gr_db = 0.0
        self.last_plan: list[dict] = []

    # ---------------------------------------------------------------------------------------- validation
    def problems(self, notes):
        out = super().problems(notes)
        ok = []
        for e in notes:
            s = e.params.get("string")
            if s is not None and (not isinstance(s, (int, float)) or int(s) not in OPEN):
                out.append(f"{self.id}: params.string {s!r} is not a string (1 = high E .. 6 = low E) at t={e.start:.2f}")
                continue
            st = e.params.get("strum")
            if st is not None and st not in ("down", "up"):
                out.append(f"{self.id}: params.strum {st!r} is neither 'down' nor 'up' at t={e.start:.2f}")
            ms = e.params.get("strum_ms")
            if ms is not None and not (1.0 <= float(ms) <= 60.0):
                out.append(f"{self.id}: params.strum_ms {ms} outside 1..60 ms per string at t={e.start:.2f}")
            if e.articulation in self.ranges and self.ranges[e.articulation][0] <= e.pitch <= self.ranges[e.articulation][1] \
                    and e.duration > 0 and e.start >= 0:
                ok.append(e)
        ok = sorted(ok, key=lambda e: (e.start, e.pitch))
        for e, pl in zip(ok, finger(ok, self.MAX_FRET)):
            if pl.problem:
                out.append(f"{self.id}: {midi_to_name(int(round(e.pitch)))} at t={e.start:.2f}: {pl.problem}")
        return out

    # ---------------------------------------------------------------------------------------- takes
    def _slot(self, midi: int, string: int = 0):
        return midi

    def _slots(self, pitch: int, string: int, fret: int) -> list:
        """Slots that may play this note, the note's own first."""
        return [pitch, pitch - 1, pitch + 1]

    def _need_neighbours(self, own: list) -> bool:
        return len(own) < 3

    def layer_for(self, d: float, rng) -> str:
        if self.humanize and rng is not None:
            d = d + float(rng.uniform(-0.5, 0.5)) * self.DITHER
        mids = [(a + b) / 2 for a, b in zip(self.pos[:-1], self.pos[1:])]
        return self.layers[int(np.searchsorted(mids, d))]

    def pool(self, pitch: int, string: int, fret: int, layer: str) -> list[TK]:
        """The takes a pluck of this note in this layer may use: its own, then (if those are few) its neighbours';
        if the layer has none here, the nearest layer that has."""
        slots = self._slots(pitch, string, fret)
        order = sorted(self.layers, key=lambda ly: abs(self.layers.index(ly) - self.layers.index(layer)))
        for ly in order:
            own = list(self.ord.get(slots[0], {}).get(ly, []))
            if not own or self._need_neighbours(own):
                for s in slots[1:]:
                    own += self.ord.get(s, {}).get(ly, [])
            if own:
                return own
        raise KeyError(f"{self.id}: no take for pitch {pitch}")

    def resampled(self, tk: TK, pitch: float, tune: str = "long") -> np.ndarray:
        """The take retuned to `pitch` (cached). tune: by its first 1.6 s ("long"), its first 0.2 s ("early":
        staccato) or its low-passed start ("mute")."""
        key = (tk.take.key, round(float(pitch), 3), tune)
        y = self._cache.get(key)
        if y is not None:
            self._cache.move_to_end(key)
            return y
        x = gt.load(tk.take)
        if tune != "long":
            x = x[: int(1.7 * SR)]
        root = {"long": tk.root, "early": tk.root_early, "mute": tk.root_mute}[tune]
        step = 2.0 ** ((pitch - root) / 12.0) if tk.take.pitched else 1.0
        y = resample(x, step, out_len=int((len(x) - 1) / step), start=0.0) if abs(step - 1.0) > 1e-7 else np.array(x)
        self._cache[key] = y
        self._cache_bytes += y.nbytes
        while self._cache_bytes > self.CACHE_BYTES and len(self._cache) > 1:
            self._cache_bytes -= self._cache.popitem(last=False)[1].nbytes
        return y

    # ---------------------------------------------------------------------------------------- level and colour
    def dyn_db(self, d: float) -> float:
        d = float(np.clip(d, 0.0, 1.0))
        return (self.S_LO if d < D_REF else self.S_HI) * (d - D_REF)

    def _g(self, i: int, pitch: float) -> float:
        """Measured tilt (dB) from recorded layer i to layer i + 1 at this pitch."""
        t = self._tilt[i]
        p = int(np.clip(round(pitch), min(t), max(t)))
        return t[p]

    def tilt_between(self, pitch: float, d0: float, d1: float) -> float:
        """Tilt (dB) that turns the colour of dynamic d0 into the colour of dynamic d1: the integral of the measured
        slope, which goes on at the outer layers' slope for at most TILT_LOW dB below and TILT_TOP dB above."""
        def c(d):
            pos = self.pos
            if d <= pos[0]:
                return -min(self._g(0, pitch) * (pos[0] - d) / (pos[1] - pos[0]), self.TILT_LOW)
            acc = 0.0
            for i in range(len(pos) - 1):
                if d <= pos[i + 1]:
                    return acc + self._g(i, pitch) * (d - pos[i]) / (pos[i + 1] - pos[i])
                acc += self._g(i, pitch)
            i = len(pos) - 2
            return acc + min(self._g(i, pitch) * (d - pos[-1]) / (pos[-1] - pos[-2]), self.TILT_TOP)
        return c(d1) - c(d0)

    # ---------------------------------------------------------------------------------------- the plan
    def plan(self, notes, rng) -> list[Voice]:
        pl = finger(notes, self.MAX_FRET)
        vs = [Voice(e, i, p.string, p.fret, p.slur_from, t_on=e.start) for i, (e, p) in enumerate(zip(notes, pl))]
        i = 0
        while i < len(vs):                                   # chords: strum or pluck together
            k = i + 1
            while k < len(vs) and abs(notes[k].start - notes[i].start) <= 0.002:
                k += 1
            grp = vs[i:k]
            if len(grp) > 1:
                strum = next((v.e.params["strum"] for v in grp if v.e.params.get("strum") in ("down", "up")), None)
                if strum:
                    grp = sorted(grp, key=lambda v: -v.string if strum == "down" else v.string)
                    dbar = float(np.mean([v.e.velocity for v in grp])) / 127.0
                    ms = next((float(v.e.params["strum_ms"]) for v in grp if "strum_ms" in v.e.params), None)
                    gap = (ms if ms is not None else float(np.interp(dbar, *zip(*self.STRUM_MS)))) / 1000.0
                    t = 0.0
                    for j, v in enumerate(grp):
                        if j:
                            jit = 1.0 + (float(rng.uniform(-1, 1)) * self.STRUM_JITTER if self.humanize else 0.0)
                            t += gap * abs(v.string - grp[j - 1].string) * jit
                        v.t_on = v.e.start + t
                        v.db = -self.STRUM_FALL * j / (len(grp) - 1)
                elif self.humanize:
                    for v in grp:
                        v.t_on = v.e.start + float(rng.uniform(0.0, self.CHORD_SPREAD))
                for v in grp:
                    v.db -= self.CHORD_SHARE * 10.0 * np.log10(len(grp))
            i = k
        for v in vs:                                         # stops
            if v.e.articulation in ("staccato", "dead"):
                v.t_stop = None                              # staccato has its own gate; a dead stroke is short
            elif not v.e.params.get("ring"):
                v.t_stop = max(v.e.end, v.t_on + 0.03)
        by_string: dict = {}
        for v in sorted(vs, key=lambda v: v.t_on):           # a new pluck on a string ends the note that was there
            prev = by_string.get(v.string)
            if prev is not None:
                prev.t_cut = v.t_on
                prev.cut_legato = v.slur_from == prev.idx
            by_string[v.string] = v
        return vs

    # ---------------------------------------------------------------------------------------- one note
    def _interp(self, table, pitch: float) -> float:
        return float(np.interp(pitch, *zip(*table)))

    def _hammers(self, p: int) -> list[TK]:
        """Recorded hammer-ons for this pitch: its own two, with those a semitone either side."""
        h = self.kinds["hammer"]
        return list(h.get(p, [])) + h.get(p - 1, []) + h.get(p + 1, [])

    def _choose(self, v: Voice, kind: str, d: float, rng, rr: dict) -> tuple[TK, str]:
        p = int(round(v.e.pitch))
        if kind == "dead":
            cands, layer = self.kinds["dead"][v.string], "-"
        elif kind == "hammer":
            cands, layer = self._hammers(p), "-"
        else:
            layer = self.layer_for(d, rng)
            cands = self.pool(p, v.string, v.fret, layer)
            layer = cands[0].take.layer
        key = (kind, p, v.string if self.SRC == "classical" or kind == "dead" else 0)
        if "_take" in v.e.params:
            return cands[int(v.e.params["_take"]) % len(cands)], layer
        if key not in rr:
            rr[key] = [0, ""]                               # the first pluck of a note is its own first take
        k = rr[key][0]
        tk = cands[k % len(cands)]
        if tk.take.key == rr[key][1] and len(cands) > 1:     # the layer changed under us: still never the same take twice
            k += 1
            tk = cands[k % len(cands)]
        rr[key] = [k + 1, tk.take.key]
        return tk, layer

    def _voice(self, v: Voice, n_avail: int, rng, rr: dict) -> np.ndarray:
        e = v.e
        art = e.articulation
        slurred = v.slur_from >= 0
        ex = 1.0
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            ex = float(np.interp(0.0, pts[:, 0], pts[:, 1]))
        d = float(np.clip(e.velocity / 127.0 * ex, 0.02, 1.0))
        jit = 0.0
        if self.humanize:
            d = float(np.clip(d * np.exp(rng.normal(0.0, self.JITTER_D)), 0.02, 1.0))
            jit = float(np.clip(rng.normal(0.0, self.JITTER_DB), -2 * self.JITTER_DB, 2 * self.JITTER_DB))
        pitch = float(e.pitch) + float(e.params.get("detune", 0.0)) / 100.0
        level = self.dyn_db(d) + v.db + jit
        soften = False
        if art == "dead":
            kind = "dead"
        elif slurred and self._hammers(int(round(e.pitch))):
            kind = "hammer"
        else:
            kind = "ord"
        d_take = d
        if slurred:
            level += self.LEGATO_DB
            if kind == "ord":
                d_take, soften = d * self.LEGATO_D, True
        tk, layer = self._choose(v, kind, d_take, rng, rr)
        x = self.resampled(tk, pitch, {"staccato": "early", "mute": "mute"}.get(art, "long"))
        # colour
        if kind == "ord":
            tilt = self.tilt_between(pitch, gt.LAYER_POS[self.SRC][layer], d_take)
        elif kind == "hammer":
            tilt = self.tilt_between(pitch, self.LEGATO_POS, d)
        else:
            tilt = 0.0
            level += self.DEAD_DB
        if art == "mute":
            tilt += self.MUTE_TILT
            level += self.MUTE_DB
        if art == "staccato":
            level += self.STAC_DB
        # how much of the take this note needs
        n_note = min(len(x), n_avail)
        gate = None
        t60 = self._interp(self.STOP_T60, pitch)
        if art == "staccato":
            gate, t60 = int(self._interp(self.STAC_GATE, pitch) * SR), self.STAC_T60
        elif v.t_stop is not None:
            gate = int(round((v.t_stop - v.t_on) * SR))
        if gate is not None:
            n_note = min(n_note, gate + int((1.75 * t60 + 0.05) * SR))
        cut = None
        if v.t_cut is not None:
            pre, ln = (self.SLUR_PRE, self.SLUR) if v.cut_legato else (self.CHOKE_PRE, self.CHOKE)
            cut = (max(0, int(round((v.t_cut - v.t_on - pre) * SR))), max(8, int(ln * SR)))
            n_note = min(n_note, cut[0] + cut[1])
        n_note = max(n_note, 1)
        n_meas = min(len(x), max(n_note, int(1.6 * SR)))
        y = np.asarray(x[:n_meas], dtype=np.float64)
        if abs(tilt) > 0.05:
            y = signal.sosfilt(gt.tilt_sos(pitch, tilt), y)
        if soften:                                           # derived hammer-on: the pluck noise is taken off
            ns = min(len(y), int(self.LEGATO_SOFT * SR))
            lp = signal.sosfilt(signal.butter(2, min(3.0 * gt.midi_to_hz(pitch), 0.4 * SR), "low", fs=SR, output="sos"), y[:ns + 256])[:ns]
            w = rise(ns)
            y[:ns] = lp * (1.0 - w) + y[:ns] * w
        gain = 10 ** ((REF_LUFS + level - mmax_lufs(y)) / 20.0)
        y = y[:n_note] * gain
        pk = float(np.abs(y).max()) if len(y) else 0.0
        if pk > 10 ** (self.PEAK_MAX / 20.0):
            y, _ = safety_limiter(y, threshold_db=self.PEAK_MAX, knee_db=0.5, lookahead=0.0015, release=0.03)
        if art == "mute":                                    # the palm on the strings: the upper partials go first
            lp = signal.sosfilt(gt.mute_sos(pitch), y)
            nd = int(self.MUTE_DARK * SR)
            w = np.ones(len(y))
            w[:nd] = rise(nd)[:len(y)]
            y = y * (1.0 - w) + lp * w
            y *= np.exp(-(LN1000 / self._interp(self.MUTE_T60, pitch)) * np.arange(len(y)) / SR)
        if gate is not None:
            y *= stop_gain(len(y), gate, t60)
        if cut is not None and cut[0] < len(y):
            a, ln = cut
            k = min(ln, len(y) - a)
            y[a:a + k] *= rise(ln)[::-1][:k]
            y[a + k:] = 0.0
        y *= end_fit(len(y), n_avail, self.END_FADE)
        v.take, v.layer, v.tilt = tk.take.key, layer, tilt
        return y

    # ---------------------------------------------------------------------------------------- render
    def render_notes(self, notes, n, rng):
        out = np.zeros(n, dtype=np.float64)
        vs = self.plan(notes, rng)
        rr: dict = {}
        for v in vs:
            s0 = int(round(v.t_on * SR))
            if s0 >= n:
                continue
            mix_into(out, self._voice(v, n - s0, rng, rr), s0)
        self.last_plan = [{"pitch": v.e.pitch, "string": v.string, "fret": v.fret, "t_on": v.t_on, "t_stop": v.t_stop,
                           "t_cut": v.t_cut, "slur_from": v.slur_from, "take": v.take, "layer": v.layer,
                           "tilt": round(v.tilt, 2)} for v in vs]
        self.last_gr_db = 0.0
        if self.limiter:
            out, self.last_gr_db = safety_limiter(out, threshold_db=-1.5)
        return np.stack([out, out], axis=1)


# ------------------------------------------------------------------------------------------ the three ids
class ElectricGuitar(Guitar):
    id = "guitar_electric"
    name = "Electric guitar, clean (Karoryfer Black And Green Guitars: the green Gretsch hollowbody, pickup signal)"
    SRC = "electric"
    MAX_FRET = 22
    ranges = {"sustain": (40, 86), "legato": (40, 86), "staccato": (40, 86), "mute": (40, 86)}   # E2..D6 sounding


class AcousticGuitar(Guitar):
    id = "guitar_acoustic"
    name = "Acoustic guitar, steel strings (Karoryfer Shinyguitar: an archtop, microphone signal)"
    SRC = "acoustic"
    MAX_FRET = 20
    HAS_DEAD = True
    ranges = {"sustain": (40, 84), "legato": (40, 84), "staccato": (40, 84), "mute": (40, 84), "dead": (40, 84)}   # E2..C6

    def __init__(self, **kw):
        super().__init__(**kw)
        self._notes = sorted(self.ord)

    def _slots(self, pitch, string, fret):
        near = sorted(self._notes, key=lambda s: (abs(s - pitch), s))
        return [s for s in near[:2] if abs(s - pitch) <= abs(near[0] - pitch)]      # the nearest sampled note (both on a tie)

    def _need_neighbours(self, own):
        return True


class ClassicalGuitar(Guitar):
    id = "guitar_classical"
    name = "Classical guitar, nylon strings (University of Iowa MIS guitar, anechoic)"
    SRC = "classical"
    MAX_FRET = 19
    TILT_FLOOR = 4.0              # the Iowa layers differ in level, not measurably in colour: our own modest tilt
    ranges = {"sustain": (40, 83), "legato": (40, 83), "staccato": (40, 83), "mute": (40, 83)}   # E2..B5

    def _slot(self, midi, string=0):
        return (string, midi - OPEN[string])

    def _slots(self, pitch, string, fret):
        return [(string, fret), (string, fret - 1), (string, fret + 1)]

    def _need_neighbours(self, own):
        return True
