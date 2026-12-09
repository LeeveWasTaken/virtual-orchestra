"""Glockenspiel: VCSL "Idiophones/Struck Idiophones/Glockenspiel" (CC0), three dynamic layers (soft, medium,
loud) x six bars (G5 C6 G6 C7 G7 C8 sounding; G7 has no loud take). The library's single loud G#7 has no
soft/medium partner on the same bar, so a velocity crossfade would mix two different bars (their identical
fundamentals then interfere at random phase): it is not used. The VSCO 2 CE Percussion/Glock files are
byte-identical to the VCSL "medium" layer, so they add nothing.

The file names are one octave LOW against MIDI (glock_medium_C5 sounds C6 = 1053.6 Hz, i.e. the library's
glockenspiel is tuned about +12 cents sharp). Every sample's f0 is measured (calibration.json) and corrected.

Built on core.sampler (Zone, ArtSpec, Sampler helpers) with its own struck-note loop:
  * samples are pre-processed once: high-pass at 0.7 x the bar's fundamental (rumble, sympathetic low bars), leading
    silence trimmed to 1.5 ms before the onset, soft/loud layers time-aligned to the medium layer of the same
    bar (cross-correlation, so a velocity crossfade sums coherently), a 0.4 s end fade (soft layer: cut at 4 s)
  * velocity crossfades linearly between the two neighbouring layers OF THE SAME BAR (aligned = coherent) and
    sets the level; on G7 (no loud take) the medium layer is the top layer
  * never looped: a decaying bar must not be loop-extended (silence after the sample end)
  * round robin across neighbouring bars: repeated notes alternate between the nearest and the second
    nearest recorded bar when that one is within 5.5 semitones (every pitch has two bars) (a real timbre change, not a copy), plus a small
    per-stroke level variation
  * mallet asynchrony: notes of a chord (same start) are spread over 0-4 ms, as two/four mallets never land
    in the same 0.1 ms; otherwise the hard transients of all bars add coherently
  * sustain = the player damps the bar with the hand at note-off (0.22 s release); hit = let ring (<= 6.3 s)
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy import signal

from core import SR
from core.analysis import lufs_momentary_max, measure_f0
from core.dsp import mix_into, release_curve
from core.paths import library
from core.resample import resample
from core.samples import load_sample
from core.sampler import ArtSpec, Sampler, Zone
from core.theory import midi_to_hz, name_to_midi

from bells_common import interp_gain, load_calibration, rise, safety_limiter

LOW, HIGH = 79, 108
SUB_HP = 0.7           # high-pass at 0.7 x the bar's fundamental (zero-phase, 4th order)
RR_SPAN = 5.5          # semitones: the second-nearest bar joins the round robin if it is this close
LAYERS = {"soft": 0.22, "medium": 0.6, "loud": 0.95}
DIR = ("Idiophones", "Struck Idiophones", "Glockenspiel")


def sample_files() -> list[tuple[Path, int, str]]:
    """(path, nominal sounding MIDI = file name + 12, layer name)."""
    d = library("vcsl").joinpath(*DIR)
    out = []
    for p in sorted(d.glob("glock_*_*.wav")):
        _, layer, note, _ = p.stem.split("_")
        if note == "G#6":          # orphan loud take (see module doc)
            continue
        out.append((p, name_to_midi(note) + 12, layer))
    return out


@lru_cache(maxsize=64)
def _trimmed(path: str) -> np.ndarray:
    x = np.asarray(load_sample(path), dtype=np.float64)
    # nothing below a bar's own fundamental belongs to that bar: the recordings carry sympathetic ringing of
    # the low bars and rumble, which pitch-shifting would move to non-D-minor frequencies (v1: 250 Hz HP only)
    nom = name_to_midi(Path(path).stem.split("_")[2]) + 12
    sos = signal.butter(4, SUB_HP * midi_to_hz(nom), "high", fs=SR, output="sos")
    x = signal.sosfiltfilt(sos, x, axis=0)
    a = np.abs(x).max(axis=1)
    on = int(np.argmax(a > 0.05 * a.max()))
    s0 = max(0, on - int(0.0015 * SR))
    return x[s0:].copy()


@lru_cache(maxsize=64)
def processed(path: str, shift: int = 0) -> np.ndarray:
    """High-passed, onset-trimmed, aligned (shift > 0 delays, < 0 advances), end-faded; (n, 2) float32."""
    x = _trimmed(path)
    if shift > 0:
        x = np.concatenate([np.zeros((shift, 2)), x])
    elif shift < 0:
        x = x[-shift:].copy()
    f = min(len(x) // 4, int(0.4 * SR))
    x[len(x) - f:] *= rise(f)[::-1][:, None]
    x[:16] *= rise(16)[:, None]
    return np.ascontiguousarray(x, dtype=np.float32)


def _align(ref: np.ndarray, x: np.ndarray, f0: float) -> int:
    """Lag (samples) that best aligns x to ref around the fundamental, over the first 40 ms (+-1.5 ms)."""
    sos = signal.butter(2, [f0 / 1.5, f0 * 1.5], "band", fs=SR, output="sos")
    n = int(0.04 * SR)
    a = signal.sosfilt(sos, ref[:n].mean(axis=1))
    b = signal.sosfilt(sos, x[:n].mean(axis=1))
    m = int(min(0.6 * SR / f0, 0.0015 * SR))      # the trimmed onsets agree within a fraction of a period
    lags = np.arange(-m, m + 1)
    cc = [np.dot(a[max(0, L):n + min(0, L)], b[max(0, -L):n - max(0, L)]) for L in lags]
    return int(lags[int(np.argmax(cc))])


def measure_zones() -> dict:
    """Per sample: f0 (cents vs nominal, measured), alignment shift to the medium layer, loudness."""
    files = sample_files()
    med = {nom: p for p, nom, layer in files if layer == "medium"}
    out = {}
    for p, nom, layer in files:
        shift = 0
        if layer != "medium" and nom in med:
            shift = _align(_trimmed(str(med[nom])), _trimmed(str(p)), midi_to_hz(nom))
        x = processed(str(p), shift)
        m = measure_f0(x, midi_to_hz(nom), t0=0.05, t1=min(1.2, len(x) / SR), search_cents=150)
        out[p.name] = {"nominal_midi": nom, "layer": layer, "cents": round(m["cents"], 2),
                       "root": round(nom + m["cents"] / 100.0, 4), "shift": shift,
                       "lufs_mmax": round(lufs_momentary_max(x), 2), "seconds": round(len(x) / SR, 2)}
    # correlation of neighbouring layers of the same bar (after alignment and loudness normalisation), over
    # the first 0.4 s: the crossfade divides by sqrt(wa^2 + wb^2 + 2 rho wa wb) to keep the power constant
    pairs: dict = {}
    by_bar: dict = {}
    for p, nom, layer in files:
        by_bar.setdefault(nom, {})[LAYERS[layer]] = p
    for nom, lay in by_bar.items():
        ks = sorted(lay)
        for a, b in zip(ks[:-1], ks[1:]):
            xa = processed(str(lay[a]), out[lay[a].name]["shift"])[: int(0.4 * SR)].mean(axis=1).astype(np.float64)
            xb = processed(str(lay[b]), out[lay[b].name]["shift"])[: int(0.4 * SR)].mean(axis=1).astype(np.float64)
            m = min(len(xa), len(xb))
            rho = float(np.dot(xa[:m], xb[:m]) / np.sqrt(np.dot(xa[:m], xa[:m]) * np.dot(xb[:m], xb[:m])))
            pairs[f"{nom}:{a}-{b}"] = round(rho, 3)
    return {"samples": out, "pairs": pairs, "reference_lufs": -20.0}


class Glockenspiel(Sampler):
    id = "glockenspiel"
    name = "Glockenspiel (VCSL, 3 layers)"
    family = "mallets"
    ranges = {"sustain": (LOW, HIGH), "hit": (LOW, HIGH)}
    max_polyphony = 4
    tail = 7.0
    DYN_RANGE_DB = 22.0

    def __init__(self, pitch_trim: bool = True, **options):
        super().__init__(**options)
        gcal = load_calibration().get("glockenspiel", {})
        cal = gcal.get("samples", {})
        self._rho = gcal.get("pairs", {})
        self.pitch_trim = pitch_trim
        self._shift = {}
        zones = []
        for p, nom, layer in sample_files():
            c = cal.get(p.name, {})
            self._shift[str(p)] = int(c.get("shift", 0))
            zones.append(Zone(path=p, root=c.get("root", nom), lokey=LOW - 1, hikey=HIGH + 1, layer=LAYERS[layer],
                              gain_db=-20.0 - c.get("lufs_mmax", -20.0)))
        common = dict(zones=zones, attack=0.0003, dyn_range_db=self.DYN_RANGE_DB, vel_curve=1.0)
        self.arts["sustain"] = ArtSpec(release=0.22, release_shape=3.5, one_shot=False, **common)
        self.arts["hit"] = ArtSpec(release=0.6, release_shape=3.0, one_shot=True, max_len=6.3, **common)
        self._cache: dict = {}
        self._nominals = sorted({nom for _, nom, _ in sample_files()})
        self.last_gr_db = 0.0

    def dyn_gain_db(self, d, spec):
        """The curve flattens at the top: a harder mallet adds brightness (the loud layer) more than level."""
        return -spec.dyn_range_db * (1.0 - np.clip(d, 0.0, 1.0)) ** 1.4

    def pitch_gain_db(self, p: float) -> float:
        if not self.pitch_trim:
            return 0.0
        return interp_gain(load_calibration().get("glockenspiel_pitch_trim_db", {}), p)

    def bars(self, spec) -> dict:
        """nominal bar -> {layer position: zone}."""
        out: dict = {}
        for z in spec.zones:
            out.setdefault(int(round(z.root)), {})[round(z.layer, 4)] = z
        return out

    def choose_bar(self, spec, pitch, rr) -> dict:
        bars = self.bars(spec)
        order = sorted(bars, key=lambda b: (abs(next(iter(bars[b].values())).root - pitch), b))
        cands = [order[0]]
        if len(order) > 1 and abs(next(iter(bars[order[1]].values())).root - pitch) <= RR_SPAN:
            cands.append(order[1])
        return bars[cands[rr % len(cands)]]

    def play(self, z, pitch, n_out):
        key = (str(z.path), round(pitch, 4))
        full = self._cache.get(key)
        if full is None:
            x = processed(str(z.path), self._shift.get(str(z.path), 0))
            step = 2.0 ** ((pitch - z.root) / 12.0)
            full = resample(x, step, out_len=int((len(x) - 1) / step), start=0.0)
            if len(self._cache) > 256:
                self._cache.clear()
            self._cache[key] = full
        y = np.zeros((n_out, 2), dtype=np.float32)
        seg = full[:n_out]
        y[:len(seg)] = seg
        return y

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        nstart: dict = {}
        for e in notes:
            k = round(e.start, 4)
            nstart[k] = nstart.get(k, 0) + 1
        rr: dict = {}
        for e in notes:
            spec = self.arts[e.articulation]
            dt = float(rng.uniform(0.0, 0.004)) if nstart[round(e.start, 4)] > 1 else 0.0
            vary_db = float(rng.normal(0, 0.4))
            k = round(e.pitch, 2)
            i_rr = rr.get(k, 0)
            rr[k] = i_rr + 1
            gate = spec.max_len if spec.one_shot else e.duration
            n_note = int((gate + spec.release) * SR)
            gate_s = min(n_note, int(gate * SR))
            d = float(np.clip((e.velocity / 127.0) ** spec.vel_curve, 0.0, 1.0))
            bar = self.choose_bar(spec, e.pitch, i_rr)
            levels = sorted(bar)
            level_db = float(self.dyn_gain_db(d, spec)) + self.pitch_gain_db(e.pitch) + vary_db
            if len(levels) == 1:
                weights = {levels[0]: 1.0}
            else:
                lv = np.array(levels)
                dc = float(np.clip(d, lv[0], lv[-1]))
                j = int(np.clip(np.searchsorted(lv, dc, side="right") - 1, 0, len(lv) - 2))
                frac = (dc - lv[j]) / (lv[j + 1] - lv[j])
                wa, wb = 1.0 - frac, frac                                   # same bar, aligned takes
                bar_id = int(round(next(iter(bar.values())).root))
                nom = min(self._nominals, key=lambda q: abs(q - bar_id))
                rho = float(self._rho.get(f"{nom}:{levels[j]}-{levels[j + 1]}", 0.0))
                norm = 1.0 / np.sqrt(max(wa * wa + wb * wb + 2 * rho * wa * wb, 1e-6))
                weights = {levels[j]: wa * norm, levels[j + 1]: wb * norm}
            buf = np.zeros((n_note, 2), dtype=np.float64)
            for layer, w in weights.items():
                if w < 1e-3:
                    continue
                z = bar[layer]
                buf += self.play(z, float(e.pitch), n_note) * (w * 10 ** ((level_db + z.gain_db) / 20.0))
            a = max(1, int(spec.attack * SR))
            buf[:a] *= rise(a)[:, None]
            if n_note > gate_s:
                buf[gate_s:] *= release_curve(n_note - gate_s, spec.release_shape)[:, None]
            mix_into(out, buf, int(round((e.start + dt) * SR)))
        if self.options.get("limiter", True):
            out, self.last_gr_db = safety_limiter(out, threshold_db=-1.8)   # hard-mallet transients: inter-sample overs
        return out
