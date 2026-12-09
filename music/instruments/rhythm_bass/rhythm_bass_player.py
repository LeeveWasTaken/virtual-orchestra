"""The three rhythm-section basses: bass_electric (fingers), bass_electric_pick, bass_upright.

One note is ONE take (never two takes summed: two recordings of one string beat against each other like two
basses in unison). What a sampler does with a layer crossfade is done here in three steps:

  * the take: the recorded dynamic nearest to d = velocity/127 (in the middle half between two layers the
    choice is random, weighted by nearness), and among its alternates a take that was not one of the last two
    on that note (four takes per layer; eight for the pick's ff);
  * the timbre morph: a cascade of peaking filters on octaves of the note's partials moves the take's spectrum
    to where d sits between the two recorded dynamics (band differences measured per note, calibration.json
    "timbre"): harder and brighter with velocity, continuous across the layers;
  * the level: the note is brought to the loudness the velocity law asks for, measured on the note itself
    (momentary max of its first 0.8 s after the morph), so loudness never steps down with velocity and every
    pitch sits on the reference.

Pitch: every take is resampled from its measured pitch (calibration.json "takes": cents) to the note.

The line: a plucked note rings until its note-off or until the next note on its line begins (a note that starts
within 45 ms after the note-off, or up to 30 ms before it, takes the string over: no gap, no release sound).
A note that starts while another is held is a double stop. Whatever still sounds of earlier notes (release,
staccato, ghost) is damped when the next note of the line begins.
  stop into a rest      bass_electric: the recorded stop of that note (release sample), level-matched to what the
                        string still has and started where its waveform lines up with the ringing note;
                        params.release (0..2, default 1) scales it, 0 = a plain damping. The other two ids
                        have no release recordings: a hand damping the string (T60 0.10 s / 0.16 s upright).
  legato                a plucked note marked legato (or params.legato) that takes over from the previous note
                        is hammered on: no pluck (the take starts after its attack), 30 ms crossfade.
Bowed notes (bass_upright sustain, legato): one take per note from the bow direction in turn (down, up; a slur
keeps the bow), looped in its steady part for long notes; velocity x expr moves level and timbre continuously
(two morphs of the same take, blended).
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass

import numpy as np
from scipy import signal

from core import SR
from core.dsp import mix_into
from core.instrument import Instrument
from core.resample import resample
from core.theory import midi_to_hz

from rhythm_bass_common import (damper_gain, load_calibration, loop_extend, loudness_mmax, morph_sos, ring_extend, rise,
                                safety_limiter, xcorr_lag)
from rhythm_bass_takes import BAND_EDGES, BAND_TOP, LAYER_POS, N_BANDS, by_key, playing_audio

REF_LUFS = -20.0
D_REF = 96.0 / 127.0
CHORD_EPS = 0.015         # s: notes starting this close together are one double stop
OVERLAP_TOL = 0.030       # s: a note that starts up to this long before the previous note-off is the same line
REL_GAP = 0.045           # s: a rest shorter than this is no rest: the note rings into the next one
LOUD_SEC = 0.8            # s: the stretch a plucked note's loudness is measured on

# velocity law: loudness re velocity 96 (dB) at d = velocity/127; piecewise linear
LAW_PLUCK = ((0.0, -21.5), (0.30, -12.5), (0.50, -6.5), (0.70, -1.2), (D_REF, 0.0), (0.92, 2.0), (1.0, 2.5))
LAW_BOW = ((0.0, -30.0), (0.20, -17.5), (0.38, -11.5), (0.56, -6.0), (D_REF, 0.0), (0.92, 2.8), (1.0, 3.3))


def _band_db(seg: np.ndarray, f0: float) -> np.ndarray:
    """Power (dB) in the timbre bands of a short stretch (one FFT; for before/after comparisons)."""
    n = 1 << 15
    s = np.abs(np.fft.rfft(seg[:n] * np.hanning(min(len(seg), n)), n)) ** 2
    f = np.fft.rfftfreq(n, 1.0 / SR)
    c = np.concatenate([[0.0], np.cumsum(s)])
    idx = np.searchsorted(f, np.minimum(np.array(BAND_EDGES) * f0, 0.45 * SR))
    return 10 * np.log10(np.maximum(c[idx[1:]] - c[idx[:-1]], 1e-20))


def law_db(d, law) -> np.ndarray:
    pts = np.asarray(law)
    return np.interp(np.clip(d, 0.0, 1.0), pts[:, 0], pts[:, 1])


@dataclass
class _Plan:
    kind: str                 # ring | shot | bow
    stop: float               # s: when the note stops sounding on its own account (shot: inf)
    mode: str                 # release | cut | slur | none
    cut: float | None         # s: the next note of the line, which damps what is left
    connected: bool = False   # starts as a slur / hammer-on from the previous note


class RhythmBass(Instrument):
    family = "strings"
    max_polyphony = 2
    tail = 2.0
    INST = ""
    RING_ARTS: tuple = ()             # plucked, ringing articulations
    RING_GROUP = "reg"
    SHOT_GROUPS: dict = {}            # articulation -> group of recorded one-shots
    DERIVED: dict = {}                # articulation -> "stac" | "dead": made from the ringing takes
    BOW_ARTS: tuple = ()
    REL_GROUP: str | None = None
    STOP_T60 = 0.10                   # s: a hand damping the string
    EXTRA_LO, EXTRA_HI = 0.6, 0.5     # how far the timbre morph continues below the softest / above the loudest layer
    EXTRA_LO_SPAN = 0.30              # ... and over how much of d below the softest layer
    TAKE_EVEN = 0.6                   # share of a take's own spectral deviation from its layer that is taken out
    MORPH_LOOP = True                 # measure the morph on the note and correct it once
    SHOT_DB = {"stac": -1.5, "ghost": -13.0}      # recorded loudness of the one-shots re a plucked note (dB)
    DEAD_DB = -3.0
    STAC_LEN = 0.085                  # s: sounding length of a derived staccato before the hand stops it
    LEGATO_SKIP = 0.045               # s after the onset where a hammered-on note starts
    LEGATO_DB = -2.5
    JITTER_D, JITTER_DB, JITTER_CENTS = 0.02, 0.3, 0.0
    STAC_OFFSET = -3.0                # cents: staccato takes re the ringing takes of their fret (median of those that read)
    RING_NATURAL: float | None = None # s after the onset where the natural ring of the sustained takes ends (None: to the end)
    SHOT_NEIGHBOURS = 1               # one-shots also draw on the takes of the frets this many semitones away
    CREST_MAX: float | None = None    # dB: see the peak guard in __init__
    CACHE_BYTES = 384 << 20

    def __init__(self, humanize: bool = True, limiter: bool = True, release: float = 1.0, **options):
        super().__init__(**options)
        cal = load_calibration()
        self._cal = cal.get("takes", {})
        self._timbre = cal.get("timbre", {})
        self.humanize, self.limiter, self.release = humanize, limiter, float(release)
        # (group) -> {sample midi: {layer: [take keys]}}
        self._zones: dict = {}
        for k, t in by_key().items():
            if t.inst == self.INST and k in self._cal and "error" not in self._cal[k]:
                self._zones.setdefault(t.group, {}).setdefault(t.midi, {}).setdefault(t.layer, []).append(k)
        for g in self._zones.values():
            for m in g.values():
                for ks in m.values():
                    ks.sort(key=lambda k: by_key()[k].rr)
        self._roots: dict = {}
        self._devs: dict = {}
        # peak guard: a zone whose loudest takes have a harder attack than CREST_MAX (peak over loudness) is turned
        # down by the excess at every velocity (so the velocity law keeps its shape)
        self._zone_trim: dict = {}
        if self.CREST_MAX is not None:
            for m, zone in self._zones.get(self.RING_GROUP, {}).items():
                layers, _ = self._positions(self.RING_GROUP)
                top = [ly for ly in layers if ly in zone][-1]
                crest = float(np.median([self._cal[k]["peak"] - self._cal[k]["lufs"] for k in zone[top]]))
                self._zone_trim[m] = -float(np.clip(crest - self.CREST_MAX, 0.0, 4.0))
        self._cache: OrderedDict = OrderedDict()
        self._cache_bytes = 0
        self.last_gr_db = 0.0
        self.last_takes: list = []

    # ---------------------------------------------------------------------------------------- validation
    def problems(self, notes):
        out = super().problems(notes)
        for e in notes:
            r = e.params.get("release")
            if r is not None and not isinstance(r, bool) and not (0.0 <= float(r) <= 2.0):
                out.append(f"{self.id}: params.release {r} outside 0..2 at t={e.start:.2f}")
            b = e.params.get("bow")
            if b is not None and b not in ("down", "up"):
                out.append(f"{self.id}: params.bow '{b}' is not 'down' or 'up' at t={e.start:.2f}")
        return out

    # ---------------------------------------------------------------------------------------- the line
    def _kind(self, e) -> str:
        a = e.articulation
        if a in self.BOW_ARTS:
            return "bow"
        if a in self.SHOT_GROUPS:
            return "shot"
        return "ring"

    @staticmethod
    def _is_legato(e) -> bool:
        return e.articulation == "legato" or bool(e.params.get("legato"))

    def _plan(self, notes) -> list[_Plan]:
        plans: list[_Plan] = []
        kinds = [self._kind(e) for e in notes]
        connected = [False] * len(notes)
        for i, e in enumerate(notes):
            nxt = None
            for j in range(i + 1, len(notes)):
                sj = notes[j].start
                if sj <= e.start + CHORD_EPS:
                    continue
                if sj >= e.end - OVERLAP_TOL:
                    nxt = j
                    break
            kind = kinds[i]
            derived = self.DERIVED.get(e.articulation)
            if kind == "shot" or derived:
                # one-shots and derived short notes end by themselves; the next note of the line damps the rest
                stop = np.inf if kind == "shot" else e.start + (min(e.duration, self.STAC_LEN) if derived == "stac" else 0.0)
                plans.append(_Plan(kind, stop, "none" if kind == "shot" else "release", notes[nxt].start if nxt is not None else None))
                continue
            if nxt is not None and notes[nxt].start <= e.end + REL_GAP:
                mode = "cut"
                if self._is_legato(notes[nxt]) and kinds[nxt] == kind and not self.DERIVED.get(notes[nxt].articulation):
                    mode = "slur"
                    connected[nxt] = True
                plans.append(_Plan(kind, notes[nxt].start, mode, None))
            else:
                plans.append(_Plan(kind, e.end, "release", notes[nxt].start if nxt is not None else None))
        for p, c in zip(plans, connected):
            p.connected = c
        return plans

    # ---------------------------------------------------------------------------------------- takes
    def _sample_midi(self, group: str, pitch: float) -> int:
        ms = self._zones[group]
        return min(ms, key=lambda m: (abs(m - pitch), m))

    def _positions(self, group: str) -> tuple[list, np.ndarray]:
        pos = LAYER_POS[(self.INST, group)]
        layers = sorted(pos, key=pos.get)
        return layers, np.array([pos[ly] for ly in layers])

    def _choose(self, group: str, pitch: float, d: float, e, rng, hist: dict) -> str:
        """The take for a note: the layer by d (random in the middle half between two layers), then an alternate
        that was not one of the last two on this note."""
        sm = self._sample_midi(group, pitch)
        zone = self._zones[group][sm]
        layers, pos = self._positions(group)
        layers = [ly for ly in layers if ly in zone]
        pos = np.array([LAYER_POS[(self.INST, group)][ly] for ly in layers])
        forced = e.params.get("take")
        if len(layers) == 1 or d <= pos[0]:
            li = 0
        elif d >= pos[-1]:
            li = len(layers) - 1
        else:
            j = int(np.searchsorted(pos, d, side="right") - 1)
            frac = (d - pos[j]) / (pos[j + 1] - pos[j])
            if forced is not None or not self.humanize:
                li = j + (1 if frac >= 0.5 else 0)
            else:
                li = j + (1 if rng.random() < np.clip((frac - 0.25) / 0.5, 0.0, 1.0) else 0)
        keys = zone[layers[li]]
        if forced is not None:
            return keys[int(forced) % len(keys)]
        if group in self.SHOT_GROUPS.values() and self.SHOT_NEIGHBOURS:
            # staccato and ghost takes of one fret can be 0.99 alike: the neighbouring frets' takes join the pool
            for dm in range(1, self.SHOT_NEIGHBOURS + 1):
                for q in (sm - dm, sm + dm):
                    keys = keys + self._zones[group].get(q, {}).get(layers[li], [])
        h = hist.setdefault((group, sm), [])
        if self.humanize:
            avoid = 2 if len(keys) <= 8 else 4
            cand = [k for k in keys if k not in h[-avoid:]] or [k for k in keys if k not in h[-1:]] or keys
            k = cand[int(rng.integers(0, len(cand)))]
        else:
            c = hist.setdefault(("n", group, sm), [0])
            k = keys[c[0] % len(keys)]
            c[0] += 1
        h.append(k)
        del h[:-6]
        return k

    def _root(self, key: str) -> float:
        r = self._roots.get(key)
        if r is None:
            r = self._roots[key] = self._find_root(key)
        return r

    def _find_root(self, key: str) -> float:
        t = by_key()[key]
        c = self._cal[key]
        if t.group not in ("stac", "ghost", "rel"):
            return t.midi + float(c.get("cents", 0.0)) / 100.0
        # the tuning of that note's plucked takes ...
        ref = self._zones.get(self.RING_GROUP, {}).get(t.midi, {})
        cs = [self._cal[k]["cents"] for ks in ref.values() for k in ks if "cents" in self._cal[k]]
        base = float(np.median(cs)) if cs else 0.0
        if t.group != "stac":
            return t.midi + base / 100.0        # ghost notes and release samples have no pitch of their own
        # ... staccato takes are measured on their partials; one that reads implausibly far from the ringing takes
        # of its fret (B0: the estimate fails) gets the median offset of the staccato takes that do read
        lo, hi = base - 35.0, base + 35.0
        own = c.get("cents")
        if own is not None and lo <= own <= hi:
            return t.midi + float(own) / 100.0
        sib = [self._cal[k].get("cents") for k in self._zones["stac"][t.midi]["-"]]
        sib = [v for v in sib if v is not None and lo <= v <= hi]
        return t.midi + (float(np.median(sib)) if sib else base + self.STAC_OFFSET) / 100.0

    def _take_audio(self, key: str, pitch: float, n_need: int) -> tuple[np.ndarray, int]:
        """(the take at `pitch`, float64, at least min(n_need, all of it) samples; samples before the onset)."""
        t = by_key()[key]
        x, pre = playing_audio(t, self._cal[key])
        step = 2.0 ** ((pitch - self._root(key)) / 12.0)
        n_all = int((len(x) - 1) / step)
        pre_o = int(round(pre / step))
        ck = (key, round(float(pitch), 3))
        hit = self._cache.get(ck)
        if hit is not None and len(hit) >= min(n_need, n_all):
            self._cache.move_to_end(ck)
            return hit, pre_o
        n = n_all
        for sec in (1.0, 1.9, 3.0):                    # buckets, so a short note does not cost five seconds of resampling
            if n_need <= int(sec * SR) < n_all:
                n = int(sec * SR)
                break
        y = resample(x, step, out_len=n, start=0.0).astype(np.float64)
        if hit is not None:
            self._cache_bytes -= hit.nbytes
        self._cache[ck] = y
        self._cache.move_to_end(ck)
        self._cache_bytes += y.nbytes
        while self._cache_bytes > self.CACHE_BYTES and len(self._cache) > 1:
            self._cache_bytes -= self._cache.popitem(last=False)[1].nbytes
        return y, pre_o

    # ---------------------------------------------------------------------------------------- timbre
    def _profile(self, group: str, pitch: float, d: float) -> np.ndarray:
        """Band profile (dB re the softest layer) at dynamic d: piecewise linear through the recorded layers,
        continued below the softest and above the loudest with a share of the neighbouring step."""
        tb = self._timbre.get(f"{self.INST}/{group}")
        if not tb:
            return np.zeros(N_BANDS)
        notes = tb["notes"]
        key = str(min((int(k) for k in notes), key=lambda m: (abs(m - pitch), m)))
        pairs = np.asarray(notes[key], dtype=float)                   # (layers - 1, bands)
        pos = np.array([LAYER_POS[(self.INST, group)][ly] for ly in tb["layers"]])
        cum = np.vstack([np.zeros(N_BANDS), np.cumsum(pairs, axis=0)])
        if d <= pos[0]:
            return cum[0] - self.EXTRA_LO * min(pos[0] - d, self.EXTRA_LO_SPAN) / (pos[1] - pos[0]) * pairs[0]
        if d >= pos[-1]:
            return cum[-1] + self.EXTRA_HI * (d - pos[-1]) / (pos[-1] - pos[-2]) * pairs[-1]
        j = int(np.searchsorted(pos, d, side="right") - 1)
        return cum[j] + (d - pos[j]) / (pos[j + 1] - pos[j]) * pairs[j]

    def _take_dev(self, key: str) -> np.ndarray:
        """How this take's band profile differs from the mean of the takes of its note and layer (dB)."""
        dv = self._devs.get(key)
        if dv is None:
            t = by_key()[key]
            sib = self._zones[t.group][t.midi][t.layer]
            own = np.array(self._cal[key]["bands"]) - self._cal[key]["lufs"]
            mean = 10 * np.log10(np.mean([10 ** ((np.array(self._cal[k]["bands"]) - self._cal[k]["lufs"]) / 10.0) for k in sib], axis=0) + 1e-30)
            dv = own - mean
            used = sum(1 for a in BAND_EDGES[:-1] if a * t.f0 < BAND_TOP)
            dv[used:] = dv[used - 1]
            dv[own < own.max() - 65.0] = 0.0          # a band in the noise says nothing
            dv = self._devs[key] = np.clip(dv, -6.0, 6.0)
        return dv

    def _morph(self, y: np.ndarray, group: str, pitch: float, d: float, key: str, pre: int = 0) -> np.ndarray:
        """From the take's own spectrum to the profile of dynamic d: the step between the layers, and TAKE_EVEN
        of what makes this take differ from the other takes of its layer (so a change of take is no jump in
        brightness, and the takes still differ). A filter cascade on octave bands does not land exactly on a
        15 dB step between two neighbouring bands, so the result is measured and corrected once (closed loop)."""
        take = by_key()[key]
        f0 = float(midi_to_hz(pitch))
        g = self._profile(group, pitch, d) - self._profile(group, pitch, take.pos)
        own_group = "bands" in self._cal[key] and take.group == group
        if "bands" in self._cal[key] and self.TAKE_EVEN:
            g = g - self.TAKE_EVEN * self._take_dev(key)
        sos = morph_sos(f0, g, BAND_EDGES, BAND_TOP)
        if sos is None:
            return y
        if own_group and self.MORPH_LOOP:
            # measured on the first 0.4 s after the onset, as the calibration measures the takes
            used = sum(1 for a in BAND_EDGES[:-1] if a * take.f0 < BAND_TOP)
            head = y[: pre + int(0.42 * SR)]
            before = _band_db(head[pre:], f0)
            after = _band_db(signal.sosfilt(sos, head)[pre:], f0)
            err = g - (after - before)
            err[used:] = err[used - 1]
            err[before < before.max() - 65.0] = 0.0
            err = np.clip(err, -8.0, 8.0)
            if np.max(np.abs(err)) > 0.5:
                sos2 = morph_sos(f0, g + err, BAND_EDGES, BAND_TOP)
                sos = sos if sos2 is None else sos2
        return signal.sosfilt(sos, y)

    # ---------------------------------------------------------------------------------------- plucked notes
    def _expr0(self, e) -> float:
        if not e.expr:
            return 1.0
        pts = np.asarray(e.expr, dtype=float)
        return float(np.interp(0.0, pts[:, 0], pts[:, 1]))

    def _fade_at(self, y: np.ndarray, at: int, before: float, after: float) -> np.ndarray:
        """Fade y out around sample `at` (raised cosine from `before` s before it to `after` s after it)."""
        a = max(0, at - int(before * SR))
        b = min(len(y), at + int(after * SR))
        if a >= len(y):
            return y
        if b <= a:
            return y[:a]
        y = y[:b]
        y[a:b] *= rise(b - a)[::-1]
        return y

    def _pluck(self, e, plan: _Plan, n_room: int, rng, hist: dict) -> tuple[np.ndarray, int]:
        """(audio, samples before the note start)."""
        art = e.articulation
        derived = self.DERIVED.get(art)
        group = self.SHOT_GROUPS.get(art, self.RING_GROUP)
        pitch = float(e.pitch)
        d = float(np.clip(e.velocity / 127.0 * self._expr0(e), 0.0, 1.0))
        jit = 0.0
        if self.humanize:
            d = float(np.clip(d * np.exp(rng.normal(0.0, self.JITTER_D)), 0.0, 1.0))
            jit = float(rng.normal(0.0, self.JITTER_DB))
            if self.JITTER_CENTS:               # five intonations per note (so the resampled takes are found again)
                pitch += self.JITTER_CENTS * float(rng.integers(-2, 3)) / 100.0
        key = self._choose(group, pitch, d, e, rng, hist)
        self.last_takes.append(key)
        take = by_key()[key]
        period = SR / float(midi_to_hz(pitch))
        # how much of the take is needed, counted from its start: up to the stop and a little more
        n_stop = n_room if plan.kind == "shot" else int(round((plan.stop - e.start) * SR))
        n_want = int(0.2 * SR) + max(n_stop + int(0.3 * SR), int(LOUD_SEC * SR))
        y_full, pre = self._take_audio(key, pitch, n_want)
        y = y_full[:n_want].copy()
        # timbre morph: from the take's recorded dynamic to d (a group without layers borrows the plucked notes' profile)
        mgroup = group if f"{self.INST}/{group}" in self._timbre else self.RING_GROUP
        y = self._morph(y, mgroup, pitch, d, key, pre)
        # level: the loudness the law asks for, measured on this note
        target = REF_LUFS + float(law_db(d, LAW_PLUCK)) + self.SHOT_DB.get(group, 0.0) + jit
        target += self._zone_trim.get(take.midi, 0.0) if group == self.RING_GROUP else 0.0
        if derived == "dead":
            target += self.DEAD_DB
        y *= 10 ** ((target - loudness_mmax(y, LOUD_SEC + pre / SR)) / 20.0)
        lead = pre                              # samples of y before the note's start
        skip = 0
        if plan.connected:                      # hammered on: no pluck, the take starts after its attack
            skip = pre + int(max(self.LEGATO_SKIP * SR, 1.5 * period))
            y = y[skip:]
            fi = min(len(y), int(0.030 * SR))
            y[:fi] *= rise(fi)
            y *= 10 ** (self.LEGATO_DB / 20.0)
            lead = 0
        if plan.kind == "shot":
            if group == "ghost":                # a dead note does not ring: the takes' long low ring is faded out
                a = lead + int(0.22 * SR)
                if len(y) > a:
                    nf = min(len(y) - a, int(0.35 * SR))
                    y = y[: a + nf]
                    y[a:] *= rise(nf)[::-1]
        else:
            n_off = lead + n_stop
            if derived == "dead":               # the left hand lies on the string: dull, gone in a tenth of a second
                n_off = lead + int(0.006 * SR)
                lp = signal.butter(2, min(max(260.0, 7.0 * float(midi_to_hz(pitch))), 0.4 * SR), "low", fs=SR, output="sos")
                y = signal.sosfilt(lp, y)
            need = n_off + int(0.25 * SR)
            if self.RING_NATURAL is not None and not derived:
                # the library fades every file out from RING_NATURAL on: a note held past it is continued from the
                # natural ring before the fade
                nat = pre + int(self.RING_NATURAL * SR) - skip
                if need > nat and len(y) >= nat:
                    y = ring_extend(y[:nat], need, period)
            if len(y) < need:
                y = np.concatenate([y, np.zeros(need - len(y))])
            if plan.mode == "cut":
                y = self._fade_at(y, n_off, 0.012, 0.004)
            elif plan.mode == "slur":
                y = self._fade_at(y, n_off, 0.0, 0.030)
            else:
                y = self._stop(y, n_off, e, pitch, period, derived, rng, hist)
        # the next note of the line damps whatever is left
        if plan.cut is not None:
            y = self._fade_at(y, lead + int(round((plan.cut - e.start) * SR)), 0.012, 0.004)
        return y, lead

    def _stop(self, y: np.ndarray, n_off: int, e, pitch: float, period: float, derived, rng, hist: dict) -> np.ndarray:
        amount = e.params.get("release", self.release)
        amount = (1.0 if amount else 0.0) if isinstance(amount, bool) else float(amount)
        t60 = 0.16 if derived == "dead" else (0.12 if derived == "stac" else self.STOP_T60)
        if self.REL_GROUP is None or amount <= 0.0 or derived or n_off >= len(y):
            g = damper_gain(len(y), n_off, t60)
            return (y * g)[: min(len(y), n_off + int(1.6 * t60 * SR) + 64)]
        # the recorded stop of this note, level-matched and lined up with the ringing string
        sm = self._sample_midi(self.REL_GROUP, pitch)
        keys = self._zones[self.REL_GROUP][sm]["-"]
        h = hist.setdefault(("rel", sm), [])
        forced = e.params.get("take")
        if forced is not None or not self.humanize:
            rk = keys[int(forced or 0) % len(keys)]
        else:
            cand = [k for k in keys if k not in h[-1:]] or keys
            rk = cand[int(rng.integers(0, len(cand)))]
        h.append(rk)
        del h[:-2]
        r, _ = self._take_audio(rk, pitch, int(2.0 * SR))
        w = int(1.5 * period)
        p = int(np.ceil(period))
        seg = y[n_off: n_off + w + p]
        lag, _ = xcorr_lag(r[:w], seg, p) if len(seg) >= w + 8 else (0, 0.0)
        nx = n_off + lag
        a0 = max(0, nx - 2 * p)
        lvl_s = np.sqrt(np.mean(y[a0: nx + 1] ** 2) + 1e-30)
        lvl_r = np.sqrt(np.mean(r[: 2 * p] ** 2) + 1e-30)
        g = min(lvl_s / lvl_r, 4.0) * amount
        xf = int(np.clip(0.5 * period, 0.003 * SR, 0.012 * SR))
        out = np.zeros(nx + len(r))
        k = min(len(y), nx + xf)
        out[:k] = y[:k]
        fo = rise(xf)[::-1]
        m = max(0, k - nx)
        out[nx: nx + m] *= fo[:m]
        rr = r * g
        rr[:xf] *= rise(xf)
        out[nx:] += rr
        return out

    # ---------------------------------------------------------------------------------------- render
    def _bow(self, e, plan, n_room, rng, state):
        raise NotImplementedError

    def render_notes(self, notes, n, rng):
        out = np.zeros(n, dtype=np.float64)
        plans = self._plan(notes)
        hist: dict = {}
        state: dict = {"bow": 0, "last_bow": None}
        self.last_takes = []
        for e, plan in zip(notes, plans):
            s0 = int(round(e.start * SR))
            n_room = max(1, int(round((e.duration + self.tail) * SR)))
            if plan.kind == "bow":
                y, pre = self._bow(e, plan, n_room, rng, state)
            else:
                y, pre = self._pluck(e, plan, n_room + int(0.02 * SR), rng, hist)
            # everything of this note ends inside its duration + tail
            lim = pre + n_room
            if len(y) > lim:
                y = y[:lim]
                nf = min(len(y), int(0.03 * SR))
                y[len(y) - nf:] *= rise(nf)[::-1]
            mix_into(out, y, s0 - pre)
        st = np.stack([out, out], axis=1)
        self.last_gr_db = 0.0
        if self.limiter:
            st, self.last_gr_db = safety_limiter(st, threshold_db=-1.5)
        return st


