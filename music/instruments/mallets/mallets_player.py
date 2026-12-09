"""The three mallet instruments: xylophone, marimba, vibraphone (VCSL samples, see mallets_takes.py).

Built on core.sampler (Zone, ArtSpec and Sampler.extend; the layer weights follow Sampler's crossfade) with its
own struck-note loop, as bells/bells_glock.py does:

  * one stroke = the take(s) of ONE bar for the chosen mallet, resampled to the note's pitch (root = the measured
    f0 of the take, so every note is in tune at A4 = 440 whatever the recording's tuning), each take normalised
    to -20 LUFS (momentary max). Velocity d = v/127 (x expr at the stroke) crossfades between the bar's
    recorded layers (aligned at calibration so the sum is coherent; the weights are divided by
    sqrt(wa^2 + wb^2 + 2 rho wa wb) with the measured correlation rho: constant power) and sets the level:
    slope s_lo dB per unit d below velocity 96 (calibrated per mallet from the recorded pp -> ff difference,
    clamped 24..40) and S_HI = 6 dB per unit d above (at the top a harder stroke adds brightness, not level:
    mallet attacks have 10-16 dB of crest factor, the single-note peak must stay under -3 dBFS).
  * round robin: repeated strokes on one pitch alternate between the nearest bar and the second-nearest bar
    when that one is within RR_SPAN semitones (a real other bar, shifted), plus +-0.3 dB / +-2.5 % velocity per
    stroke. Residual level trims per pitch and per bar rank come from calibration (rendered loudness).
  * chords: notes starting together are spread over 0-6 ms (four mallets never land in the same 0.1 ms).
  * let-ring notes are fitted smoothly into the note's duration + `tail` (end_fit), the buffer ends silent.
  * roll: alternating strokes (right/left hand, left 0.4 dB weaker) at `rate` strokes per second (default by
    register, params.rate overrides) with +-6 % timing jitter, from the note start to half a stroke before its
    end; each stroke's dynamic follows velocity x expr at its time (crescendo rolls), each stroke rings on
    under the next (no dampers on xylophone and marimba). A per-pitch roll trim (calibration) puts a velocity-96
    roll at the same momentary loudness as a velocity-96 hit.
  * vibraphone: hit = pedal down (let ring); sustain = the pedal is held for the note's duration, then the
    damper falls (T60 0.4 s, params.damp overrides); bowed = the bowed takes (one dynamic; velocity and expr set
    the level continuously, the steady bowed part is crossfade-looped for long notes; damper at note-off, T60
    0.6 s). params.motor (Hz, or True = 4.5 Hz) turns on the motor: the resonator discs modulate the
    fundamental band (below 2.2 x f0) by params.motor_depth (default 0.7); the phase is that of one shaft
    turning since t = 0 of the piece, so every note pulses together.
  * a transparent safety limiter (-1.5 dBFS) at the end, idle for single notes and ordinary chords.
"""
from __future__ import annotations

from collections import OrderedDict

import numpy as np
from scipy import signal

from core import SR
from core.dsp import biquad, mix_into
from core.instrument import PlayabilityError
from core.resample import resample
from core.sampler import ArtSpec, Sampler, Zone
from core.theory import midi_to_hz

from mallets_common import damper_gain, end_fit, interp_table, load_calibration, safety_limiter
from mallets_takes import LAYER_POS, inventory, processed

D_REF = 96.0 / 127.0


