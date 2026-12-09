"""guitar_overdrive: the folder's clean electric guitar played through our own amplifier (guitars_amp.py).

The guitar is guitar_electric as it stands (the green Gretsch's pickup signal: strings, frets, strums, let-ring,
alternate takes, the fingering and everything a player cannot do), except that its slurs are made from ordinary
takes (`_hammers`) and its palm mute is pressed harder. What is new:

  * ONE amplifier for everything the guitar plays. All voices are summed first and the sum goes through the
    amplifier, as six strings go through one cable. Two notes together therefore make sum and difference tones
    (a power chord gets its growl, a full chord at high gain its mud), and a note played into a ringing one
    pushes it down. The amplifier is never applied per note.
  * a clean signal in front of the amplifier (`denoise`). The recordings carry the pickup's noise, white, at
    -124 dBFS per Hz (measured between the partials, the same in every take). The lead sound amplifies a quiet
    signal by up to 41 dB: three seconds into a soft note that noise stood 15 dB under the note. Each take is
    split into four bands and a band is turned down as its level comes near its own noise, so what is left as a
    note dies is the string, not the hiss; the 50 Hz hum line is notched out. The amplifier makes the upper
    harmonics again from what is left.
  * velocity is the pick. A harder stroke gives the amplifier more signal (26 dB per unit of velocity/127 below
    velocity 96, 12 above), so it distorts more. How much LOUDER it gets is a law of its own per sound (LAW):
    a little, as with a real amplifier that is already at its limit.
  * every stroke is levelled by measurement, as the clean guitar levels every take. A saturated amplifier puts
    out what it likes: the level depends on the take's spectrum, not on how hard it was played. So for every
    stroke (a note, or the notes struck together) the stroke is played alone through the amplifier as open,
    plucked strings and its loudness is measured (momentary max, the contract's measure); the difference to
    the law is the stroke's gain. A palm mute, a staccato or a hammer-on gets the gain of its open, plucked twin,
    so it keeps the level the amplifier gives it against an open note. The gains become one slow curve after the
    amplifier: at any moment the average of the sounding strokes' gains, weighted by their power at the
    amplifier's input (`_play`). One note at a time gets exactly its own gain; a soft note under a ringing chord
    does not pull the chord down.
  * the amplifier is set by the notes: params.sound ("crunch", "rhythm", "lead"), gain (dB), tone (-1..1), noise
    (0..1) of a stroke hold from that stroke until the next one. A note that does not say uses the instrument's
    default (`sound=` when the instrument is made, else "rhythm"; gain 0, tone 0, noise 0). A change of setting
    is a crossfade of 16 ms just before the stroke, like a channel switch.
  * bends and vibrato (params.bend, params.vibrato): see `_voice`.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import replace

import numpy as np
from scipy import signal
from scipy.ndimage import minimum_filter1d, uniform_filter1d

from core import SR
from core.dsp import mix_into
from core.instrument import PlayabilityError
from core.resample import resample

import guitars_takes as gt
from guitars_amp import DEFAULT_SOUND, GAIN_RANGE, SOUNDS, Amp, Settings
from guitars_common import rise, safety_limiter
from guitars_player import D_REF, REF_LUFS, ElectricGuitar, Voice, mmax_lufs

# ------------------------------------------------------------------------------------------ a clean signal
# Noise of the green guitar's recordings between the partials, dBFS per band, as recorded: the lower quartile of
# the spectrum's bins in each band, 45 to 75 % of the way through the raw file, times the band's width; the median
# of the 430 ordinary takes, 90 % of them within 2 dB. White: -124 dBFS per Hz, the same for p, mf and f.
NOISE_BANDS = ((300.0, -93.5), (1500.0, -89.3), (5000.0, -85.5), (None, -82.0))     # (upper edge Hz, noise dBFS)
NOISE_LO, NOISE_HI = 6.0, 20.0     # dB over its noise: a band is fully down at NOISE_LO, untouched from NOISE_HI
NOISE_CUT = 36.0                   # dB a band is turned down when nothing but noise is left in it
HUM_HZ = 50.0                      # the recordings' mains hum: a line at -93 dBFS

_DN: OrderedDict = OrderedDict()
_DN_BYTES = [0]
DN_LIMIT = 300 << 20


def denoise(m: np.ndarray) -> np.ndarray:
    """The prepared take with each band turned down where it holds only the recording's noise. Zero phase; the
    bands are split by subtraction, so where nothing is turned down the take comes back unchanged."""
    x = np.asarray(m, dtype=np.float64)
    if len(x) < int(0.25 * SR):
        return x
    b, a = signal.iirnotch(HUM_HZ, 8.0, fs=SR)
    x = signal.filtfilt(b, a, x)
    rest, out = x, np.zeros(len(x))
    bands = []
    for edge, _ in NOISE_BANDS[:-1][::-1]:              # from the top: above 5 kHz, 1.5-5 kHz, 300-1500 Hz, below
        hi = signal.sosfiltfilt(signal.butter(4, edge, "high", fs=SR, output="sos"), rest)
        bands.append(hi)
        rest = rest - hi
    bands.append(rest)
    w = int(0.02 * SR)
    for band, (_, floor) in zip(bands, NOISE_BANDS[::-1]):
        env = np.sqrt(np.maximum(uniform_filter1d(band ** 2, size=w, mode="nearest"), 0.0) + 1e-30)
        rel = 20 * np.log10(env) - floor
        cut = NOISE_CUT * np.clip((NOISE_HI - rel) / (NOISE_HI - NOISE_LO), 0.0, 1.0)
        cut = minimum_filter1d(cut, size=2 * w + 1, mode="nearest")          # open 20 ms early, close 20 ms late
        cut = uniform_filter1d(cut, size=2 * w, mode="nearest")
        out += band * 10 ** (-cut / 20.0)
    return out


def denoised(take: gt.Take) -> np.ndarray:
    x = _DN.get(take.key)
    if x is not None:
        _DN.move_to_end(take.key)
        return x
    x = np.ascontiguousarray(denoise(gt.load(take)), dtype=np.float32)
    x.flags.writeable = False
    _DN[take.key] = x
    _DN_BYTES[0] += x.nbytes
    while _DN_BYTES[0] > DN_LIMIT and len(_DN) > 1:
        _DN_BYTES[0] -= _DN.popitem(last=False)[1].nbytes
    return x


# ------------------------------------------------------------------------------------------ bends
def bend_curve(e, n: int) -> np.ndarray | None:
    """Semitones above the written pitch for every sample of a note, from params.bend ([[seconds, semitones],
    ...], linear between the points, held outside them) and params.vibrato (a depth in cents, or
    {"depth": cents, "rate": Hz, "delay": seconds}). A string can only be bent UP, and vibrato on a guitar is a
    small bend up and back, so the curve never goes below the written pitch. None if the note has neither."""
    bend, vib = e.params.get("bend"), e.params.get("vibrato")
    if not bend and not vib:
        return None
    t = np.arange(n) / SR
    c = np.zeros(n)
    if bend:
        pts = np.asarray(bend, dtype=float)
        c += np.interp(t, pts[:, 0], pts[:, 1])
    if vib:
        v = vib if isinstance(vib, dict) else {"depth": float(vib)}
        depth, rate, delay = float(v.get("depth", 30.0)) / 100.0, float(v.get("rate", 5.5)), float(v.get("delay", 0.18))
        on = np.clip((t - delay) / 0.25, 0.0, 1.0)
        c += 0.5 * depth * on * (1.0 - np.cos(2 * np.pi * rate * (t - delay)))
    return np.maximum(c, 0.0)


def warp(y: np.ndarray, pos: np.ndarray) -> np.ndarray:
    """y read at the (rising) sample positions `pos`: a windowed-sinc interpolation over 32 samples. Bends go up
    by four semitones at most, so the signal is read at most a quarter faster than it was written: nothing a
    guitar string holds comes near the band limit at that rate."""
    half = 16
    i0 = np.floor(pos).astype(np.int64)
    fr = pos - i0
    yp = np.concatenate([np.zeros(half), y, np.zeros(half + 2)])
    out = np.zeros(len(pos))
    for k in range(-half + 1, half + 1):
        d = k - fr
        wnd = 0.5 + 0.5 * np.cos(np.pi * d / half)
        out += yp[np.clip(i0 + k, -half, len(y) + half) + half] * np.sinc(d) * wnd
    return out


# ------------------------------------------------------------------------------------------ the instrument
class OverdriveGuitar(ElectricGuitar):
    id = "guitar_overdrive"
    name = "Electric guitar, overdriven (the green Gretsch of guitar_electric through our own amplifier model)"
    S_LO, S_HI = 26.0, 12.0           # what the PICK gives the amplifier: dB per unit d below / above velocity 96
    # how much louder a harder stroke comes OUT, by sound: dB per unit d below / above velocity 96
    LAW = {"crunch": (18.0, 6.0), "rhythm": (11.0, 5.0), "lead": (6.0, 3.5)}
    # a stroke of n strings is this x log2(n) dB louder than one string (what the amplifier itself does, rounded)
    STROKE_DB = {"crunch": 1.6, "rhythm": 1.2, "lead": 0.4}
    # dB from the lowest note to the highest: a real amplifier gives high notes more (the cabinet's presence peak)
    REGISTER_DB = {"crunch": 2.5, "rhythm": 2.5, "lead": 1.2}
    T_MEAS = 1.5                      # s of a stroke that are measured: the lead sound blooms, its loudest 400 ms
                                      # can lie up to 1.4 s in (282 notes: after 0.6 s in 28, after 1.5 s in none)
    MEAS_OS = 2                       # oversampling of the measuring pass: reads 0.000 to 0.025 dB above the 8x pass
    CTRL = 48                         # samples per value of the gain curve (1 ms)
    RIDER_SMOOTH = 0.012              # s: the gain curve is smoothed twice over this
    RIDER_FLOOR = 1e-8                # input power (-80 dBFS) under which the last stroke's gain simply holds
    RING_OUT = 0.4                    # s the amplifier is run on after its input has fallen silent
    SWITCH, SWITCH_PRE = 0.016, 0.010     # s: the amplifier changes setting over 16 ms, centred 10 ms before the stroke
    MUTE_DB, MUTE_TILT = 1.0, -6.0    # a palm-muted stroke into an amplifier is dug in: not softer than an open one
    MUTE_T60 = ((40, 0.38), (55, 0.28), (70, 0.19), (86, 0.13))     # and pressed harder, so the amplifier lets go of it
    MAX_BEND = 4.0                    # semitones a string can be bent
    # Tuning for the sound, cents by pitch (up to and including the pitch named). An amplifier brings up the upper
    # partials, and on the wound strings those run sharp (stiffness): the period of the amplified note, as a tuner
    # and the tests read it, comes out sharper than the clean note's: +4.5 cents on the low E string through the
    # lead sound (E2 +5.1), +2.2 on the A string, +0.9 on the D string; rhythm +1.7, +1.0, +0.6. The steps are
    # where the recordings change string. The takes are tuned down by that much, so the amplified note reads true.
    TUNE = {"crunch": ((44, 1.0), (54, 0.0), (63, -0.9)),
            "rhythm": ((44, -1.7), (49, -1.0), (58, -0.6)),
            "lead": ((44, -4.5), (49, -2.2), (54, -0.9))}
    BEND_MAX_S = 8.0                  # s: a bent note is followed for this long

    def __init__(self, sound: str = DEFAULT_SOUND, gain: float = 0.0, tone: float = 0.0, noise: float = 0.0,
                 oversample: int | None = None, **kw):
        super().__init__(**kw)
        if sound not in SOUNDS:
            raise ValueError(f"{self.id}: no sound '{sound}' (have {sorted(SOUNDS)})")
        self.default = Settings(sound, float(gain), float(tone), float(noise))
        self.oversample = oversample
        self._amps: dict = {}
        self.last_strokes: list[dict] = []

    # ---------------------------------------------------------------------------------------- validation
    def problems(self, notes):
        out = super().problems(notes)
        for e in notes:
            p = e.params
            if "sound" in p and p["sound"] not in SOUNDS:
                out.append(f"{self.id}: params.sound {p['sound']!r} is not one of {sorted(SOUNDS)} at t={e.start:.2f}")
            if "gain" in p and not (GAIN_RANGE[0] <= float(p["gain"]) <= GAIN_RANGE[1]):
                out.append(f"{self.id}: params.gain {p['gain']} outside {GAIN_RANGE[0]:.0f}..{GAIN_RANGE[1]:.0f} dB at t={e.start:.2f}")
            if "tone" in p and not (-1.0 <= float(p["tone"]) <= 1.0):
                out.append(f"{self.id}: params.tone {p['tone']} outside -1..1 at t={e.start:.2f}")
            if "noise" in p and not (0.0 <= float(p["noise"]) <= 1.0):
                out.append(f"{self.id}: params.noise {p['noise']} outside 0..1 at t={e.start:.2f}")
            if p.get("bend"):
                pts = np.asarray(p["bend"], dtype=float)
                if pts.ndim != 2 or pts.shape[1] != 2 or pts[:, 1].min() < 0.0 or pts[:, 1].max() > self.MAX_BEND \
                        or np.any(np.diff(pts[:, 0]) < 0.0):
                    out.append(f"{self.id}: params.bend must be [[seconds, semitones], ...], times rising, 0..{self.MAX_BEND:.0f} "
                               f"semitones up (a string cannot be bent down) at t={e.start:.2f}")
        return out

    # ---------------------------------------------------------------------------------------- the guitar
    def _hammers(self, p: int) -> list:
        """No recorded hammer-ons here: slurs are made from ordinary takes, as on the other two guitars (a pluck
        this much softer with the pick noise taken off). The green guitar's hammer-on takes carry other strings
        ringing along: the F4 take holds a second note at 333 Hz, 2 dB under its own fundamental at 352 Hz; the D5
        take a tone at 2.78 kHz that is no partial of it. Clean, that sits under the note. An amplifier makes sum
        and difference tones of it: the D5 hammer-on read 19 cents flat through the crunch sound, the F4 one 13."""
        return []

    def resampled(self, tk, pitch: float, tune: str = "long") -> np.ndarray:
        """As the clean guitar's, but from the denoised take."""
        key = (tk.take.key, round(float(pitch), 3), tune)
        y = self._cache.get(key)
        if y is not None:
            self._cache.move_to_end(key)
            return y
        x = denoised(tk.take)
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

    def _voice(self, v: Voice, n_avail: int, rng, rr: dict) -> np.ndarray:
        """The clean guitar's voice; with params.bend or params.vibrato the string is bent. The voice is made as
        if the string were not bent, on a clock that runs with the string (a bent string swings faster, so its
        sound is read faster), and the times at which it is stopped or cut are moved onto that clock, so they
        fall where the part says."""
        n_out = min(n_avail, int(self.BEND_MAX_S * SR))          # no take is longer
        if v.t_stop is not None:
            n_out = min(n_out, int((v.t_stop - v.t_on + 1.0) * SR))
        if v.t_cut is not None:
            n_out = min(n_out, int((v.t_cut - v.t_on + 0.1) * SR))
        curve = bend_curve(v.e, max(n_out, 2))
        if curve is None:
            return super()._voice(v, n_avail, rng, rr)
        pos = np.concatenate([[0.0], np.cumsum(2.0 ** (curve / 12.0))])[:-1]      # where the string's clock stands

        def on_string(t):
            return None if t is None else v.t_on + float(np.interp((t - v.t_on) * SR, np.arange(len(pos)), pos)) / SR
        v2 = replace(v, t_stop=on_string(v.t_stop), t_cut=on_string(v.t_cut))
        room = int(np.ceil(pos[-1])) + 2 if len(pos) >= n_avail else n_avail + int(pos[-1])
        y = super()._voice(v2, room, rng, rr)
        v.take, v.layer, v.tilt = v2.take, v2.layer, v2.tilt
        return warp(np.asarray(y, dtype=np.float64), pos[pos < len(y) - 1])[:n_avail]

    # ---------------------------------------------------------------------------------------- the amplifier
    def amp(self, s: Settings, measuring: bool = False) -> Amp:
        a = self._amps.get((s, measuring))
        if a is None:
            os_ = self.MEAS_OS if measuring else self.oversample
            a = self._amps[(s, measuring)] = Amp(s, **({"oversample": os_} if os_ else {}))
        return a

    def _settings(self, grp) -> Settings:
        def get(name, default):
            return next((v.e.params[name] for v in grp if name in v.e.params), default)
        d = self.default
        return Settings(str(get("sound", d.sound)), float(get("gain", d.gain)), float(get("tone", d.tone)), float(get("noise", d.noise)))

    def law_db(self, sound: str, d: float) -> float:
        lo, hi = self.LAW[sound]
        d = float(np.clip(d, 0.0, 1.0))
        return (lo if d < D_REF else hi) * (d - D_REF)

    def target_lufs(self, sound: str, d: float, pitch: float, n: int = 1) -> float:
        """Loudness (LUFS, momentary max) a stroke of n open strings is given: the reference at velocity 96 in
        the middle of the range, the sound's law for the dynamic, a little more for high notes and for chords."""
        lo, hi = self.ranges["sustain"]
        reg = self.REGISTER_DB[sound] * (float(np.clip(pitch, lo, hi)) - 0.5 * (lo + hi)) / (hi - lo)
        return REF_LUFS + self.law_db(sound, d) + reg + self.STROKE_DB[sound] * float(np.log2(n))

    def _open_twin(self, v: Voice, y: np.ndarray, n_avail: int, state, rr0: dict, nm: int) -> np.ndarray:
        """The first nm samples of this voice played as an open, plucked string that is left to ring: the voice
        itself if it is one, else the same pluck (same take, same dynamic) made again without its articulation."""
        e = v.e
        open_already = (e.articulation == "sustain" and v.slur_from < 0
                        and (v.t_stop is None or (v.t_stop - v.t_on) * SR >= nm)
                        and (v.t_cut is None or (v.t_cut - v.t_on - self.CHOKE_PRE) * SR >= nm))
        if open_already:
            return y[:nm]
        rng2 = np.random.Generator(np.random.PCG64())
        rng2.bit_generator.state = state
        v2 = Voice(replace(e, articulation="sustain"), v.idx, v.string, v.fret, -1, v.t_on, None, None, False, v.db)
        return self._voice(v2, n_avail, rng2, rr0)[:nm]

    def _play(self, notes, n: int, rng, measure: bool = True):
        """The guitar's signal (mono, n samples), the strokes (time and amplifier setting of every group of voices
        struck together) and the gain after the amplifier (dB, one value per CTRL samples).

        Each stroke is measured as soon as it is played (its open twin alone through the amplifier, MEAS_OS x
        oversampled) and then forgotten, so memory does not grow with the number of notes. Its gain goes into two
        running sums at the control rate: power x gain and power, of the stroke's own signal at the amplifier's
        input. Smoothed, their quotient is the average of the sounding strokes' gains, weighted by their power;
        where nothing sounds (below RIDER_FLOOR) the last stroke's gain holds."""
        vs = self.plan(notes, rng)
        rr: dict = {}
        di = np.zeros(n)
        nm = int(self.T_MEAS * SR)
        nc = n // self.CTRL + 2
        num, den, step = np.zeros(nc), np.zeros(nc), np.zeros(nc)
        strokes = []
        self.last_strokes = []
        last_c = 0.0
        i = 0
        while i < len(vs):
            k = i + 1
            while k < len(vs) and abs(notes[k].start - notes[i].start) <= 0.002:
                k += 1
            grp = [v for v in vs[i:k] if int(round(v.t_on * SR)) < n]
            i = k
            if not grp:
                continue
            first = min(int(round(v.t_on * SR)) for v in grp)
            twin = np.zeros(nm)
            parts = []
            settings = self._settings(grp)
            for v in grp:
                tune = next((c for hi, c in self.TUNE[settings.sound] if v.e.pitch <= hi), 0.0)
                if tune:
                    v.e = replace(v.e, params={**v.e.params, "detune": float(v.e.params.get("detune", 0.0)) + tune})
                s0 = int(round(v.t_on * SR))
                state, rr0 = rng.bit_generator.state, {key: list(val) for key, val in rr.items()}
                y = np.asarray(self._voice(v, n - s0, rng, rr), dtype=np.float64)
                mix_into(di, y, s0)
                parts.append((s0, y))
                mix_into(twin, self._open_twin(v, y, n - s0, state, rr0, nm), s0 - first)
            ds = []
            for v in grp:
                ex = 1.0
                if v.e.expr:
                    pts = np.asarray(v.e.expr, dtype=float)
                    ex = float(np.interp(0.0, pts[:, 0], pts[:, 1]))
                ds.append(float(np.clip(v.e.velocity / 127.0 * ex, 0.02, 1.0)))
            strokes.append({"t": first / SR, "settings": settings})
            if not measure:
                continue
            d, pitch = float(np.mean(ds)), float(np.mean([v.e.pitch for v in grp]))
            nat = mmax_lufs(self.amp(settings.quiet(), measuring=True).process(twin))
            jit = float(np.clip(rng.normal(0.0, self.JITTER_DB), -2 * self.JITTER_DB, 2 * self.JITTER_DB)) if self.humanize else 0.0
            target = self.target_lufs(settings.sound, d, pitch, len(grp)) + jit
            c = target - nat
            for s0, y in parts:                                  # the stroke's power at the amplifier's input, per CTRL samples
                y = y[: n - s0]
                lead_in = s0 % self.CTRL
                p = np.concatenate([np.zeros(lead_in), y * y, np.zeros(-(lead_in + len(y)) % self.CTRL)])
                p = p.reshape(-1, self.CTRL).mean(axis=1)
                b = s0 // self.CTRL
                num[b:b + len(p)] += c * p
                den[b:b + len(p)] += p
            step[first // self.CTRL if strokes[1:] else 0] += c - last_c
            last_c = c
            self.last_strokes.append({"t": round(first / SR, 4), "n": len(grp), "d": round(d, 4), "sound": settings.sound,
                                      "natural_lufs": round(nat, 2), "target_lufs": round(float(target), 2), "gain_db": round(float(c), 2)})
        self.last_plan = [{"pitch": v.e.pitch, "string": v.string, "fret": v.fret, "t_on": v.t_on, "t_stop": v.t_stop,
                           "t_cut": v.t_cut, "slur_from": v.slur_from, "take": v.take, "layer": v.layer,
                           "tilt": round(v.tilt, 2)} for v in vs]
        w = max(2, int(round(self.RIDER_SMOOTH * SR / self.CTRL)))
        hold = np.cumsum(step)
        for arr in (num, den, hold):
            arr[:] = uniform_filter1d(uniform_filter1d(arr, size=w, mode="nearest"), size=w, mode="nearest")
        return di, strokes, (num + self.RIDER_FLOOR * hold) / (den + self.RIDER_FLOOR)

    def render_di(self, notes, seed: int = 0) -> np.ndarray:
        """What goes into the amplifier (mono, 48 kHz): for tests and measurements."""
        notes = sorted(notes, key=lambda e: (e.start, e.pitch))
        probs = self.problems(notes)
        if probs:
            raise PlayabilityError("\n".join(probs[:20]))
        n = int(np.ceil((max((e.end for e in notes), default=0.0) + self.tail) * SR))
        return self._play(notes, n, np.random.default_rng(seed), measure=False)[0]

    def _amplify(self, di: np.ndarray, strokes, rng) -> np.ndarray:
        """The signal through the amplifier as the strokes set it: one pass per setting, each over the stretches
        in which it is on (a crossfade at every change)."""
        n = len(di)
        runs = []                                                # (first sample, setting)
        for st in strokes:
            if not runs or runs[-1][1] != st["settings"]:
                runs.append((int(round((st["t"] - self.SWITCH_PRE) * SR)), st["settings"]))
        seed = int(rng.integers(0, 2 ** 31 - 1))
        if not runs:
            return np.zeros(n)
        if len(runs) == 1:
            s = runs[0][1]
            x = di + self.amp(s).noise(n, seed) * self._fade_out(n) if s.noise > 0.0 else di
            return self._sounding(self.amp(s), x)
        out = np.zeros(n)
        half = int(self.SWITCH * SR / 2)
        ramp = rise(2 * half)

        def fade(w, c, up):                                      # a crossfade centred on sample c
            idx = np.arange(max(0, c - half), min(n, c + half))
            w[idx] *= ramp[idx - (c - half)] if up else ramp[::-1][idx - (c - half)]
            if up:
                w[:max(0, c - half)] = 0.0
            else:
                w[min(n, c + half):] = 0.0
        for s in dict.fromkeys(r[1] for r in runs):
            w = np.zeros(n)
            for j, (a, sj) in enumerate(runs):
                if sj != s:
                    continue
                wj = np.ones(n)
                if j:
                    fade(wj, a, True)
                if j + 1 < len(runs):
                    fade(wj, runs[j + 1][0], False)
                w += wj
            x = di * w
            if s.noise > 0.0:
                x = x + self.amp(s).noise(n, seed) * self._fade_out(n) * w
            out += self._sounding(self.amp(s), x)
        return out

    def _sounding(self, amp: Amp, x: np.ndarray) -> np.ndarray:
        """amp.process(x), but only where there is something to amplify: every stretch of signal, with the
        RING_OUT seconds after it in which the filters die away (more than 300 dB down by then). A guitar that
        rests for a minute costs nothing; with params.noise the amplifier never rests."""
        n = len(x)
        out = np.zeros(n)
        blk = 480                                               # signal or silence is decided per 10 ms
        nb = -(-n // blk)
        on = np.nonzero(np.concatenate([x, np.zeros(nb * blk - n)]).reshape(nb, blk).any(axis=1))[0]
        if not len(on):
            return out
        ring = int(self.RING_OUT * SR)
        cuts = np.nonzero(np.diff(on) > ring // blk)[0]
        for a, b in zip(np.concatenate([[on[0]], on[cuts + 1]]), np.concatenate([on[cuts], [on[-1]]])):
            a, b = a * blk, min(n, (b + 1) * blk + ring)
            out[a:b] = amp.process(x[a:b])
        return out

    @staticmethod
    def _fade_out(n: int, secs: float = 1.0) -> np.ndarray:
        g = np.ones(n)
        k = min(n, int(secs * SR))
        g[n - k:] = rise(k)[::-1]
        return g

    # ---------------------------------------------------------------------------------------- render
    def render_notes(self, notes, n, rng):
        di, strokes, gain = self._play(notes, n, rng)
        out = self._amplify(di, strokes, rng)
        centres = (np.arange(len(gain)) + 0.5) * self.CTRL
        for a in range(0, n, SR):                                # the gain curve drawn out to every sample, a second at a time
            b = min(n, a + SR)
            out[a:b] *= 10 ** (np.interp(np.arange(a, b), centres, gain) / 20.0)
        k = int(0.03 * SR)
        out[n - k:] *= rise(k)[::-1]
        self.last_gr_db = 0.0
        if self.limiter:
            out, self.last_gr_db = safety_limiter(out, threshold_db=-1.5)
        return np.stack([out, out], axis=1)
