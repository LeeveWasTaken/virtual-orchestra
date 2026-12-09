"""Steel pan (tenor pan): the samples of jSteelDrum v2, their preprocessing and measurement, and the instrument.

Source (see README): jSteelDrum v2 by Jeff Learman, public domain (Unlicense), library key "jsteeldrum": a
hand-made tenor pan from Trinidad, 24 pads C4..B5, 368 FLAC files (16-bit, 44.1 kHz, stereo) named
  jsdb_<midi>_<note>_<layer>[-<take>].flac        the low octave, re-recorded for version 2 (2021)
  SteelDrum_<midi>_<note>_<layer>[-<take>].flac   the high octave and every pad's hardest layer (version 1)
with the layers 1, 2, 3, 3a, 4 from soft to hard (3a exists for the low octave only; the author's SFZ plays layer 3
in its place for the high octave, and so do we) and 1 to 6 takes per pad and layer (median 3).

What the files are (measured, mallets_calibrate.py steel_pan prints it again):
  * every pad sounds the note of its name (no octave offset), -27..+22 cents from equal temperament;
  * the files are peak-normalised, so the recorded levels say nothing about dynamics: the velocity law is ours;
  * the microphones were a mid/side pair, but the FILES are already left/right (README: how that was checked);
  * a hard stroke starts sharp and settles (D4, layer 3a: +72 cents in the first 60 ms, +5 after 0.6 s): that is
    the pan, not the recording;
  * most pads sound TWO components a few Hz apart (B5: a second one 15 cents above the note, 0-8 dB under it):
    another pad ringing along that is not in tune with this one. core.analysis.measure_f0 then hears one or the
    other, from take to take.

pan_processed(take): zero-phase high-pass at HP_RATIO x the pad's fundamental; then the take's CUTS (calibration):
every component near the note that is not the strongest one and stands less than KEEP_DB under it is lowered to
KEEP_DB under it by a narrow zero-phase cut (1.3-3 Hz wide, at most MAX_CUT_DB), so every take has ONE pitch and
keeps a gentle beat; then onset trimmed, tail faded where the decay meets the noise floor, alignment shift: the
same treatment as the bars in mallets_takes.py. Each take is tuned by its own pitch as measure_f0 hears it between
30 and 600 ms (the contract's measure), so the loud part of every stroke sits on the note.

SteelPan plays it the way the folder plays its bars (MalletInstrument: one stroke = the takes of ONE pad, velocity
crossfades the two neighbouring layers with constant power, rolls are strokes with contact damping, end_fit, the
safety limiter). What is different here:
  * repeated strokes take the next recorded TAKE of the same pad and layer (no neighbouring bar is needed);
  * the range is the 24 recorded pads, nothing beyond (the B5 pad shifted up did not keep its pitch);
  * two mallets: polyphony 2, and two rolled notes at once share the hands (each note gets every second stroke).
"""
from __future__ import annotations

import re
from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache
import numpy as np
from scipy import signal

from core import SR
from core.analysis import lufs_momentary_max, measure_f0, peak_db, spectral_centroid
from core.dsp import biquad, mix_into
from core.paths import library
from core.resample import resample
from core.sampler import ArtSpec, Sampler, Zone
from core.samples import load_sample
from core.theory import midi_to_hz

from mallets_common import end_fit, load_calibration
from mallets_player import D_REF, MalletInstrument
from mallets_takes import _tail_end, envelope_db, rise

SECTION = "steel_pan"            # this instrument's part of calibration.json
PAN_VERSION = "pan4"             # bump when pan_processed() or the measurement changes
HP_RATIO = 0.6
KEEP_DB = 12.0                   # a second component near the note is lowered until it is this far under the note
MAX_CUT_DB = 22.0
MIN_SEP_HZ = 3.2                 # components closer than this to the note cannot be told apart: left alone
LAYERS = ("1", "2", "3", "3a", "4")
# where each recorded layer sits on the d = velocity/127 axis: the centres of the author's own velocity
# crossfades (jSteelDrum.sfz: full at <= 21, 52-53, 76-77, 100-101, >= 120)
LAYER_POS = {"1": 0.165, "2": 0.415, "3": 0.60, "3a": 0.79, "4": 0.945}
PAD_LO, PAD_HI = 60, 83          # C4..B5: the pads that were recorded