class MalletInstrument(Sampler):
    INST = ""
    MALLETS: tuple = ("default",)
    DEFAULT_MALLET = "default"
    S_HI = 6.0                    # dB per unit d above velocity 96
    S_LO_RANGE = (24.0, 40.0)     # clamp of the calibrated slope below velocity 96
    RR_SPAN = 5.5                 # semitones: the second-nearest bar joins the round robin if this close
    CHORD_SPREAD = 0.010          # s: notes starting together land 0-10 ms apart (two hands, four mallets)
    BRIGHT_DB = 0.0               # extra high shelf (dB per unit d, 0 at velocity 96) above SHELF_RATIO x f0
    SHELF_RATIO = 2.5
    ROLL_RATE = ((60, 14.0), (108, 17.0))
    END_FADE = 1.0
    MALLET_TRIM_SCALE = 0.5       # mallet trim = this x the natural loudness difference to the default mallet
    CACHE_BYTES = 512 << 20       # resampled takes kept per instance (least recently used dropped first)
    ROLL_CONTACT = 1.0            # amplitude left of the ringing bar when the next roll stroke lands (mallet contact)
    LIMITER_RELEASE = 0.12
    JITTER_D, JITTER_DB = 0.015, 0.25

    def __init__(self, trims: bool = True, humanize: bool = True, limiter: bool = True, **options):
        super().__init__(**options)
        cal = load_calibration()
        tk = cal.get("takes", {}).get("takes", {})
        self._pairs = cal.get("takes", {}).get("pairs", {})
        dyn = cal.get("dyn", {}).get(self.INST, {})
        self._trims = cal.get("trims", {}).get(self.INST, {}) if trims else {}
        self.humanize, self.limiter = humanize, limiter
        self._layer_name = {v: k for k, v in LAYER_POS[self.INST].items()}
        self._shift: dict[str, int] = {}
        self._bow: dict[str, dict] = {}
        zones: dict[str, list] = {}
        for t in inventory():
            if t.inst != self.INST:
                continue
            c = tk.get(t.key, {})
            self._shift[t.path] = int(c.get("shift", 0))
            if t.bowed:
                self._bow[t.path] = {"bar": t.bar, "a": c.get("loop_a", 1.0), "b": c.get("loop_b", 3.0),
                                     "end": c.get("bow_end", 3.3)}
            zones.setdefault(t.mallet, []).append(
                Zone(path=t.path, root=float(c.get("root", t.bar)), layer=t.pos, gain_db=-20.0 - float(c.get("lufs_mmax", -20.0))))
        self.specs = {m: ArtSpec(zones=zs, attack=0.0, one_shot=True) for m, zs in zones.items()}
        self._bars = {m: self._group_bars(s) for m, s in self.specs.items()}
        lo_c, hi_c = self.S_LO_RANGE
        self.s_lo = {m: float(np.clip(dyn.get(m, {}).get("s_lo", 30.0), lo_c, hi_c)) for m in self.specs}
        self.mallet_trim = {}
        for m in self.MALLETS:
            nat = [v for k, v in dyn.get(m, {}).items() if k.startswith("natural_vs_")]
            self.mallet_trim[m] = float(np.clip(self.MALLET_TRIM_SCALE * nat[0], -4.0, 2.0)) if nat else 0.0
        self.arts = {a: self.specs["bow" if a == "bowed" else self.DEFAULT_MALLET] for a in self.ranges}
        self._cache: OrderedDict = OrderedDict()
        self._cache_bytes = 0
        self.last_gr_db = 0.0

    # ---------------------------------------------------------------------------------------- validation
    def problems(self, notes):
        out = super().problems(notes)
        for e in notes:
            m = e.params.get("mallet")
            if m is not None and e.articulation != "bowed" and m not in self.MALLETS:
                out.append(f"{self.id}: params.mallet '{m}' not available (have {list(self.MALLETS)}) at t={e.start:.2f}")
            r = e.params.get("rate")
            if r is not None and not (4.0 <= float(r) <= 30.0):
                out.append(f"{self.id}: roll rate {r} outside 4..30 strokes/s at t={e.start:.2f}")
        return out

    # ---------------------------------------------------------------------------------------- levels
    def dyn_db(self, d: float, mallet: str) -> float:
        d = float(np.clip(d, 0.0, 1.0))
        return self.s_lo.get(mallet, 30.0) * (d - D_REF) if d < D_REF else self.S_HI * (d - D_REF)

    def trim_db(self, kind: str, mallet: str, pitch: float, rank: int = 0) -> float:
        t = self._trims.get(mallet, {}).get(kind)
        if not t:
            return 0.0
        if kind == "hit":
            t = t.get(str(rank)) or t.get("0", {})
        return interp_table(t, pitch)

    def roll_rate(self, pitch: float) -> float:
        (p0, r0), (p1, r1) = self.ROLL_RATE
        return float(np.interp(pitch, [p0, p1], [r0, r1]))

    # ---------------------------------------------------------------------------------------- bars
    @staticmethod
    def _group_bars(spec: ArtSpec) -> dict:
        out: dict = {}
        for z in spec.zones:
            out.setdefault(int(round(z.root)), {})[round(z.layer, 4)] = z
        return out

    def choose(self, mallet: str, pitch: float, rank: int) -> tuple[int, dict, int]:
        """(bar, {layer position: zone}, rank used): nearest bar, or the second-nearest within RR_SPAN."""
        bars = self._bars[mallet]
        order = sorted(bars, key=lambda b: (abs(next(iter(bars[b].values())).root - pitch), b))
        cands = [order[0]]
        if len(order) > 1 and abs(next(iter(bars[order[1]].values())).root - pitch) <= self.RR_SPAN:
            cands.append(order[1])
        r = rank % len(cands)
        return cands[r], bars[cands[r]], r

    def play(self, z: Zone, pitch: float, n_out: int) -> np.ndarray:
        """The processed take resampled to `pitch` (cached), first n_out samples (shorter if the take ends)."""
        key = (z.path, round(pitch, 4))
        full = self._cache.get(key)
        if full is not None:
            self._cache.move_to_end(key)
        else:
            x = processed(str(z.path), int(round(z.root)), False, self._shift.get(str(z.path), 0))
            step = 2.0 ** ((pitch - z.root) / 12.0)
            full = resample(x, step, out_len=int((len(x) - 1) / step), start=0.0)
            self._cache[key] = full
            self._cache_bytes += full.nbytes
            while self._cache_bytes > self.CACHE_BYTES and len(self._cache) > 1:
                self._cache_bytes -= self._cache.popitem(last=False)[1].nbytes
        return full[:n_out]

    def strike(self, mallet: str, pitch: float, d: float, rank: int, n_out: int) -> tuple[np.ndarray, int]:
        """One stroke at unit level (each take at -20 LUFS) with the layer crossfade; (audio float64, rank)."""
        bar_id, bar, r = self.choose(mallet, pitch, rank)
        levels = sorted(bar)
        if len(levels) == 1:
            weights = {levels[0]: 1.0}
        else:
            lv = np.array(levels)
            dc = float(np.clip(d, lv[0], lv[-1]))
            j = int(np.clip(np.searchsorted(lv, dc, side="right") - 1, 0, len(lv) - 2))
            frac = (dc - lv[j]) / (lv[j + 1] - lv[j])
            wa, wb = 1.0 - frac, frac
            key = f"{self.INST}/{mallet}/{bar_id}:{self._layer_name[levels[j]]}-{self._layer_name[levels[j + 1]]}"
            rho = float(self._pairs.get(key, 0.0))
            norm = 1.0 / np.sqrt(max(wa * wa + wb * wb + 2 * rho * wa * wb, 1e-6))
            weights = {levels[j]: wa * norm, levels[j + 1]: wb * norm}
        parts = [(self.play(bar[lv], pitch, n_out), w * 10 ** (bar[lv].gain_db / 20.0)) for lv, w in weights.items() if w > 1e-3]
        n = max(len(p) for p, _ in parts)
        y = np.zeros((n, 2))
        for p, g in parts:
            y[:len(p)] += p * g
        gdb = self.BRIGHT_DB * (float(np.clip(d, 0.0, 1.0)) - D_REF)
        if abs(gdb) > 0.05:      # a harder stroke excites the upper partials more than the recorded layers show
            y = signal.sosfilt(biquad("highshelf", min(self.SHELF_RATIO * midi_to_hz(pitch), 0.4 * SR), 0.707, gdb), y, axis=0)
        return y, r

    # ---------------------------------------------------------------------------------------- notes
    def _next_rank(self, rr: dict, e) -> int:
        if "rank" in e.params:
            return int(e.params["rank"])
        k = round(float(e.pitch), 2)
        r = rr.get(k, 0)
        rr[k] = r + 1
        return r

    def _expr_at(self, e, t: float) -> float:
        if not e.expr:
            return 1.0
        pts = np.asarray(e.expr, dtype=float)
        return float(np.interp(min(t, e.duration), pts[:, 0], pts[:, 1]))

    def _hit(self, e, mallet: str, n_fit: int, rng, rr: dict) -> np.ndarray:
        d = (e.velocity / 127.0) * self._expr_at(e, 0.0)
        jit = 0.0
        if self.humanize:
            d *= float(np.exp(rng.normal(0.0, self.JITTER_D)))
            jit = float(rng.normal(0.0, self.JITTER_DB))
        rank = self._next_rank(rr, e)
        n_note = n_fit
        if e.articulation == "sustain":
            t60 = float(e.params.get("damp", self.DAMP_T60))
            gate = int(round(e.duration * SR))
            n_note = min(n_fit, gate + int((1.75 * t60 + 0.05) * SR))
        y, r = self.strike(mallet, float(e.pitch), d, rank, n_note)
        lvl = self.dyn_db(d, mallet) + self.mallet_trim.get(mallet, 0.0) + self.trim_db("hit", mallet, e.pitch, r) + jit
        y *= 10 ** (lvl / 20.0)
        g = end_fit(len(y), n_fit, self.END_FADE)
        if e.articulation == "sustain":
            g *= damper_gain(len(y), gate, t60)
        return y * g[:, None]

    def _roll(self, e, mallet: str, n_fit: int, rng, rr: dict) -> np.ndarray:
        rate = float(e.params.get("rate", self.roll_rate(e.pitch)))
        dt = 1.0 / rate
        times = [0.0]
        t = dt
        while t <= e.duration - 0.5 * dt:
            times.append(t)
            t += dt * (1.0 + (float(rng.uniform(-0.06, 0.06)) if self.humanize else 0.0))
        buf = np.zeros((n_fit, 2))
        # contact damping spread over 40 % of the stroke interval (>= 20 ms): a 4 ms step put sidebands +-250 Hz
        # around the note, i.e. thumps under the fundamental (-30 dB re the roll, v0 of this folder)
        nr0 = int(max(0.02, 0.4 * dt) * SR)
        ramp = 1.0 - (1.0 - self.ROLL_CONTACT) * (0.5 - 0.5 * np.cos(np.pi * (np.arange(nr0) + 0.5) / nr0))
        trim = self.mallet_trim.get(mallet, 0.0) + self.trim_db("roll", mallet, e.pitch)
        for k, tk in enumerate(times):
            hand = k % 2
            d = (e.velocity / 127.0) * self._expr_at(e, tk) * (0.975 if hand else 1.0)
            jit = -0.4 * hand
            if self.humanize:
                d *= float(np.exp(rng.normal(0.0, self.JITTER_D)))
                jit += float(rng.normal(0.0, self.JITTER_DB))
            s = int(round(tk * SR))
            if s >= n_fit:
                break
            y, _ = self.strike(mallet, float(e.pitch), d, self._next_rank(rr, e), n_fit - s)
            if k and self.ROLL_CONTACT < 1.0:      # the mallet's contact takes energy out of the ringing bar
                nr = min(len(ramp), n_fit - s)
                buf[s:s + nr] *= ramp[:nr, None]
                buf[s + nr:] *= self.ROLL_CONTACT
            mix_into(buf, y * 10 ** ((self.dyn_db(d, mallet) + trim + jit) / 20.0), s)
        return buf * end_fit(n_fit, n_fit, self.END_FADE)[:, None]

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        nstart: dict = {}
        for e in notes:
            k = round(e.start, 3)
            nstart[k] = nstart.get(k, 0) + 1
        rr: dict = {}
        for e in notes:
            spread = float(rng.uniform(0.0, self.CHORD_SPREAD)) if (self.humanize and nstart[round(e.start, 3)] > 1) else 0.0
            s0 = int(round((e.start + spread) * SR))
            n_fit = max(1, min(n - s0, int(round((e.duration + self.tail) * SR))))
            mallet = e.params.get("mallet", self.DEFAULT_MALLET)
            if e.articulation == "roll":
                buf = self._roll(e, mallet, n_fit, rng, rr)
            elif e.articulation == "bowed":
                buf = self._bowed(e, n_fit)
            else:
                buf = self._hit(e, mallet, n_fit, rng, rr)
            buf = self.post(buf, e, s0)
            mix_into(out, buf, s0)
        self.last_gr_db = 0.0
        if self.limiter:
            out, self.last_gr_db = safety_limiter(out, threshold_db=-1.5, release=self.LIMITER_RELEASE)
        return out

    def post(self, buf: np.ndarray, e, s0: int) -> np.ndarray:
        return buf

    def _bowed(self, e, n_fit):
        raise PlayabilityError(f"{self.id}: no bowed notes")