# ------------------------------------------------------------------------------------------ the three ids
class BassElectric(RhythmBass):
    id = "bass_electric"
    name = "Electric bass, fingers (Karoryfer Black And Blue Basses: black five-string hollowbody), sounding pitch: an octave below written"
    INST = "black"
    ranges = {"sustain": (23, 64), "legato": (23, 64), "staccato": (23, 64), "ghost": (23, 64)}   # B0..E4 sounding
    RING_ARTS = ("sustain", "legato")
    SHOT_GROUPS = {"staccato": "stac", "ghost": "ghost"}
    REL_GROUP = "rel"
    RING_NATURAL = 3.3


class BassElectricPick(RhythmBass):
    id = "bass_electric_pick"
    name = "Electric bass, pick (Karoryfer Black And Blue Basses: blue five-string solidbody), sounding pitch: an octave below written"
    INST = "blue"
    ranges = {"sustain": (23, 63), "legato": (23, 63), "staccato": (23, 63), "ghost": (23, 63)}   # B0..D#4 sounding
    RING_ARTS = ("sustain", "legato")
    DERIVED = {"staccato": "stac", "ghost": "dead"}
    RING_NATURAL = 3.3
    # only f and ff were recorded: below f the timbre goes on changing at the rate recorded between the two
    EXTRA_LO, EXTRA_LO_SPAN = 1.0, 0.45