# Takes left out by a rule on the measurements (mallets_calibrate.py steel_pan applies it and writes the reason
# into calibration.json; the instrument skips every take flagged there):
#   "two pitches": AFTER its cuts, between 30 and 600 ms the spectrum around the note still has a second peak
#   within AMBIG_DB of the strongest one and more than AMBIG_CENTS away (a hard stroke that glides through
#   several Hz, which no narrow cut removes): no single tuning fits it. A pad and layer always keeps at least
#   two takes.
AMBIG_DB = 4.0
AMBIG_CENTS = 12.0


@dataclass(frozen=True)
class PanTake:
    key: str          # file stem: "jsdb_060__C4_3a-1"
    path: str
    pad: int          # MIDI note of the pad (as the file is numbered; measured: it sounds there)
    layer: str        # 1 | 2 | 3 | 3a | 4
    take: int         # 0 = the file without a "-n" suffix

    @property
    def pos(self) -> float:
        return LAYER_POS[self.layer]


@lru_cache(maxsize=1)
def pan_takes() -> tuple[PanTake, ...]:
    """Every sample of the library, sorted by pad, layer and take."""
    lib = library("jsteeldrum")      # the archive unpacks into one folder named after the pinned commit
    root = lib / "flac" if (lib / "flac").is_dir() else next(lib.glob("*/flac"))
    out = []
    for p in root.glob("*.flac"):
        m = re.match(r"(?:jsdb|SteelDrum)_(\d{3})_+[A-G]b?\d_(\da?)(?:-(\d))?\.flac$", p.name)
        if m:
            out.append(PanTake(p.stem, str(p), int(m.group(1)), m.group(2), int(m.group(3) or 0)))
    return tuple(sorted(out, key=lambda t: (t.pad, LAYERS.index(t.layer), t.take)))


def _load(path: str) -> np.ndarray:
    """core.samples.load_sample without its in-memory cache (it would keep all 368 files, 280 MB; the instrument
    keeps what it plays in its own bounded cache)."""
    return getattr(load_sample, "__wrapped__", load_sample)(path)


@lru_cache(maxsize=48)
def pan_processed(path: str, pad: int, shift: int = 0, cuts: tuple = ()) -> np.ndarray:
    """High-passed, cut (cuts = ((hz, depth dB, width Hz), ...)), onset-trimmed, tail-faded and shifted (> 0
    delays, < 0 advances) take: (n, 2) float32."""
    x = np.asarray(_load(path), dtype=np.float64)
    sos = signal.butter(4, HP_RATIO * midi_to_hz(pad), "high", fs=SR, output="sos")
    x = signal.sosfiltfilt(sos, x, axis=0)
    if cuts:
        # zero-phase: half the depth forwards, half backwards. The file is padded with silence first, so what the
        # backward pass rings BEFORE the stroke falls into the padding and is cut off with it.
        npad = int(0.8 * SR)
        z = np.concatenate([np.zeros((npad, 2)), x, np.zeros((npad, 2))])
        for hz, depth, width in cuts:
            z = signal.sosfiltfilt(biquad("peak", hz, hz / width, -0.5 * depth), z, axis=0, padtype=None)
        x = z[npad:npad + len(x)]
    a = np.abs(x).max(axis=1)
    on = int(np.argmax(a > 0.05 * a.max()))
    x = x[max(0, on - int(0.0015 * SR)):]
    x = x[:_tail_end(x.mean(axis=1))].copy()
    if shift > 0:
        x = np.concatenate([np.zeros((shift, 2)), x])
    elif shift < 0:
        x = x[-shift:].copy()
    fi = int(0.0008 * SR)
    x[:fi] *= rise(fi)[:, None]
    fo = int(np.clip(0.3 * len(x), 0.04 * SR, 0.8 * SR))
    x[len(x) - fo:] *= rise(fo)[::-1][:, None]
    return np.ascontiguousarray(x, dtype=np.float32)