# ------------------------------------------------------------------------------------------ the three ids
class Xylophone(MalletInstrument):
    id = "xylophone"
    name = "Xylophone (VCSL: hard, medium, soft mallets x pp/ff)"
    family = "mallets"
    INST = "xylophone"
    MALLETS = ("hard", "medium", "soft")
    DEFAULT_MALLET = "hard"
    ranges = {"hit": (65, 108), "roll": (65, 108)}      # F4..C8 sounding (written F3..C7, sounds an octave up)
    max_polyphony = 4
    tail = 2.0
    END_FADE = 0.6
    ROLL_CONTACT = 0.75           # hard mallets, short contact
    LIMITER_RELEASE = 0.04        # chords: the short, peaky strikes recover fast
    ROLL_RATE = ((65, 14.0), (108, 17.0))
    BRIGHT_DB = 10.0              # the hard and soft pp/ff takes differ little in brightness (centroid ratio 0.97)


class Marimba(MalletInstrument):
    id = "marimba"
    name = "Marimba (VCSL: soft/medium/loud)"
    family = "mallets"
    INST = "marimba"
    MALLETS = ("default",)
    DEFAULT_MALLET = "default"
    ranges = {"hit": (41, 96), "roll": (41, 96)}        # F2..C7: a 4.5-octave low-F marimba
    max_polyphony = 4
    tail = 5.0
    END_FADE = 1.5
    ROLL_CONTACT = 0.55           # soft yarn mallets rest 3-5 ms on the bar: ~ a half period of the low bars
    ROLL_RATE = ((41, 8.0), (96, 13.0))