class BassUpright(RhythmBass):
    id = "bass_upright"
    name = "Upright bass, jazz pizzicato and arco (Karoryfer Meatbass: a 1958 double bass), sounding pitch: an octave below written"
    INST = "meat"
    ranges = {"pizzicato": (21, 62), "ghost": (21, 62), "sustain": (24, 70), "legato": (24, 70)}
    RING_ARTS = ("pizzicato",)
    RING_GROUP = "pizz"
    DERIVED = {"ghost": "dead"}
    BOW_ARTS = ("sustain", "legato")
    STOP_T60 = 0.16
    JITTER_CENTS = 0.6
    CREST_MAX = 12.0
    BOW_RELEASE_T60 = 0.30
    BOW_SKIP_EXTRA = 0.05
    BOW_TAKE_EVEN = 1.0               # bowed takes differ in bow place and pressure: each is brought to its layer's mean spectrum

    def _kind(self, e) -> str:
        return "bow" if e.articulation in self.BOW_ARTS else "ring"

    def _bow_take(self, pitch: float, d: float, direction: int, e, rng) -> str:
        sm = self._sample_midi("arco", pitch)
        zone = self._zones["arco"][sm]
        layers, pos = self._positions("arco")
        layers = [ly for ly in layers if ly in zone]
        pos = np.array([LAYER_POS[(self.INST, "arco")][ly] for ly in layers])
        if d <= pos[0]:
            li = 0
        elif d >= pos[-1]:
            li = len(layers) - 1
        else:
            j = int(np.searchsorted(pos, d, side="right") - 1)
            li = j + (1 if (d - pos[j]) / (pos[j + 1] - pos[j]) >= 0.5 else 0)
        keys = zone[layers[li]]
        return keys[direction % len(keys)]

    def _bow(self, e, plan, n_room, rng, state):
        pitch = float(e.pitch)
        dur = max(0.02, plan.stop - e.start)
        n_dur = int(round(dur * SR))
        # dynamic over the note at control rate
        hop = 256
        tb = np.arange(0, n_dur + int(0.6 * SR) + hop, hop) / SR
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            ex = np.interp(np.minimum(tb, e.duration), pts[:, 0], pts[:, 1])
        else:
            ex = np.ones(len(tb))
        dt = np.clip(e.velocity / 127.0 * ex, 0.0, 1.0)
        held = dt[: max(1, n_dur // hop)]
        d_lo, d_hi = float(held.min()), float(held.max())
        d_ref = float(np.sqrt(np.mean(held ** 2)))
        # bow direction: a slur keeps the bow, anything else changes it
        want = e.params.get("bow")
        if want is not None:
            direction = 0 if want == "down" else 1
        elif plan.connected and state["last_bow"] is not None:
            direction = state["last_bow"]
        else:
            direction = state["bow"] % 2
            state["bow"] += 1
        state["last_bow"] = direction
        key = self._bow_take(pitch, d_ref, direction, e, rng)
        self.last_takes.append(key)
        take = by_key()[key]
        cal = self._cal[key]
        y_full, pre = self._take_audio(key, pitch, 1 << 30)
        step = 2.0 ** ((pitch - self._root(key)) / 12.0)
        la, lb = pre + int(cal["loop_a"] * SR / step), pre + int(cal["loop_b"] * SR / step)
        period = SR / float(midi_to_hz(pitch))
        skip = 0
        if plan.connected:
            skip = min(pre + int((cal["attack"] + self.BOW_SKIP_EXTRA) * SR / step), la)
        rel_n = int(1.7 * self.BOW_RELEASE_T60 * SR)
        need = skip + n_dur + rel_n + (0 if plan.connected else pre)
        y = y_full
        if need > lb:
            y = loop_extend(y_full[:lb], need + 16, la, lb, period)
        y = np.array(y[skip: need], dtype=np.float64)
        if len(y) < need - skip:
            y = np.concatenate([y, np.zeros(need - skip - len(y))])
        lead = 0 if plan.connected else pre
        # timbre: two morphs of the same take (the softest and the loudest moment of the note), both at one
        # loudness, blended along d(t); level: the velocity law along d(t)
        ref = y_full[la: min(lb, la + int(1.5 * SR))]
        dev = self._take_dev(key)
        f0 = float(midi_to_hz(pitch))

        def version(d):
            g = self._profile("arco", pitch, d) - self._profile("arco", pitch, take.pos) - self.BOW_TAKE_EVEN * dev
            sos = morph_sos(f0, g, BAND_EDGES, BAND_TOP)
            v = y if sos is None else signal.sosfilt(sos, y)
            r = ref if sos is None else signal.sosfilt(sos, ref)
            return v * 10 ** ((REF_LUFS + float(law_db(d_ref, LAW_BOW)) - loudness_mmax(r)) / 20.0)

        t = (np.arange(len(y)) - lead) / SR
        if d_hi - d_lo < 0.03:
            out = version(d_ref)
        else:
            w = np.interp(t, tb, np.clip((dt - d_lo) / (d_hi - d_lo), 0.0, 1.0))
            out = version(d_lo) * (1.0 - w) + version(d_hi) * w
        out = out * 10 ** (np.interp(t, tb, law_db(dt, LAW_BOW) - law_db(d_ref, LAW_BOW)) / 20.0)
        if self.humanize:
            out *= 10 ** (float(rng.normal(0.0, 0.2)) / 20.0)
        n_off = lead + n_dur
        if plan.connected:
            fi = min(len(out), int(0.07 * SR))
            out[:fi] *= rise(fi)
        if plan.mode == "slur":
            out = self._fade_at(out, n_off, 0.0, 0.09)
        elif plan.mode == "cut":
            out = self._fade_at(out, n_off, 0.03, 0.03)
        else:
            out = (out * damper_gain(len(out), n_off, self.BOW_RELEASE_T60, onset=0.03))[: n_off + rel_n]
            nf = min(len(out), int(0.05 * SR))
            out[len(out) - nf:] *= rise(nf)[::-1]
        if plan.cut is not None:
            out = self._fade_at(out, lead + int(round((plan.cut - e.start) * SR)), 0.02, 0.01)
        return out, lead