# ------------------------------------------------------------------------------------------ measurement
def _lines(x: np.ndarray, f0: float, t1: float | None = 0.6, span: float = 130.0) -> list[tuple[float, float]]:
    """Spectral peaks within +-span cents of f0 from 30 ms to t1 (None: the end): [(Hz, dB)], strongest first."""
    m = np.asarray(x, dtype=np.float64).mean(axis=1)
    m = m[int(0.03 * SR): len(m) if t1 is None else int(t1 * SR)]
    m = m - m.mean()
    nfft = 1 << int(np.ceil(np.log2(len(m) * 16)))
    S = 20 * np.log10(np.abs(np.fft.rfft(m * np.hanning(len(m)), nfft)) + 1e-20)
    fr = np.fft.rfftfreq(nfft, 1 / SR)
    sel = (fr >= f0 * 2 ** (-span / 1200)) & (fr <= f0 * 2 ** (span / 1200))
    pk, _ = signal.find_peaks(S[sel])
    return sorted(((float(fr[sel][i]), float(S[sel][i])) for i in pk), key=lambda q: -q[1])


def _second(lines: list) -> tuple[float, float]:
    """(level of the second-strongest line relative to the strongest, dB; its distance in cents)."""
    if len(lines) < 2:
        return -99.0, 0.0
    return lines[1][1] - lines[0][1], 1200 * np.log2(lines[1][0] / lines[0][0])


def find_cuts(t: PanTake) -> tuple[tuple, dict]:
    """The cuts of one take: every component near the note that is not the strongest and stands less than
    KEEP_DB under it (as measure_f0's window, 30-600 ms, sees it) gets a cut that lowers it to KEEP_DB under
    it. A cut's frequency comes from the whole take (finer than 600 ms can resolve); its depth is raised until
    the window shows the component low enough (the cut needs 0.1-0.2 s to act, the window starts at 30 ms)."""
    f0 = midi_to_hz(t.pad)
    raw = pan_processed(t.path, t.pad)
    before = _second(_lines(raw, f0))
    fine = _lines(raw, f0, t1=None)
    cuts: dict[float, list] = {}
    for _ in range(4):
        cur = tuple((hz, round(d, 1), round(w, 2)) for hz, (d, w) in sorted(cuts.items()))
        lines = _lines(pan_processed(t.path, t.pad, 0, cur), f0)
        own_hz, own_db = lines[0]
        todo = [(hz, db - own_db) for hz, db in lines[1:] if db - own_db > -KEEP_DB + 0.5 and abs(hz - own_hz) >= MIN_SEP_HZ]
        if not todo:
            break
        for hz, rel in todo:
            near = [k for k in cuts if abs(k - hz) <= 2.0]
            if near:                                  # already cut: deeper
                cuts[near[0]][0] = min(MAX_CUT_DB, cuts[near[0]][0] + rel + KEEP_DB + 1.0)
            else:
                better = [f for f, _ in fine if abs(f - hz) <= 2.5]
                fc = min(better, key=lambda f: abs(f - hz)) if better else hz
                cuts[round(fc, 2)] = [min(MAX_CUT_DB, rel + KEEP_DB + 2.0), float(np.clip(0.4 * abs(fc - own_hz), 1.3, 3.0))]
    cur = tuple((hz, round(d, 1), round(w, 2)) for hz, (d, w) in sorted(cuts.items()))
    return cur, {"second_before": before}


def measure_pan_take(t: PanTake) -> dict:
    cuts, info = find_cuts(t)
    x = pan_processed(t.path, t.pad, 0, cuts)
    f0 = midi_to_hz(t.pad)
    t1 = min(0.6, len(x) / SR)
    m = measure_f0(x, f0, t0=0.03, t1=t1, search_cents=150)
    root = t.pad + m["cents"] / 100.0
    played = m["cents"]
    for _ in range(3):      # the pitch the contract's measure hears when the take is played at its pad's note
        y = resample(x, 2.0 ** ((t.pad - root) / 12.0))
        played = measure_f0(y, f0, t0=0.03, t1=min(0.6, len(y) / SR))["cents"]
        if abs(played) <= 0.5:
            break
        root += played / 100.0
    second_db, second_cents = _second(_lines(x, f0 * 2 ** (m["cents"] / 1200.0)))
    e = envelope_db(x.mean(axis=1))
    ip = int(np.argmax(e))
    t20 = next(((k - ip) * 0.01 for k in range(ip, len(e)) if e[k] < e[ip] - 20), None)
    early = measure_f0(x, f0, t0=0.005, t1=0.06, search_cents=150)["cents"]
    out = {"pad": t.pad, "layer": t.layer, "take": t.take, "cents": round(m["cents"], 2), "root": round(root, 4),
           "played_cents": round(played, 2), "first_60ms_cents": round(early, 1),
           "second_peak_db": round(second_db, 1), "second_peak_cents": round(second_cents, 1),
           "second_peak_before": [round(info["second_before"][0], 1), round(info["second_before"][1], 1)],
           "lufs_mmax": round(lufs_momentary_max(x), 2), "peak_db": round(peak_db(x), 2),
           "centroid_hz": round(spectral_centroid(x[: int(0.25 * SR)]), 1), "seconds": round(len(x) / SR, 2),
           "t20_s": None if t20 is None else round(t20, 2)}
    if cuts:
        out["cuts"] = [list(c) for c in cuts]
    return out