class Vibraphone(MalletInstrument):
    id = "vibraphone"
    name = "Vibraphone (VCSL: soft and hard mallets, bowed; synthesised motor)"
    family = "mallets"
    INST = "vibraphone"
    MALLETS = ("soft", "hard")
    DEFAULT_MALLET = "soft"
    ranges = {"hit": (53, 89), "sustain": (53, 89), "bowed": (53, 89)}   # F3..F6
    max_polyphony = 8
    tail = 6.0
    END_FADE = 2.5
    DAMP_T60 = 0.4
    BOW_DAMP_T60 = 0.6
    BOW_S_LO = 24.0               # bowed: level slope below velocity 96 (bow pressure; one recorded dynamic)
    # the files' v1/v2/v3 are not one scale across mallets (soft v2 takes were recorded 7 dB louder than hard
    # v2): the two mallets are matched in loudness, the mallet changes the timbre only
    MALLET_TRIM_SCALE = 0.0
    MOTOR_RATE = 4.5
    MOTOR_DEPTH = 0.7
    MAX_BOWS = 2

    def problems(self, notes):
        out = super().problems(notes)
        bowed = [e for e in notes if e.articulation == "bowed"]
        pts = sorted([(e.start, 1) for e in bowed] + [(e.end - 1e-4, -1) for e in bowed], key=lambda p: (p[0], p[1]))
        cur = 0
        for t, dd in pts:
            cur += dd
            if cur > self.MAX_BOWS:
                out.append(f"{self.id}: {cur} bowed notes at once at t={t:.2f} (two bows at most)")
                break
        return out

    def _bowed(self, e, n_fit):
        zs = self.specs["bow"].zones
        z = min(zs, key=lambda z: (abs(z.root - e.pitch), z.root))
        b = self._bow[str(z.path)]
        x = processed(str(z.path), int(b["bar"]), True)
        t60 = float(e.params.get("damp", self.BOW_DAMP_T60))
        gate = int(round(e.duration * SR))
        n_note = min(n_fit, gate + int((1.75 * t60 + 0.05) * SR))
        step = 2.0 ** ((e.pitch - z.root) / 12.0)
        src = x[: int(b["end"] * SR)]
        need = int(n_note * step) + 64
        if need > len(src):
            spec = ArtSpec(zones=[], loop_from=b["a"] * SR / len(src), loop_to=min(1.0, b["b"] * SR / len(src)),
                           loop_xfade=0.25)
            src = Sampler.extend(src, need, spec)
        y = resample(src, step, out_len=n_note, start=0.0).astype(np.float64)
        if len(y) < n_note:
            y = np.concatenate([y, np.zeros((n_note - len(y), 2))])
        # continuous level (bow pressure): velocity x expr at control rate
        tb = np.arange(0, n_note + 256, 256) / SR
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            ex = np.interp(np.minimum(tb, e.duration), pts[:, 0], pts[:, 1])
        else:
            ex = np.ones(len(tb))
        d = np.clip((e.velocity / 127.0) * ex, 0.0, 1.0)
        lvl = np.where(d < D_REF, self.BOW_S_LO * (d - D_REF), self.S_HI * (d - D_REF))
        lvl = lvl + z.gain_db + self.trim_db("bowed", "bow", e.pitch)
        g = np.interp(np.arange(n_note), tb * SR, 10 ** (lvl / 20.0))
        g *= damper_gain(n_note, gate, t60) * end_fit(n_note, n_fit, self.END_FADE)
        return y * g[:, None]

    def post(self, buf, e, s0):
        motor = e.params.get("motor")
        if not motor:
            return buf
        rate = self.MOTOR_RATE if motor is True else float(motor)
        depth = float(np.clip(e.params.get("motor_depth", self.MOTOR_DEPTH), 0.0, 1.0))
        sos = signal.butter(2, min(2.2 * midi_to_hz(e.pitch), 0.45 * SR), "low", fs=SR, output="sos")
        low = signal.sosfiltfilt(sos, buf, axis=0)
        t = (s0 + np.arange(len(buf))) / SR
        m = 1.0 - depth * (0.5 - 0.5 * np.cos(2 * np.pi * rate * t))
        return (buf - low) + low * m[:, None]
