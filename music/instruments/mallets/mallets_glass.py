"""Wine glasses (a glass harp, rubbed with a wet finger): the VCSL recordings, their analysis and the instrument.

Source (see README): VCSL "Idiophones/Friction Idiophones/Wine Glasses" (CC0), 16 files (24-bit, 44.1 kHz, stereo):
four glasses, each rubbed once with a fast and once with a slow finger (Sustains/Fast, Sustains/Slow: 12-25 s of
steady tone) and the ring after the finger has left (Releases/Fast, Releases/Slow: 1-3 s).

What the files are (measured, mallets_calibrate.py wine_glasses prints it again):
  * every glass sounds ONE OCTAVE ABOVE ITS NAME and none is in tune: D#5 +36, F#5 -6, A#5 +50, D6 +4 cents;
  * the tone is almost a sine (second partial -24..-42 dB) over a soft hiss of the finger (-33..-47 dB);
  * it does not hold still: the fundamental is several lines a few Hz apart that beat against each other, 15-33 dB
    peak to peak at one microphone, at 4-5 Hz under the fast finger and 0.5-3 Hz under the slow one (the pattern
    of the glass's vibration turns with the finger past the microphone);
  * the sustains have no beginning (they are cut out of a longer rub) and nobody struck a glass: there is no
    attack to play and no "ping";
  * the two microphones are 35-180 degrees apart in phase at the fundamental: their mono sum loses up to 7 dB.

So the tone is rebuilt around what the recordings give (glass_parts):
  * the fundamental is a sine at the exact pitch, the same in both channels (mono loses nothing), whose LEVEL
    follows the recorded fundamental's own envelope in each channel, with its depth scaled down: the wavering has
    the recorded rate and shape, and the depth is params.waver (1 = about as deep as recorded);
  * everything else (overtones, the finger's hiss) is the recording itself with the fundamental taken out,
    shifted with the pitch, at its recorded level against the tone;
  * the beginning is ours: the tone grows in over 0.2-0.5 s (a rubbed glass has to start to sing), the hiss is
    there a little earlier; a long note runs round the recording with a crossfade;
  * when the finger leaves, the glass rings on with the decay measured on the release files (T60 4.7 s for the
    lowest glass, 1.7 s for the highest) and the hiss stops.
Soft notes (below velocity 58) take the slow-finger recording, louder ones the fast-finger one (params.finger
overrides): a louder glass is a faster finger, and its wavering is faster.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from scipy import signal

from core import SR
from core.dsp import mix_into
from core.paths import library
from core.resample import resample
from core.sampler import Sampler
from core.samples import load_sample
from core.theory import midi_to_hz, name_to_midi

from mallets_common import LN1000, interp_table, load_calibration, safety_limiter

SECTION = "wine_glasses"         # this instrument's part of calibration.json
GLASS_VERSION = "glass1"         # bump when glass_parts() or the measurement changes
OCTAVE = 12                      # sounding = file name + 12 (measured on every file)
HP_RATIO = 0.6
BAND_HZ = 40.0                   # the fundamental = everything within this of its strongest line
DEC = 50                         # the envelope is kept at SR / DEC = 960 Hz
FS = SR / DEC
CTRL = 64                        # samples per control point of a note's gains
EDGE = 1.0                       # s of each file's ends that are not played (filter edges, the hand arriving)
PP_REF = 24.0                    # dB: every take's wavering is scaled to this peak-to-peak depth (2nd..98th
#                                  percentile) at waver = 1; the recorded depths are 15-33 dB
D_REF = 96.0 / 127.0
SHIFT_MAX = 5.5                  # semitones a glass may be moved from its recorded pitch (the folder's limit
#                                  for a shifted bar): this sets the range


@dataclass(frozen=True)
class GlassTake:
    key: str          # file stem
    path: str
    glass: int        # 1..4
    finger: str       # fast | slow
    kind: str         # sustain | release
    named: int        # MIDI note of the file name + 12


@lru_cache(maxsize=1)
def glass_takes() -> tuple[GlassTake, ...]:
    root = library("vcsl").joinpath("Idiophones", "Friction Idiophones", "Wine Glasses")
    out = []
    for p in root.rglob("*.wav"):
        m = re.match(r"glass(\d)_([A-G]#?\d)_(Fast|Slow)_\d_(main|Main|Decay)\.wav$", p.name)
        if m:
            out.append(GlassTake(p.stem, str(p), int(m.group(1)), m.group(3).lower(),
                                 "release" if m.group(4) == "Decay" else "sustain", name_to_midi(m.group(2)) + OCTAVE))
    return tuple(sorted(out, key=lambda t: (t.kind, t.finger, t.glass)))


def _demod(x: np.ndarray, f: float, bw: float) -> np.ndarray:
    """Complex envelope of x (n, 2) around f Hz, zero-phase low-passed at bw Hz."""
    w = np.exp(-2j * np.pi * f * np.arange(len(x)) / SR)[:, None]
    z = x * w
    sos = signal.butter(4, bw, fs=SR, output="sos")
    return 2.0 * (signal.sosfiltfilt(sos, z.real, axis=0) + 1j * signal.sosfiltfilt(sos, z.imag, axis=0))


def strongest_line(x: np.ndarray, f_near: float) -> float:
    """Frequency of the strongest line of the fundamental (both channels' power, smoothed over 0.3 Hz)."""
    n = len(x)
    nfft = 1 << int(np.ceil(np.log2(n * 4)))
    win = np.hanning(n)
    S = sum(np.abs(np.fft.rfft(x[:, c] * win, nfft)) ** 2 for c in (0, 1))
    fr = np.fft.rfftfreq(nfft, 1 / SR)
    sel = (fr > f_near * 0.97) & (fr < f_near * 1.03)
    k = max(1, int(0.3 / (fr[1] - fr[0])))
    return float(fr[sel][int(np.argmax(np.convolve(S[sel], np.ones(k) / k, mode="same")))])


@lru_cache(maxsize=8)
def glass_parts(path: str, named: int) -> dict:
    """One sustain take, taken apart:
      fc, root   its strongest line (Hz) and that as a MIDI pitch (the take's own pitch)
      env        (m, 2) the wavering of the fundamental in dB around 0, per channel, at FS: the recorded envelope
                 (smoothed to 10 Hz), scaled so its 2nd..98th percentile spans PP_REF dB
      res        (n, 2) float32: the recording without its fundamental (overtones, hiss), scaled so that a
                 fundamental of amplitude 1 has the level the recording's fundamental had (RMS, each channel)
      lo, hi     the part that is played, in samples of res
      plus what was measured on the way (levels, depths, channel phase)."""
    x = np.asarray(load_sample(path), dtype=np.float64)
    f_name = midi_to_hz(named)
    x = signal.sosfiltfilt(signal.butter(4, HP_RATIO * f_name, "high", fs=SR, output="sos"), x, axis=0)
    fc = strongest_line(x, f_name * 2 ** (measure_rough(x, f_name) / 1200.0))
    z = _demod(x, fc, BAND_HZ)
    t = np.arange(len(x)) / SR
    res = x - (z * np.exp(2j * np.pi * fc * t)[:, None]).real
    lo, hi = int(EDGE * SR), len(x) - int(EDGE * SR)
    a = np.abs(z)
    rms = np.sqrt(np.mean(a[lo:hi] ** 2, axis=0))
    k = slice(lo, hi)
    cross = np.sum(z[k, 0] * np.conj(z[k, 1]))
    info = {"fc": fc, "fund_dbfs": [round(float(20 * np.log10(r)), 1) for r in rms],
            "channel_phase_deg": round(float(np.degrees(np.angle(cross))), 0),
            "channel_coherence": round(float(np.abs(cross) / np.sqrt(np.sum(a[k, 0] ** 2) * np.sum(a[k, 1] ** 2))), 2),
            "mono_loss_db": round(float(10 * np.log10(np.mean(np.abs(z[k, 0] + z[k, 1]) ** 2) / np.mean((a[k, 0] + a[k, 1]) ** 2))), 1)}
    ad = a[::DEC]
    L = 20 * np.log10(np.maximum(ad, 1e-9))
    L = signal.sosfiltfilt(signal.butter(2, 10.0, fs=FS, output="sos"), L, axis=0)
    kl, kh = lo // DEC, hi // DEC
    med = np.median(L[kl:kh], axis=0)
    pp = np.percentile(L[kl:kh], 98, axis=0) - np.percentile(L[kl:kh], 2, axis=0)
    env = np.clip(L - med, -36.0, 12.0) * (PP_REF / pp)
    # wavering rate: the strongest modulation frequency of the envelope between 0.3 and 12 Hz
    le = L[kl:kh, 0] - np.polyval(np.polyfit(np.arange(kh - kl), L[kl:kh, 0], 2), np.arange(kh - kl))
    fr, P = signal.welch(le, FS, nperseg=min(len(le), 8192))
    sel = (fr >= 0.3) & (fr <= 12.0)
    info.update({"waver_pp_db": [round(float(v), 1) for v in pp], "waver_rate_hz": round(float(fr[sel][int(np.argmax(P[sel]))]), 2),
                 "waver_centroid_hz": round(float((fr[sel] * P[sel]).sum() / P[sel].sum()), 2)})
    return {"fc": fc, "root": 69.0 + 12.0 * np.log2(fc / 440.0), "env": env, "res": np.ascontiguousarray(res / rms[None, :], dtype=np.float32),
            "lo": lo, "hi": hi, "info": info}


def measure_rough(x: np.ndarray, f_name: float) -> float:
    """Cents of the strongest spectral peak within +-150 cents of the named pitch (the glasses are 4-50 cents off)."""
    m = x.mean(axis=1) if x.ndim == 2 else x
    m = m[: min(len(m), 8 * SR)]
    nfft = 1 << int(np.ceil(np.log2(len(m) * 2)))
    S = np.abs(np.fft.rfft(m * np.hanning(len(m)), nfft))
    fr = np.fft.rfftfreq(nfft, 1 / SR)
    sel = (fr > f_name * 2 ** (-150 / 1200)) & (fr < f_name * 2 ** (150 / 1200))
    return float(1200 * np.log2(fr[sel][int(np.argmax(S[sel]))] / f_name))


def _ring(after: np.ndarray, t60: float, onset: float) -> np.ndarray:
    """Gain of a free decay that begins at after = 0 (seconds after the finger left, 0 before): T60 as given, the
    decay rate fading in over `onset` seconds so the slope has no corner (as mallets_common.damper_gain)."""
    u = np.clip(after / onset, 0.0, 1.0)
    return np.exp(-(LN1000 / t60) * np.where(after < onset, onset * (u ** 3 - 0.5 * u ** 4), 0.5 * onset + (after - onset)))


def loop_from(x: np.ndarray, a0: int, need: int, lo: int, hi: int, xf: int, power: bool) -> np.ndarray:
    """`need` samples of x starting at a0 (lo <= a0 < hi), running round [lo, hi) for as long as needed; each
    wrap crossfades the last xf samples before hi into the first xf after lo (equal power for noise, linear for
    smooth curves)."""
    out = x[a0:hi].astype(np.float64)
    if len(out) >= need:
        return out[:need]
    seg = x[lo:hi].astype(np.float64)
    u = (np.arange(xf) + 0.5) / xf
    fin, fout = (np.sqrt(u), np.sqrt(1.0 - u)) if power else (u, 1.0 - u)
    if seg.ndim == 2:
        fin, fout = fin[:, None], fout[:, None]
    if len(out) < xf:                      # started inside the last xf samples: begin at the loop start instead
        out = seg.copy()
    while len(out) < need:
        out = np.concatenate([out[:-xf], out[-xf:] * fout + seg[:xf] * fin, seg[xf:]])
    return out[:need]


# ------------------------------------------------------------------------------------------ measurement
def measure_release(t: GlassTake, fc: float) -> dict:
    """The ring after the finger has left: decay rate of the fundamental (dB/s, both channels' power)."""
    x = np.asarray(load_sample(t.path), dtype=np.float64)
    z = _demod(x, fc, 15.0)
    p = (np.abs(z) ** 2).sum(axis=1)[::DEC]
    L = 10 * np.log10(np.maximum(p, 1e-20))
    tt = np.arange(len(L)) / FS
    i0 = int(0.15 * FS)
    below = np.nonzero(L[i0:] < L[i0] - 30.0)[0]
    i1 = i0 + (int(below[0]) if len(below) else len(L) - i0 - int(0.15 * FS))
    slope = float(np.polyfit(tt[i0:i1], L[i0:i1], 1)[0]) if i1 - i0 > 20 else float("nan")
    return {"glass": t.glass, "finger": t.finger, "seconds": round(len(x) / SR, 2), "decay_db_per_s": round(slope, 1),
            "t60_s": round(-60.0 / slope, 2) if slope < 0 else None, "fit_seconds": round((i1 - i0) / FS, 2),
            "start_dbfs": round(float(L[i0]) - 3.0, 1)}


def measure_glasses() -> dict:
    takes = {}
    fcs = {}
    for t in glass_takes():
        if t.kind != "sustain":
            continue
        g = glass_parts(t.path, t.named)
        i = dict(g["info"])
        x = np.asarray(load_sample(t.path), dtype=np.float64)
        res = g["res"].astype(np.float64)
        fr, P = signal.welch(res[g["lo"]:g["hi"]].mean(axis=1), SR, nperseg=1 << 15)
        band = lambda a, b: float(10 * np.log10(P[(fr >= a) & (fr < b)].sum() * (fr[1] - fr[0]) + 1e-30))
        fc = g["fc"]
        h = lambda k: band(k * fc * 0.97, k * fc * 1.03)
        between = ((fc * 1.1, fc * 1.9), (fc * 2.1, fc * 2.9), (fc * 3.1, 12000.0))        # away from the partials
        hiss = float(10 * np.log10(sum(P[(fr >= a) & (fr < b)].sum() for a, b in between) * (fr[1] - fr[0]) + 1e-30))
        takes[t.key] = {"glass": t.glass, "finger": t.finger, "named": t.named, "fc_hz": round(fc, 2), "root": round(float(g["root"]), 4),
                        "cents": round(float(100 * (g["root"] - t.named)), 1), "seconds": round(len(x) / SR, 2),
                        # the residual is scaled to a fundamental of amplitude 1 per channel = -3 dB RMS as a mono mean
                        "h2_db": round(h(2) + 3.0, 1), "h3_db": round(h(3) + 3.0, 1), "hiss_db": round(hiss + 3.0, 1), **i}
        fcs[(t.glass, t.finger)] = fc
    releases = {t.key: measure_release(t, fcs[(t.glass, t.finger)]) for t in glass_takes() if t.kind == "release"}
    # the ring of each glass: its fast-finger release (the slow ones are shorter and two of them are damped early)
    ring = {}
    for t in glass_takes():
        if t.kind == "release" and t.finger == "fast" and releases[t.key]["t60_s"]:
            root = takes[next(k for k, v in takes.items() if v["glass"] == t.glass and v["finger"] == "fast")]["root"]
            ring[str(round(root, 2))] = releases[t.key]["t60_s"]
    return {"takes": takes, "releases": releases, "ring_t60": ring, "version": GLASS_VERSION}


# ------------------------------------------------------------------------------------------ the instrument
class WineGlasses(Sampler):
    id = "wine_glasses"
    name = "Wine glasses, rubbed (VCSL: 4 glasses, slow and fast finger)"
    family = "mallets"
    ranges = {"sustain": (70, 91)}      # A#4..G6: at most SHIFT_MAX semitones from a recorded glass (set in __init__)
    max_polyphony = 4             # two hands, two fingers each
    tail = 6.0
    END_FADE = 2.0
    S_LO = 24.0                   # dB per unit d below velocity 96 (finger pressure and speed: continuous, with expr)
    S_HI = 6.0
    BRIGHT_DB = 10.0              # overtones and hiss against the fundamental, dB per unit d (0 at velocity 96)
    D_SPLIT = 0.45                # below: the slow-finger recording, from here on: the fast-finger one
    WAVER = 0.2                   # default depth of the wavering: 0.2 x PP_REF = 4.8 dB peak to peak per channel
    RING_T60 = (1.0, 6.0)         # clamp of the ring after the finger leaves
    HISS_T60 = 0.25               # the hiss and the overtones stop with the finger
    WAVER_FADE = 0.4              # s: the wavering dies away after the finger has left
    XFADE = 0.5                   # s: crossfade when a long note runs round the recording

    def __init__(self, trims: bool = True, humanize: bool = True, limiter: bool = True, **options):
        super().__init__(**options)
        cal = load_calibration().get(SECTION, {})
        self._cal = cal.get("takes", {})
        self._trims = cal.get("trims", {}) if trims else {}
        self._ring = cal.get("ring_t60", {})
        self.humanize, self.limiter = humanize, limiter
        self._takes: dict[str, list] = {"fast": [], "slow": []}
        for t in glass_takes():
            if t.kind == "sustain":
                root = float(self._cal.get(t.key, {}).get("root", t.named))
                self._takes[t.finger].append((root, t))
        roots = [r for r, _ in self._takes["fast"]]
        self.ranges = {"sustain": (int(np.ceil(min(roots) - SHIFT_MAX)), int(np.floor(max(roots) + SHIFT_MAX)))}
        self.last_gr_db = 0.0

    # ---------------------------------------------------------------------------------------- validation
    def problems(self, notes):
        out = super().problems(notes)
        for e in notes:
            w = e.params.get("waver")
            if w is not None and not (0.0 <= float(w) <= 1.0):
                out.append(f"{self.id}: params.waver {w} outside 0..1 at t={e.start:.2f}")
            f = e.params.get("finger")
            if f is not None and f not in ("slow", "fast"):
                out.append(f"{self.id}: params.finger '{f}' is not 'slow' or 'fast' at t={e.start:.2f}")
            a = e.params.get("attack")
            if a is not None and not (0.03 <= float(a) <= 3.0):
                out.append(f"{self.id}: params.attack {a} outside 0.03..3 s at t={e.start:.2f}")
        return out

    # ---------------------------------------------------------------------------------------- helpers
    def take_for(self, pitch: float, finger: str) -> tuple[float, GlassTake]:
        """The recorded glass nearest in pitch (the lower one when two are equally near)."""
        return min(self._takes[finger], key=lambda q: (abs(q[0] - pitch), q[0]))

    def finger_for(self, e) -> str:
        return e.params.get("finger") or ("slow" if e.velocity / 127.0 < self.D_SPLIT else "fast")

    def ring_t60(self, pitch: float) -> float:
        t = interp_table(self._ring, pitch) if self._ring else 3.0
        return float(np.clip(t, *self.RING_T60))

    def attack_time(self, e) -> float:
        if "attack" in e.params:
            return float(e.params["attack"])
        d = float(np.clip(e.velocity / 127.0, 0.0, 1.0))
        return float(np.interp(d, [0.2, 0.9], [0.5, 0.22]))

    def level_db(self, d: np.ndarray) -> np.ndarray:
        d = np.clip(d, 0.0, 1.0)
        return np.where(d < D_REF, self.S_LO * (d - D_REF), self.S_HI * (d - D_REF))

    # ---------------------------------------------------------------------------------------- one note
    def _note(self, e, s0: int, n_fit: int, rng) -> np.ndarray:
        finger = self.finger_for(e)
        root, t = self.take_for(float(e.pitch), finger)
        g = glass_parts(t.path, t.named)
        f = midi_to_hz(float(e.pitch))
        step = 2.0 ** ((float(e.pitch) - g["root"]) / 12.0)
        gate = int(round(e.duration * SR))
        t60 = float(e.params.get("damp", self.ring_t60(float(e.pitch))))
        n = min(n_fit, gate + int((1.75 * t60 + 0.05) * SR))
        lo, hi = g["lo"], g["hi"]
        off = e.params.get("offset")
        off = float(rng.uniform(0.0, 0.6)) if off is None else float(off)
        a0 = lo + int(off * (hi - lo - 1))
        xf = int(self.XFADE * SR)
        # every gain is worked out at control rate (CTRL samples) and interpolated: all of them are smooth
        tc = np.arange(0, n + CTRL, CTRL) / SR
        after = np.maximum(tc - e.duration, 0.0)
        # the wavering: the recorded envelope, read at the take's own speed, scaled to the wanted depth; it dies
        # away once the finger has left
        env = loop_from(g["env"], a0 // DEC, int(n * step) // DEC + 8, lo // DEC, hi // DEC, xf // DEC, power=False)
        waver = float(e.params.get("waver", self.WAVER)) * np.exp(-after / self.WAVER_FADE)
        pos = tc * (SR * step / DEC)
        edb = np.stack([np.interp(pos, np.arange(len(env)), env[:, c]) for c in (0, 1)], axis=1) * waver[:, None]
        # dynamics: velocity x expr, continuously
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            ex = np.interp(np.minimum(tc, e.duration), pts[:, 0], pts[:, 1])
        else:
            ex = np.ones(len(tc))
        d = np.clip((e.velocity / 127.0) * ex, 0.0, 1.0)
        dyn = self.level_db(d) + interp_table(self._trims.get(finger, {}), float(e.pitch))
        # the finger: the tone grows in, the hiss is there first; when it leaves, the glass rings and the hiss stops
        ta = self.attack_time(e)
        att = (0.5 - 0.5 * np.cos(np.pi * np.clip(tc / ta, 0.0, 1.0))) ** 1.5
        att_h = 0.5 - 0.5 * np.cos(np.pi * np.clip(tc / (0.4 * ta), 0.0, 1.0))
        u = np.clip((tc - (n_fit / SR - self.END_FADE)) / self.END_FADE, 0.0, 1.0)
        fit = np.where(u < 1.0, 10 ** (-5.0 * u ** 2), 0.0)                      # as mallets_common.end_fit
        g_tone = att * _ring(after, t60, 0.06) * fit * 10 ** (dyn / 20.0)
        g_hiss = att_h * _ring(after, self.HISS_T60, 0.03) * fit * 10 ** ((dyn + self.BRIGHT_DB * (d - D_REF)) / 20.0)
        amp = g_tone[:, None] * 10 ** (edb / 20.0)
        ic = np.arange(n) / CTRL
        ix = np.arange(len(tc))
        # the fundamental: one sine per pitch for the whole piece (a glass rubbed again goes on swinging: the new
        # note joins its own ring instead of cancelling it), the same in both channels
        car = np.cos(2.0 * np.pi * f * ((s0 + np.arange(n)) / SR) + 2.399963 * float(e.pitch))
        out = np.stack([car * np.interp(ic, ix, amp[:, 0]), car * np.interp(ic, ix, amp[:, 1])], axis=1)
        nh = min(n, gate + int(3.0 * self.HISS_T60 * SR))       # the hiss is gone (-180 dB) long before the ring is
        src = loop_from(g["res"], a0, int(nh * step) + 96, lo, hi, xf, power=True)
        out[:nh] += resample(src, step, out_len=nh, start=0.0) * np.interp(ic[:nh], ix, g_hiss)[:, None]
        return out

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        ringing: dict = {}                        # pitch -> (start sample, buffer) of the glass's last note
        for e in notes:
            s0 = int(round(e.start * SR))
            n_fit = max(1, min(n - s0, int(round((e.duration + self.tail) * SR))))
            buf = self._note(e, s0, n_fit, rng)
            k = round(float(e.pitch), 2)
            if k in ringing:                      # the finger comes back to a ringing glass: it takes the ring over
                ps, pb = ringing[k]               # (a rubbed glass is as loud as the finger makes it, not louder)
                a = s0 - ps
                if 0 <= a < len(pb):
                    na = max(1, int(self.attack_time(e) * SR))
                    nf = min(na, len(pb) - a)
                    pb[a:a + nf] *= (0.5 + 0.5 * np.cos(np.pi * (np.arange(nf) + 0.5) / na))[:, None]
                    pb[a + nf:] = 0.0
                mix_into(out, pb, ps)
            ringing[k] = (s0, buf)
        for ps, pb in ringing.values():
            mix_into(out, pb, ps)
        self.last_gr_db = 0.0
        if self.limiter:
            out, self.last_gr_db = safety_limiter(out, threshold_db=-1.5, release=0.25)
        return out


# ------------------------------------------------------------------------------------------ calibration
def calibrate(save) -> dict:
    """Measure the takes and the releases, then the level trim of every pitch for both fingers on the rendered
    instrument (velocity 96, the mean of four places in the recording)."""
    from core.analysis import lufs_momentary_max
    from core.events import NoteEvent
    data = measure_glasses()
    data["trims"] = {}
    save(SECTION, data)
    for k, v in data["takes"].items():
        print(f"   {k:28s} {v['fc_hz']:8.2f} Hz = {v['root']:.2f} ({v['cents']:+.0f} c)  fundamental {v['fund_dbfs']} dBFS  wavering "
              f"{v['waver_pp_db']} dB p-p at {v['waver_rate_hz']} Hz (centroid {v['waver_centroid_hz']})  h2 {v['h2_db']:+.0f} h3 {v['h3_db']:+.0f} "
              f"hiss {v['hiss_db']:+.0f} dB  channels {v['channel_phase_deg']:+.0f} deg, mono sum {v['mono_loss_db']:+.1f} dB")
    for k, v in data["releases"].items():
        print(f"   {k:28s} {v['seconds']:.2f} s  decay {v['decay_db_per_s']} dB/s  T60 {v['t60_s']} s (fit over {v['fit_seconds']} s)")
    inst = WineGlasses(trims=False, humanize=False, limiter=False)
    lo, hi = (int(v) for v in inst.ranges["sustain"])
    trims = {}
    for finger in ("slow", "fast"):
        trims[finger] = {}
        for p in range(lo, hi + 1):
            ls = [lufs_momentary_max(inst.render([NoteEvent(p, 0.0, 2.0, 96, "sustain", params={"finger": finger, "offset": o})], seed=0))
                  for o in (0.05, 0.2, 0.35, 0.5)]
            trims[finger][str(p)] = round(-20.0 - float(np.mean(ls)), 2)
    data["trims"] = trims
    save(SECTION, data)
    span = {f: f"{min(trims[f].values()):+.1f}..{max(trims[f].values()):+.1f} dB" for f in trims}
    print(f"wine_glasses: range {lo}..{hi}; ring T60 {data['ring_t60']}; trims slow {span['slow']}, fast {span['fast']}")
    return data