def _own_phase(y: np.ndarray, f0: float) -> float:
    """Phase of the component at f0 between 30 and 330 ms (Hann-weighted)."""
    i0 = int(0.03 * SR)
    seg = np.asarray(y, dtype=np.float64).mean(axis=1)[i0:int(0.33 * SR)]
    tt = (np.arange(len(seg)) + i0) / SR
    return float(np.angle(np.sum(seg * np.hanning(len(seg)) * np.exp(-2j * np.pi * f0 * tt))))


def measure_pan() -> dict:
    """Per take: its cuts, tuning, loudness, peak, brightness, decay; the rule-based exclusions; per pad: the
    shift that puts the note of every TUNED take in phase with the pad's reference take (the first take of
    layer 3; delays only, at most one period), and the correlation of every pair of takes in neighbouring
    layers, tuned and shifted as the instrument plays them, which the velocity crossfade needs to keep its
    power constant. (The takes of one pad are up to 20 cents apart before tuning: aligned and correlated at
    their recorded pitch they drift 0.8 of a cycle apart within 0.4 s, and a crossfade of two takes could
    cancel the note and leave what rings beside it: iteration 11 in the README.)"""
    takes = pan_takes()
    meas = {t.key: measure_pan_take(t) for t in takes}
    zones: dict = {}
    for t in takes:
        zones.setdefault((t.pad, t.layer), []).append(t)
    for ts in zones.values():
        bad = [t for t in ts if meas[t.key]["second_peak_db"] > -AMBIG_DB and abs(meas[t.key]["second_peak_cents"]) > AMBIG_CENTS]
        bad += [t for t in ts if abs(meas[t.key]["played_cents"]) > 2.0 and t not in bad]
        bad.sort(key=lambda t: -meas[t.key]["second_peak_db"])
        for t in bad[: max(0, len(ts) - 2)]:
            m = meas[t.key]
            m["excluded"] = (f"two pitches: a second peak {m['second_peak_db']:+.1f} dB at {m['second_peak_cents']:+.0f} cents"
                             if abs(m["played_cents"]) <= 2.0 else f"tuning does not settle ({m['played_cents']:+.1f} cents)")
    used = [t for t in takes if "excluded" not in meas[t.key]]
    pairs = {}
    n = int(0.4 * SR)
    for pad in sorted({t.pad for t in used}):
        ts = [t for t in used if t.pad == pad]
        f0 = midi_to_hz(pad)
        tuned = {t.key: resample(pan_processed(t.path, pad, 0, tuple(tuple(c) for c in meas[t.key].get("cuts", ()))),
                                 2.0 ** ((pad - meas[t.key]["root"]) / 12.0)) for t in ts}
        ref = next(t for t in ts if t.layer == "3")
        ph0 = _own_phase(tuned[ref.key], f0)
        lag = {t.key: int(round(np.angle(np.exp(1j * (_own_phase(tuned[t.key], f0) - ph0))) / (2 * np.pi * f0) * SR)) for t in ts}
        first = min(lag.values())
        mono = {}
        for t in ts:
            meas[t.key]["shift"] = lag[t.key] - first          # > 0 delays: no take loses the start of its attack
            y = np.concatenate([np.zeros(meas[t.key]["shift"]), tuned[t.key].mean(axis=1).astype(np.float64)])[:n]
            mono[t.key] = np.concatenate([y, np.zeros(n - len(y))])
        lays = [ly for ly in LAYERS if any(t.layer == ly for t in ts)]
        for la, lb in zip(lays[:-1], lays[1:]):
            for a in (t for t in ts if t.layer == la):
                xa = mono[a.key]
                for b in (t for t in ts if t.layer == lb):
                    xb = mono[b.key]
                    pairs[f"{a.key}|{b.key}"] = round(float(np.dot(xa, xb) / np.sqrt(np.dot(xa, xa) * np.dot(xb, xb) + 1e-30)), 3)
    return {"takes": meas, "pairs": pairs, "version": PAN_VERSION}


# ------------------------------------------------------------------------------------------ the instrument
class SteelPan(MalletInstrument):
    id = "steel_pan"
    name = "Steel pan, tenor (jSteelDrum v2: 5 layers, 3-4 takes per note)"
    family = "mallets"
    INST = "steel_pan"
    MALLETS = ("default",)
    DEFAULT_MALLET = "default"
    ranges = {"hit": (PAD_LO, PAD_HI), "roll": (PAD_LO, PAD_HI)}     # C4..B5: the 24 recorded pads
    max_polyphony = 2             # two mallets
    tail = 2.5
    END_FADE = 0.6
    S_LO = 30.0                   # dB per unit d below velocity 96 (the files are normalised: the law is ours)
    S_HI = 8.0                    # dB per unit d above it
    PEAK_REF = -6.0               # dBFS: the highest peak a hard take may have at velocity 96 (crest above 14 dB
    #                               is played that much softer), so a single note at velocity 127 stays under -3
    ROLL_CONTACT = 0.7            # rubber-tipped sticks: a short contact
    ROLL_RATE = ((PAD_LO, 13.0), (PAD_HI, 16.0))
    LIMITER_RELEASE = 0.06
    CACHE_BYTES = 384 << 20

    def __init__(self, trims: bool = True, humanize: bool = True, limiter: bool = True, **options):
        Sampler.__init__(self, **options)
        cal = load_calibration().get(SECTION, {})
        tk = cal.get("takes", {})
        self._pairs = cal.get("pairs", {})
        self._trims = {self.DEFAULT_MALLET: cal.get("trims", {})} if trims else {}
        self.humanize, self.limiter = humanize, limiter
        self._shift: dict[str, int] = {}
        self._cuts: dict[str, tuple] = {}
        self._pad_of: dict[str, int] = {}
        self._stem: dict[str, str] = {}
        by_pad: dict = {}
        for t in pan_takes():
            c = tk.get(t.key, {})
            if c.get("excluded"):
                continue
            gain = -20.0 - float(c.get("lufs_mmax", -20.0))
            if t.pos >= 0.6:      # the layers a loud note uses: keep their peaks under PEAK_REF at velocity 96
                gain = min(gain, self.PEAK_REF - float(c.get("peak_db", -20.0)))
            z = Zone(path=t.path, root=float(c.get("root", t.pad)), layer=t.pos, gain_db=gain, rr=t.take)
            self._shift[t.path], self._pad_of[t.path], self._stem[t.path] = int(c.get("shift", 0)), t.pad, t.key
            self._cuts[t.path] = tuple(tuple(q) for q in c.get("cuts", ()))
            by_pad.setdefault(t.pad, {}).setdefault(t.layer, []).append(z)
        self._pads: dict[int, list] = {}
        for pad, lays in by_pad.items():
            if "3a" not in lays and "3" in lays:      # high octave: layer 3 holds until the top layer fades in
                lays["3a"] = lays["3"]
            self._pads[pad] = sorted(((LAYER_POS[ly], zs) for ly, zs in lays.items()), key=lambda q: q[0])
        spec = ArtSpec(zones=[z for lays in by_pad.values() for zs in lays.values() for z in zs], attack=0.0, one_shot=True)
        self.specs = {self.DEFAULT_MALLET: spec}
        self.arts = {a: spec for a in self.ranges}
        self.s_lo = {self.DEFAULT_MALLET: self.S_LO}
        self.mallet_trim = {self.DEFAULT_MALLET: 0.0}
        self._cache: OrderedDict = OrderedDict()
        self._cache_bytes = 0
        self._one_hand: dict = {}
        self.last_gr_db = 0.0

    def dyn_db(self, d: float, mallet: str) -> float:
        """The folder's law, but open a little above d = 1: a fff stroke that its stroke-to-stroke variation
        carries over the top is that much louder (with the clamp at 1, velocities 124 and 127 could come out
        equal)."""
        d = float(np.clip(d, 0.0, 1.06))
        return self.s_lo.get(mallet, 30.0) * (d - D_REF) if d < D_REF else self.S_HI * (d - D_REF)

    # ---------------------------------------------------------------------------------------- strokes
    def pad_for(self, pitch: float) -> int:
        return int(np.clip(round(float(pitch)), PAD_LO, PAD_HI))

    def play(self, z: Zone, pitch: float, n_out: int) -> np.ndarray:
        key = (z.path, round(pitch, 4))
        full = self._cache.get(key)
        if full is not None:
            self._cache.move_to_end(key)
        else:
            x = pan_processed(str(z.path), self._pad_of[str(z.path)], self._shift.get(str(z.path), 0), self._cuts.get(str(z.path), ()))
            step = 2.0 ** ((pitch - z.root) / 12.0)
            full = resample(x, step, out_len=int((len(x) - 1) / step), start=0.0)
            self._cache[key] = full
            self._cache_bytes += full.nbytes
            while self._cache_bytes > self.CACHE_BYTES and len(self._cache) > 1:
                self._cache_bytes -= self._cache.popitem(last=False)[1].nbytes
        return full[:n_out]

    def takes_for(self, pitch: float, d: float, rank: int) -> list[tuple[Zone, float]]:
        """The one or two takes of a stroke and their weights: the layers around d, the take chosen by rank."""
        lays = self._pads[self.pad_for(pitch)]
        pos = np.array([p for p, _ in lays])
        dc = float(np.clip(d, pos[0], pos[-1]))
        j = int(np.clip(np.searchsorted(pos, dc, side="right") - 1, 0, len(pos) - 2))
        frac = (dc - pos[j]) / (pos[j + 1] - pos[j])
        za = lays[j][1][rank % len(lays[j][1])]
        zb = lays[j + 1][1][rank % len(lays[j + 1][1])]
        if za.path == zb.path or frac < 1e-3:
            return [(za, 1.0)]
        if frac > 1.0 - 1e-3:
            return [(zb, 1.0)]
        wa, wb = 1.0 - frac, frac
        rho = float(self._pairs.get(f"{self._stem[str(za.path)]}|{self._stem[str(zb.path)]}", 0.0))
        norm = 1.0 / np.sqrt(max(wa * wa + wb * wb + 2 * rho * wa * wb, 1e-6))
        return [(za, wa * norm), (zb, wb * norm)]

    def strike(self, mallet: str, pitch: float, d: float, rank: int, n_out: int) -> tuple[np.ndarray, int]:
        parts = [(self.play(z, pitch, n_out), w * 10 ** (z.gain_db / 20.0)) for z, w in self.takes_for(pitch, d, rank)]
        y = np.zeros((max(len(p) for p, _ in parts), 2))
        for p, g in parts:
            y[:len(p)] += p * g
        return y, 0

    # ---------------------------------------------------------------------------------------- rolls
    def _roll(self, e, mallet: str, n_fit: int, rng, rr: dict) -> np.ndarray:
        pair = self._one_hand.get(id(e))
        if pair is None:                 # both mallets on this note: the folder's roll
            return super()._roll(e, mallet, n_fit, rng, rr)
        # a double-stop roll: this note has ONE mallet. Both notes follow one clock (strokes at t0 + k dt, the
        # even ones for the lower note's hand, the odd ones for the other), so the hands alternate for as long as
        # the roll lasts; each note also sounds at its own start
        hand, rate, t0 = pair
        dt = 1.0 / rate
        times = [0.0]
        k = int(np.ceil((e.start - t0) / dt + 0.5))
        k += (k - hand) % 2
        while t0 + k * dt - e.start <= e.duration - 0.5 * dt:
            times.append(t0 + k * dt - e.start + (float(rng.uniform(-0.06, 0.06)) * dt if self.humanize else 0.0))
            k += 2
        buf = np.zeros((n_fit, 2))
        nr0 = int(max(0.02, 0.8 * dt) * SR)
        ramp = 1.0 - (1.0 - self.ROLL_CONTACT) * (0.5 - 0.5 * np.cos(np.pi * (np.arange(nr0) + 0.5) / nr0))
        trim = self.trim_db("roll", mallet, e.pitch)
        for i, tk in enumerate(times):
            d = (e.velocity / 127.0) * self._expr_at(e, tk) * (0.975 if hand else 1.0)
            jit = -0.4 * hand
            if self.humanize:
                d *= float(np.exp(rng.normal(0.0, self.JITTER_D)))
                jit += float(rng.normal(0.0, self.JITTER_DB))
            s = int(round(tk * SR))
            if s >= n_fit:
                break
            y, _ = self.strike(mallet, float(e.pitch), d, self._next_rank(rr, e), n_fit - s)
            if i:
                nr = min(len(ramp), n_fit - s)
                buf[s:s + nr] *= ramp[:nr, None]
                buf[s + nr:] *= self.ROLL_CONTACT
            mix_into(buf, y * 10 ** ((self.dyn_db(d, mallet) + trim + jit) / 20.0), s)
        return buf * end_fit(n_fit, n_fit, self.END_FADE)[:, None]

    def render_notes(self, notes, n, rng):
        rolls = [e for e in notes if e.articulation == "roll"]
        self._one_hand = {}
        for e in rolls:
            for o in rolls:
                if o is not e and min(e.end, o.end) - max(e.start, o.start) >= 0.5 * min(e.duration, o.duration):
                    low = e if (e.pitch, e.start) < (o.pitch, o.start) else o
                    rate = float(low.params.get("rate", 0.5 * (self.roll_rate(e.pitch) + self.roll_rate(o.pitch))))
                    self._one_hand[id(e)] = (0 if low is e else 1, rate, min(e.start, o.start))
        return super().render_notes(notes, n, rng)


# ------------------------------------------------------------------------------------------ calibration
def calibrate(save) -> dict:
    """Measure the takes, then the residual level trims on the rendered instrument (hits: every pitch, the mean
    of 12 round-robin positions; rolls: every 2nd pitch, the mean of 4 humanised seeds). `save(section, data)`."""
    from core.events import NoteEvent
    data = measure_pan()
    data["trims"] = {}
    save(SECTION, data)
    tk = data["takes"]
    ex = {k: v["excluded"] for k, v in tk.items() if "excluded" in v}
    raw = [v["cents"] for v in tk.values()]
    cut = [v for v in tk.values() if "cuts" in v]
    depths = [c[1] for v in cut for c in v["cuts"]]
    amb = lambda q: sum(1 for db, c in q if db > -AMBIG_DB and abs(c) > AMBIG_CENTS)
    print(f"steel_pan: {len(tk)} takes measured, raw tuning {min(raw):+.1f}..{max(raw):+.1f} cents; {len(ex)} excluded; "
          f"{len(data['pairs'])} layer pairs (correlation median {np.median(list(data['pairs'].values())):.2f})")
    print(f"   second component within {AMBIG_DB:.0f} dB and more than {AMBIG_CENTS:.0f} cents away: "
          f"{amb([v['second_peak_before'] for v in tk.values()])} takes before the cuts, "
          f"{amb([(v['second_peak_db'], v['second_peak_cents']) for v in tk.values()])} after; {len(cut)} takes cut "
          f"({len(depths)} cuts, depth median {np.median(depths):.1f} dB, max {max(depths):.1f} dB)")
    for k, why in sorted(ex.items()):
        print(f"   excluded {k}: {why}")
    inst = SteelPan(trims=False, humanize=False, limiter=False)
    insth = SteelPan(trims=False, humanize=True, limiter=False)
    lo, hi = (int(v) for v in inst.ranges["hit"])
    hit, roll, spread = {}, {}, []
    for p in range(lo, hi + 1):
        ls = [lufs_momentary_max(inst.render([NoteEvent(p, 0.0, 2.0, 96, "hit", params={"rank": r})], seed=0)) for r in range(12)]
        hit[str(p)] = round(-20.0 - float(np.mean(ls)), 2)
        spread.append(max(ls) - min(ls))
    for p in list(range(lo, hi + 1, 2)):
        ls = [lufs_momentary_max(insth.render([NoteEvent(p, 0.0, 2.0, 96, "roll")], seed=s)) for s in range(4)]
        roll[str(p)] = round(-20.0 - float(np.mean(ls)), 2)
    data["trims"] = {"hit": {"0": hit}, "roll": roll}
    save(SECTION, data)
    print(f"steel_pan trims: hit {min(hit.values()):+.2f}..{max(hit.values()):+.2f} dB (takes of one pitch differ by up to "
          f"{max(spread):.2f} dB, median {np.median(spread):.2f}), roll {min(roll.values()):+.2f}..{max(roll.values()):+.2f} dB")
    return data

