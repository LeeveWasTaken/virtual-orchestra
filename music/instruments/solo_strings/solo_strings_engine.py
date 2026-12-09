"""Solo strings: the engine of one bowed-string player (cello_solo, viola_solo).

What it does (and why it has its own render_notes instead of core.sampler):
  lines       every note belongs to one of at most two lines (double stops). A slurred note continues its line.
  takes       all sustained takes are steady tones exactly on their key (solo_strings_cond), so two takes of one
              pitch can be joined IN PHASE. A held note plays one take at a time; when its dynamic crosses into
              another recorded dynamic the take changes with a short phase-aligned crossfade (never two takes of
              a solo instrument side by side).
  legato      up to a minor third the pitch moves continuously from the old note to the new one (a finger put
              down or lifted, 45 ms) while the takes crossfade in phase; wider intervals crossfade quickly with a
              small scoop (a shift or a string crossing); `portamento` slides the whole interval.
  vibrato     the engine's own, continuous along a slurred line: depth by register and dynamic (measured on
              TinySOL's players), by note length (none on a short note, full from about 0.75 s) and growing while
              a note is held; rate and depth wander; level and brightness move with it.
  colour      every take is first put on the harmonic levels its pitch is to have (a cello take moved to another
              semitone goes part of the way to the next recorded key; a borrowed viola take takes the colour of the
              played note's own). Then, as the dynamic leaves the take's own recorded dynamic, every harmonic is
              moved towards its level in the neighbouring one, so two takes meet on the same harmonic levels where
              they change. Both are zero-phase EQs on the take itself. One shelf, the same for every take, makes
              louder brighter on top of that.
  dynamics    one loudness law for every note (level_db).
              The loudness of every take, at every semitone and morph, is measured through this engine
              (level_calibration.json) and taken out, so loudness follows velocity alone.
  short notes a stroke starts where its tone has formed and is lifted to level at once (solo_strings_cond.speak);
              its body lasts the written duration (0.06 s to the take's own length), then the string rings out.
  tremolo     bow strokes cut from two different sustained takes in turn (down-bow and up-bow on the cello).
Everything is mono (both sources are), written to both channels.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy import signal

from core import SR
from core.events import NoteEvent
from core.instrument import Instrument
import solo_strings_cond as C
import solo_strings_dsp as D
from solo_strings_dsp import CTRL, raised, smoothstep

HERE = Path(__file__).resolve().parent
CAL = json.loads((HERE / "calibration.json").read_text(encoding="utf-8"))
_LC = HERE / "level_calibration.json"
LCAL = json.loads(_LC.read_text(encoding="utf-8")) if _LC.exists() else {}

REFERENCE_LUFS = -20.0
D_REF = 96 / 127                 # the dynamic the reference level refers to (velocity 96)
SLOPE_LO, SLOPE_HI = 30.8, 18.4  # dB per unit of dynamic below / above D_REF: velocity 30 is -16 dB, 127 is +4.5 dB
LEGATO_GAP = 0.04                # CONTRACT: start within 40 ms of the previous note's end
FAMILY = {"sustain": "sus", "legato": "sus", "tremolo": "trem", "staccato": "stroke", "pizzicato": "pizz"}


def level_db(d) -> np.ndarray:
    """Loudness (dB against the reference) of dynamic d = velocity / 127 x expr. Below 0.06 it also fades to
    nothing (a written niente)."""
    d = np.asarray(d, dtype=float)
    r = d - D_REF
    return np.where(r < 0, SLOPE_LO * r, SLOPE_HI * r) + 20 * np.log10(np.clip(d / 0.06, 1e-4, 1.0))


@dataclass
class Take:
    kind: str                   # "sus" | "stac" | "pizz"
    d: dict                     # the calibration entry (also what the conditioner is given)
    pos: float = 0.5            # dynamic position of its layer

    def __getattr__(self, k):
        if k == "d" or k.startswith("__"):
            raise AttributeError(k)
        try:
            return self.d[k]
        except KeyError:
            raise AttributeError(k) from None

    def audio(self) -> np.ndarray:
        return C.audio(self.kind, self.d)

    @property
    def root(self) -> float:    # sounding pitch of the conditioned take (MIDI)
        return self.d["key"] + (0.0 if self.kind == "sus" else self.d.get("cents", 0.0) / 100.0)


@dataclass
class Vib:
    depth: tuple = ((36, 8.0), (84, 16.0))      # (pitch, cents) sine amplitude at mf, amount 1
    dyn: tuple = ((0.2, 0.72), (0.55, 1.0), (0.9, 1.17))    # depth factor by dynamic
    rate: tuple = ((0.2, 4.9), (0.55, 5.2), (0.9, 5.3))     # Hz by dynamic
    floor: float = 0.25          # share of the depth that is there from the start of a bow
    delay: float = 0.06          # s before the bloom
    ramp: float = 0.45           # s to full depth
    am_db: float = 0.3           # level modulation (dB, sine amplitude) at the reference depth, in quadrature
    bright_db: float = 0.5       # brightness modulation of the shelf (dB) at the reference depth
    body: float = 0.115          # dB per cent: median |slope| of a harmonic's level against the pitch under vibrato
                                 # (measured on TinySOL's cello 0.122, viola 0.113; 0 = pitch-only vibrato)
    amount: float = 1.0          # default amount (params.vib)


@dataclass
class Seg:
    q: int                      # note index
    take: Take
    t_a: float                  # where it begins (note start or junction centre)
    t_b: float                  # where it ends (junction centre, or the end of the release)
    kin: str                    # "attack" | "slur" | "switch"
    w_in: float = 0.0           # crossfade length into it
    coherent: bool = True       # the crossfade into it is phase-aligned
    extra: dict = field(default_factory=dict)


class SoloString(Instrument):
    family = "strings"
    max_polyphony = 2            # double stops; three- and four-note chords are broken by the writer
    tail = 2.5
    cal_id = ""
    sus_layers: tuple = ()       # ((layer name, dynamic position), ...) soft to loud
    stroke_layers: tuple = ()
    vib = Vib()
    rel_t20: tuple = ((36, 0.30), (84, 0.10))   # s: how fast a stopped note dies away (20 dB)
    stroke_ring: tuple = ((36, 0.16), (84, 0.07))   # s (20 dB) after the bow has left on a short stroke
    stroke_max = 0.25            # s: the longest body of a derived stroke (the cello's own takes say theirs)
    stroke_offset_db = -1.5      # one short stroke (0.25 s) against a held note of the same velocity, 400 ms meter
    pizz_offset_db = -3.0        # one pluck against a held note
    trem_offset_db = 0.0         # the strokes' dips already take about 0.3 dB
    double_db = -1.5             # each note of a double stop (the bow is shared)
    dyn_shelf = 8.0              # dB of brightness per unit of dynamic, on top of what the takes bring
    pizz_tilt = 14.0             # dB of brightness per unit of dynamic for plucks (one recorded dynamic)
    pizz_top = 9.0               # dB per unit of dynamic above the reference for plucks (a pluck has a ceiling)
    pizz_ring = 2.0              # s a pluck may ring after its note-off
    hyst = 0.03                  # a take changes only once the dynamic is this far into the next layer
    trem_rate = 12.5             # bow strokes per second
    zone_reach = 1.6             # semitones a take may be moved (the cello's sustains are a minor third apart)
    rr_random_start = True       # the first bow of a pitch: either take (down or up); False: always the key's own
    open_low = 0                 # the lowest open string: no finger on it, so no vibrato unless params.vib asks

    def __init__(self, cal: bool = True, humanize: bool = True, speak: bool = True, **options):
        """cal False: without the level tables (the calibration measures with it); humanize False: no random
        choices; speak False: short notes read their takes from the start, unlifted (the README's "before")."""
        super().__init__(**options)
        self.cal, self.humanize, self.speak = cal, humanize, speak
        data = CAL[self.cal_id]
        eq = CAL["measured"]["pizz_formant"]
        pos = dict(self.sus_layers)
        self.sus = [Take("sus", t, pos[t["layer"]]) for t in data.get("sus", [])]
        spos = dict(self.stroke_layers)
        self.stac = [Take("stac", t, spos[t["layer"]]) for t in data.get("stac", [])]
        self.pizz = [Take("pizz", ({**t, "eq": eq} if t.get("shift") else t), D_REF) for t in data.get("pizz", [])]
        self._by_name = {t.name: t for t in self.sus + self.stac + self.pizz}
        self._ext: dict = {}
        self._ker: dict = {}
        self._hc: dict = {}
        self.used: list = []
        self._lc = LCAL.get(self.cal_id, {})
        if CAL.get("cond_key") != C.code_key():
            raise RuntimeError("solo_strings: calibration.json was built by other conditioning code: run "
                               "solo_strings_calib.py, then solo_strings_levelcal.py")

    # ------------------------------------------------------------------------------------------ takes
    def default_var(self, pitch: float) -> str | None:
        return None

    def sus_take(self, pitch: float, layer: str, var: str | None, exact: bool = False) -> Take | None:
        """The sustained take of a layer for a pitch: the nearest key (ties: the lower), of the wanted variant
        (the cello's bow direction, the viola's string) if it exists there."""
        c = [t for t in self.sus if t.layer == layer and abs(t.key - pitch) <= (0.01 if exact else self.zone_reach)]
        if var is not None and any(t.var == var for t in c):
            c = [t for t in c if t.var == var]
        if not c:
            return None
        return min(c, key=lambda t: (abs(t.key - pitch), t.key, t.var))

    def variants(self, pitch: float, layer: str, var: str | None) -> list[Take]:
        """The takes a re-bowed note cycles through (no take twice in a row)."""
        raise NotImplementedError

    def layer_names(self, kind: str = "sus") -> list[str]:
        return [n for n, _ in (self.sus_layers if kind == "sus" else self.stroke_layers)]

    @staticmethod
    def interp_pts(pts: tuple, x: float) -> float:
        a = np.asarray(pts, dtype=float)
        return float(np.interp(x, a[:, 0], a[:, 1]))

    # ------------------------------------------------------------------------------------------ planning
    @staticmethod
    def is_legato(e: NoteEvent) -> bool:
        return e.articulation == "legato" or bool(e.params.get("legato"))

    def plan(self, notes: list[NoteEvent]):
        """Lines (voices), the next note of each line, and the slur links."""
        N = len(notes)
        voice = [-1] * N
        last: list[int] = []                           # last note index of each line
        for q, e in enumerate(notes):
            free = [v for v, k in enumerate(last) if notes[k].end <= e.start + LEGATO_GAP]
            if free:
                v = min(free, key=lambda v: (abs(notes[last[v]].end - e.start) > LEGATO_GAP,
                                             abs(notes[last[v]].pitch - e.pitch), v))
                voice[q] = v
                last[v] = q
            else:
                voice[q] = len(last)
                last.append(q)
        prev = [-1] * N
        nxt = [-1] * N
        seen: dict[int, int] = {}
        for q in range(N):
            v = voice[q]
            if v in seen:
                prev[q] = seen[v]
                nxt[seen[v]] = q
            seen[v] = q
        lprev = [-1] * N
        for q, e in enumerate(notes):
            p = prev[q]
            if p >= 0 and self.is_legato(e) and abs(notes[p].end - e.start) < LEGATO_GAP \
                    and FAMILY[notes[p].articulation] == FAMILY[e.articulation] and FAMILY[e.articulation] in ("sus", "trem"):
                lprev[q] = p
        lnext = [-1] * N
        for q in range(N):
            if lprev[q] >= 0:
                lnext[lprev[q]] = q
        bowed = [FAMILY[e.articulation] != "pizz" for e in notes]
        over = [0.0] * N                               # seconds each bowed note shares with another line's
        for q, e in enumerate(notes):
            if not bowed[q]:
                continue
            for p in range(q + 1, N):
                f = notes[p]
                if f.start >= e.end:
                    break
                if bowed[p] and voice[p] != voice[q]:
                    ov = max(0.0, min(e.end, f.end) - f.start)
                    over[q] += ov
                    over[p] += ov
        double = [bowed[q] and over[q] >= 0.5 * notes[q].duration for q in range(N)]
        return voice, nxt, lprev, lnext, double

    # ------------------------------------------------------------------------------------------ render
    def render_notes(self, notes, n, rng):
        out = np.zeros(n, dtype=np.float64)
        self.used = []
        if not notes:
            return np.stack([out, out], axis=1)
        voice, nxt, lprev, lnext, double = self.plan(notes)
        draws = rng.random((len(notes), 12))
        if not self.humanize:
            draws = np.full_like(draws, 0.5)
        state = {"rr": {}, "seed": int(rng.integers(0, 2 ** 31 - 1))}
        for q, e in enumerate(notes):
            fam = FAMILY[e.articulation]
            if fam == "stroke":
                self._render_stroke(out, notes, q, draws[q], nxt, double[q], state)
            elif fam == "pizz":
                self._render_pizz(out, notes, q, draws[q], nxt, state)
            elif lprev[q] < 0:
                chain = [q]
                while lnext[chain[-1]] >= 0:
                    chain.append(lnext[chain[-1]])
                self._render_chain(out, notes, chain, draws, nxt, double, state)
        return np.stack([out, out], axis=1)

    @staticmethod
    def dyn(e: NoteEvent, t_rel) -> np.ndarray:
        t_rel = np.asarray(t_rel, dtype=float)
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            ex = np.interp(np.clip(t_rel, 0.0, e.duration), pts[:, 0], pts[:, 1])
        else:
            ex = np.ones_like(t_rel)
        return np.clip(float(e.velocity) / 127.0 * ex, 0.0, 1.0)

    def norm_var(self, e: NoteEvent) -> str | None:
        """The variant a note asks for (the viola: params.string); None = the engine chooses."""
        return None

    def string_ok(self, pitch: float, s) -> bool:
        return True

    def follow(self, pitch: float, layer: str, prev: "Take", var: str | None) -> "Take":
        """The take of a slurred note or of a change of layer inside a note."""
        raise NotImplementedError

    def problems(self, notes):
        out = super().problems(notes)
        for e in notes:
            s = self.norm_var(e)
            if s is not None and e.articulation in self.ranges and FAMILY[e.articulation] != "pizz":
                if not self.string_ok(e.pitch, s):
                    out.append(f"{self.id}: pitch {e.pitch} is not on string {e.params.get('string')!r} at t={e.start:.2f}")
        return out

    # ---- level calibration ------------------------------------------------------------------------
    def resid(self, table: str, take: Take, pitch: float, d) -> np.ndarray:
        """Measured correction (dB) that puts this take, at this pitch and dynamic, on the loudness law."""
        d = np.asarray(d, dtype=float)
        if not self.cal:
            return np.zeros_like(d)
        row = self._lc.get(table, {}).get(str(int(round(pitch))), {}).get(take.name)
        if row is None:
            return np.zeros_like(d)
        return np.interp(d, row[0], row[1])

    # ---- colour -----------------------------------------------------------------------------------
    def _layer_h(self, take: Take) -> np.ndarray:
        """Harmonic levels (dB, power-normalised) that stand for the take's layer at its key: its own for a
        sustained take, the mean over the round robins for a stroke."""
        key = ("h", take.kind, take.key, take.layer, take.var if take.kind == "sus" else "")
        if key not in self._hc:
            pool = [take] if take.kind == "sus" else [t for t in self.stac if t.key == take.key and t.layer == take.layer]
            hs = []
            for t in pool:
                h = np.asarray(t.h, dtype=float)
                hs.append(np.where(h > -130, h - 10 * np.log10(np.sum(10 ** (h / 10))), -140.0))
            self._hc[key] = np.mean(hs, axis=0)
        return self._hc[key]

    def target_h(self, kind: str, pitch: float, layer: str, var: str | None) -> np.ndarray:
        """The harmonic levels a note of this pitch, layer and variant is to have (see the two instruments)."""
        raise NotImplementedError

    @staticmethod
    def lim_gains(a: np.ndarray, t: np.ndarray) -> np.ndarray:
        """Gain (dB per harmonic) that takes levels a to the target t: lifts of at most 10 dB and none where the
        harmonic is hardly there (under -62 dB of the take: it would lift noise), cuts of at most 15 dB."""
        ok = (a > -130) & (t > -130)
        lift = np.minimum(np.maximum(t - a, 0.0), np.where(a < -62.0, 0.0, 10.0))
        return np.where(ok, lift - np.minimum(np.maximum(a - t, 0.0), 15.0), 0.0)

    @staticmethod
    def pair_gains(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        """Gain (dB per harmonic) for a take with harmonic levels a so that it meets a take with levels b: each
        goes half the way, within the limits of lim_gains; what one take cannot be lifted, the other is cut.
        Called from both sides, the two results put both takes on the same levels."""
        ok = (a > -130) & (b > -130)
        diff = b - a
        lift_a = np.minimum(np.maximum(diff, 0.0) / 2, np.where(a < -62.0, 0.0, 10.0))      # a rises
        lift_b = np.minimum(np.maximum(-diff, 0.0) / 2, np.where(b < -62.0, 0.0, 10.0))     # b rises (a is cut)
        cut_a = np.minimum(np.maximum(-diff, 0.0) - lift_b, 15.0)
        return np.where(ok, lift_a - cut_a, 0.0)

    @staticmethod
    def gain_kernel(c: np.ndarray, f0: float) -> np.ndarray | None:
        """Zero-phase FIR with a gain of c[k-1] dB in a narrow band around harmonic k of f0 (Gaussian in dB,
        sigma 0.08 f0, at least 12 Hz) and 0 dB between the harmonics; above the last harmonic the mean of the
        last six continues as one broad gain. None if c is nothing."""
        if float(np.max(np.abs(c))) < 0.05:
            return None
        sig = float(np.clip(0.08 * f0, 12.0, 0.2 * f0))
        nf = 32768
        fq = np.fft.rfftfreq(nf, 1 / SR)
        db = np.zeros_like(fq)
        last = min(len(c), int(0.45 * SR / f0))
        for k in range(1, last + 1):
            if c[k - 1] != 0.0:
                sel = np.abs(fq - k * f0) < 4 * sig
                db[sel] += c[k - 1] * np.exp(-0.5 * ((fq[sel] - k * f0) / sig) ** 2)
        if last >= 8:
            db += float(np.mean(c[last - 6: last])) * smoothstep((fq - (last + 0.5) * f0) / f0)
        n = 8191 if f0 < 100 else 4095 if f0 < 200 else 2047 if f0 < 400 else 1023
        return np.roll(np.fft.irfft(10 ** (db / 20), nf), n // 2)[:n] * np.hanning(n)

    def colour_gains(self, take: Take, pitch: float) -> tuple[np.ndarray, dict]:
        """(c1, {up: c2}) in dB per harmonic for a take played at `pitch`:
        c1 puts the take on the levels its pitch is to have (target_h: a cello take that is moved to another
        semitone goes a third or two thirds of the way to the next recorded key, so the colour moves evenly from
        key to key instead of jumping every minor third; a viola take borrowed from the next semitone takes the
        colour of the played note's own take);
        c2 moves it on to the levels it shares with the neighbouring recorded dynamic at their boundary."""
        key = ("g", take.name, round(pitch, 2))
        if key not in self._hc:
            var = take.var if take.kind == "sus" else None
            own = self._layer_h(take)
            tgt = self.target_h(take.kind, pitch, take.layer, var)
            c1 = self.lim_gains(own, tgt)
            names = self.layer_names("sus" if take.kind == "sus" else "stroke")
            i = names.index(take.layer)
            c2 = {}
            for up in (True, False):
                j = i + (1 if up else -1)
                if 0 <= j < len(names):
                    c2[up] = self.pair_gains(np.where(own > -130, own + c1, own), self.target_h(take.kind, pitch, names[j], var))
            self._hc[key] = (c1, c2)
        return self._hc[key]

    def kernels(self, take: Take, pitch: float) -> tuple:
        """(k1, {up: k12}): the FIRs of colour_gains for this take at this pitch, in the take's own frequency
        frame (k12 = c1 + c2 in one filter)."""
        key = ("k", take.name, round(pitch, 2))
        if key not in self._ker:
            c1, c2 = self.colour_gains(take, pitch)
            f0 = D.hz(take.root)
            if len(self._ker) > 900:
                self._ker = {k: v for k, v in self._ker.items() if k == "body"}
            self._ker[key] = (self.gain_kernel(c1, f0), {up: self.gain_kernel(c1 + c, f0) for up, c in c2.items()})
        return self._ker[key]

    def read(self, src: np.ndarray, pos: np.ndarray, take: Take, d, pitch: float) -> np.ndarray:
        """The take read at positions `pos`, coloured for its pitch and for the dynamic d (one value per output
        sample, or one number): colour_gains, the second part by the amount the dynamic has left the take's own
        recorded dynamic towards a neighbouring one (0 at its own, 1 at the boundary and beyond). Done on the take
        itself, before it is resampled: its harmonics stand still there, so each has its own narrow band."""
        layers = self.sus_layers if take.kind == "sus" else self.stroke_layers
        lpos = [p for _, p in layers]
        i = [n for n, _ in layers].index(take.layer)
        d = np.asarray(d, dtype=float)
        k1, k12 = self.kernels(take, pitch)
        todo = []
        for up in (True, False):
            j = i + (1 if up else -1)
            if up not in k12 or k12[up] is None:
                continue
            b = 0.5 * (lpos[i] + lpos[j])
            amt = np.clip((d - lpos[i]) / (b - lpos[i]), 0.0, 1.0)
            if float(np.max(amt)) >= 1e-3:
                todo.append((k12[up], amt))
        if k1 is None and not todo:
            return D.vresample(src, pos)
        n = max([len(h) for h, _ in todo] + [len(k1) if k1 is not None else 0]) // 2
        a0 = max(0, int(pos[0]) - 64 - n)
        a1 = min(len(src), int(pos[-1]) + 66 + n)
        sl = np.asarray(src[a0:a1], dtype=np.float64)
        base = sl if k1 is None else D.apply_kernel(sl, k1)
        out = base.copy() if todo else base
        grid = np.arange(a0, a1, dtype=np.float64)
        for h, amt in todo:
            out += (D.apply_kernel(sl, h) - base) * (np.interp(grid, pos, amt) if amt.ndim else float(amt))
        return D.vresample(out, pos - a0)

    def body_kernel(self) -> np.ndarray | None:
        """What a vibrato does to the colour. A real vibrato sweeps every harmonic across the instrument's
        resonances, so each one's level follows the pitch with its own slope (measured on TinySOL: median 0.11 to
        0.12 dB per cent, signs and sizes scattered, no pattern that repeats from note to note). The takes carry
        no such movement any more, and resampling moves the resonances along with the pitch. This kernel puts it
        back: a fixed, jagged slope curve over frequency (smoothed noise on a 1/48-octave grid, 1/24 octave wide,
        scaled to the measured median, the same for every note of the instrument), as a zero-phase FIR whose
        output, times the vibrato's cents, is added to the note. No vibrato, no effect."""
        if "body" not in self._ker:
            if self.vib.body <= 0:
                self._ker["body"] = None
            else:
                rng = np.random.default_rng(C.crc("body", self.cal_id))
                oct_ = np.arange(0.0, 7.75, 1 / 48)                     # 60 Hz .. 12.9 kHz
                v = np.convolve(rng.standard_normal(len(oct_) + 16), np.exp(-0.5 * (np.arange(-8, 9) / 2.0) ** 2), mode="valid")
                v *= self.vib.body / np.median(np.abs(v))               # dB per cent
                nf = 16384
                fq = np.fft.rfftfreq(nf, 1 / SR)
                r = np.interp(np.log2(np.maximum(fq, 1.0) / 60.0), oct_, v, left=0.0, right=0.0)
                r *= smoothstep((fq - 70.0) / 60.0) * (1.0 - smoothstep((fq - 9000.0) / 3000.0))
                n = 4095
                self._ker["body"] = np.roll(np.fft.irfft(r * np.log(10) / 20, nf), n // 2)[:n] * np.hanning(n)
        return self._ker["body"]

    def shelf_fc(self, pitch: float) -> float:
        return float(np.clip(3.0 * D.hz(pitch), 600.0, 3000.0))

    # ---- sustained lines ----------------------------------------------------------------------------
    def _src(self, take: Take, need: int) -> np.ndarray:
        """The take, long enough for `need` samples: beyond its usable end it goes on with slices of its own
        steady part joined in phase (cached in 4 s steps)."""
        x = take.audio()
        hi = int(take.sus_end * SR)
        if need <= hi:
            return x
        bucket = int(np.ceil((need - hi) / (4.0 * SR)))
        key = (take.name, bucket)
        if key not in self._ext:
            lo = int(min(take.entry + 0.25, take.sus_end - 1.2) * SR)
            rng = np.random.default_rng(C.crc(take.name))
            if len(self._ext) > 48:
                self._ext.clear()
            self._ext[key] = D.extend_coherent(x, hi + bucket * 4 * SR + 2048, max(lo, 64), hi, SR / D.hz(take.key), rng)
        return self._ext[key]

    def _vibrato(self, notes, chain, tb: np.ndarray, state: dict) -> tuple[np.ndarray, np.ndarray]:
        """The line's vibrato at control rate: (cents, normalised wave in quadrature for level and colour)."""
        vb = self.vib
        fs = SR / CTRL
        nb = len(tb)
        head = notes[chain[0]]
        target = np.zeros(nb)
        rate = np.full(nb, self.interp_pts(vb.rate, 0.55))
        ref = np.ones(nb)
        for k, q in enumerate(chain):
            e = notes[q]
            sel = (tb >= e.start) if k + 1 == len(chain) else (tb >= e.start) & (tb < notes[chain[k + 1]].start)
            if k == 0:
                sel |= tb < e.start
            if not sel.any():
                continue
            amt = float(np.clip(float(e.params.get("vib", 0.0 if round(e.pitch) <= self.open_low else vb.amount)), 0.0, 1.5))
            d = self.dyn(e, tb[sel] - e.start)
            dep = self.interp_pts(vb.depth, e.pitch)
            dur_f = float(smoothstep((e.duration - 0.15) / 0.6))
            tin = np.maximum(tb[sel] - e.start, 0.0)
            grow = 0.8 + 0.2 * smoothstep(tin / 1.5) + 0.1 * smoothstep((tin - 1.5) / 2.5)
            a = np.asarray(vb.dyn, dtype=float)
            target[sel] = amt * dep * np.interp(d, a[:, 0], a[:, 1]) * dur_f * grow
            ref[sel] = dep
            r = np.asarray(vb.rate, dtype=float)
            rate[sel] = float(e.params["vib_rate"]) if "vib_rate" in e.params else np.interp(d, r[:, 0], r[:, 1])
        a = np.exp(-1.0 / (0.12 * fs))
        target = signal.lfilter([1 - a], [1, -a], target, zi=[target[0] * a])[0]
        delay = vb.delay + float(head.params.get("vib_delay", 0.0))
        bloom = vb.floor + (1.0 - vb.floor) * smoothstep((tb - head.start - delay) / vb.ramp)
        # two lines that start together are one hand: they share the oscillation
        rng = np.random.default_rng([state["seed"], int(round(head.start * 1000)), 77])
        depth = target * bloom * (1.0 + 0.12 * D.smooth_noise(nb, 0.7, fs, rng) * self.humanize)
        ph = 2 * np.pi * (rng.random() + np.cumsum(rate * (1.0 + 0.05 * D.smooth_noise(nb, 0.5, fs, rng) * self.humanize)) / fs)
        return depth * np.sin(ph), np.where(ref > 0, depth / ref, 0.0) * np.cos(ph)

    def _layer_runs(self, d: np.ndarray, forced: str | None) -> list[tuple[int, int, str]]:
        """Runs (first block, last block + 1, layer) of a note's dynamic curve: the layer whose position is
        nearest, changing only once the dynamic is `hyst` past the boundary, and no run shorter than 0.2 s."""
        names = self.layer_names()
        if forced is not None or len(d) == 0:
            return [(0, len(d), forced or names[0])]
        pos = np.array([p for _, p in self.sus_layers])
        bounds = 0.5 * (pos[:-1] + pos[1:])
        if float(np.ptp(d)) < 1e-9:                     # a steady dynamic: one take
            return [(0, len(d), names[int(np.searchsorted(bounds, d[0]))])]
        cur = int(np.searchsorted(bounds, d[0]))
        idx = np.empty(len(d), dtype=int)
        for i, v in enumerate(d):
            while cur < len(bounds) and v > bounds[cur] + self.hyst:
                cur += 1
            while cur > 0 and v < bounds[cur - 1] - self.hyst:
                cur -= 1
            idx[i] = cur
        runs = []
        a = 0
        for i in range(1, len(d) + 1):
            if i == len(d) or idx[i] != idx[a]:
                runs.append([a, i, int(idx[a])])
                a = i
        min_blocks = int(0.2 * SR / CTRL)
        k = 0
        while k < len(runs) and len(runs) > 1:          # merge runs that are too short into their neighbour
            if runs[k][1] - runs[k][0] < min_blocks:
                if k + 1 < len(runs):
                    runs[k + 1][0] = runs[k][0]
                else:
                    runs[k - 1][1] = runs[k][1]
                runs.pop(k)
                if 0 < k < len(runs) and runs[k - 1][2] == runs[k][2]:
                    runs[k - 1][1] = runs[k][1]
                    runs.pop(k)
                k = max(0, k - 1)
            else:
                k += 1
        return [(a, b, names[i]) for a, b, i in runs]

    def _slur(self, a: NoteEvent, b: NoteEvent) -> dict:
        """How a slurred note is joined to the one before."""
        iv = float(b.pitch - a.pitch)
        porta = float(np.clip(float(b.params.get("portamento", 0.0)), 0.0, 1.0))
        short = min(a.duration, b.duration)
        if porta > 0 and iv != 0:
            g = min(0.06 + 0.24 * porta, 0.8 * short)
            return {"glide": g, "w": min(g, 0.08), "coherent": True, "iv": iv, "scoop": 0.0}
        if abs(iv) <= 3.5:
            w = min(0.045, 0.6 * short)
            return {"glide": w, "w": w, "coherent": True, "iv": iv, "scoop": 0.0}
        df = abs(D.hz(b.pitch) - D.hz(a.pitch))
        w = float(np.clip(1.0 / max(df, 1.0), 0.02, 0.05))
        return {"glide": 0.0, "w": min(w, 0.6 * short), "coherent": False, "iv": iv,
                "scoop": -np.sign(iv) * min(abs(iv) * 12.0, 30.0)}

    def _release(self, notes, q: int, nxt) -> float:
        e = notes[q]
        t20 = self.interp_pts(self.rel_t20, e.pitch)
        rel = float(np.clip(float(e.params.get("release", 3.0 * t20)), 0.03, self.tail - 0.2))
        k = nxt[q]
        if k >= 0 and FAMILY[notes[k].articulation] != "pizz":
            gap = notes[k].start - e.end
            if gap < rel:                       # the bow goes on: the old note ends under the new one
                rel = float(np.clip(gap + 0.09, 0.05, rel))
        return rel

    def _render_chain(self, out, notes, chain, draws, nxt, double, state) -> None:
        head, last = notes[chain[0]], notes[chain[-1]]
        fam = FAMILY[head.articulation]
        rel = self._release(notes, chain[-1], nxt)
        t0, t1 = head.start, last.end + rel
        fs = SR / CTRL
        tb = t0 - 0.1 + np.arange(int(np.ceil((t1 - t0 + 0.2) * fs)) + 2) / fs
        vcents, vmod = self._vibrato(notes, chain, tb, state)
        grid = self._trem_grid(head, t0, last.end, state) if fam == "trem" else None
        # ---- the segments: one per note, more where a note's dynamic changes layer
        segs: list[Seg] = []
        rr_key = ("sus", round(float(head.pitch), 2))
        rr_k = state["rr"].get(rr_key, int(draws[chain[0]][5] * 2) if (self.humanize and self.rr_random_start) else 0)
        state["rr"][rr_key] = rr_k + 1
        for k, q in enumerate(chain):
            e = notes[q]
            t_end = notes[chain[k + 1]].start if k + 1 < len(chain) else t1
            nblk = max(1, int(np.ceil((t_end - e.start) * fs)))
            tt = e.start + np.arange(nblk) / fs
            forced = e.params.get("_take")
            runs = self._layer_runs(self.dyn(e, tt - e.start), self._by_name[forced].layer if forced else None)
            v = self.norm_var(e)
            for j, (a, b, layer) in enumerate(runs):
                if forced:
                    take = self._by_name[forced]
                elif j == 0 and k == 0:
                    vs = self.variants(e.pitch, layer, v)
                    take = vs[rr_k % len(vs)]
                elif j == 0:
                    take = self.follow(e.pitch, layer, segs[-1].take, v)
                else:                                 # the same key and variant, the next recorded dynamic
                    pt = segs[-1].take
                    c = [t for t in self.sus if t.key == pt.key and t.var == pt.var and t.layer == layer]
                    take = c[0] if c else self.follow(e.pitch, layer, pt, v)
                t_a = e.start + a / fs
                seg = Seg(q, take, t_a, e.start + b / fs if j + 1 < len(runs) else t_end,
                          "attack" if (k == 0 and j == 0) else ("slur" if j == 0 else "switch"))
                if seg.kin == "slur":
                    seg.extra = self._slur(notes[chain[k - 1]], e)
                    seg.w_in, seg.coherent = seg.extra["w"], seg.extra["coherent"]
                elif seg.kin == "switch":
                    seg.w_in = 0.08
                segs.append(seg)
        segs[-1].t_b = t1
        # ---- render
        prev_y, prev_t0 = None, 0.0
        for i, sg in enumerate(segs):
            e = notes[sg.q]
            nx = segs[i + 1] if i + 1 < len(segs) else None
            s_t0 = sg.t_a - sg.w_in / 2
            s_t1 = (nx.t_a + nx.w_in / 2) if nx else t1
            n_seg = int(round((s_t1 - s_t0) * SR))
            if n_seg <= 8:
                continue
            ts = s_t0 + np.arange(n_seg) / SR
            dr = draws[sg.q]
            # pitch curve: the note, slides at its two ends, vibrato, a little wander
            p = np.full(n_seg, float(e.pitch))
            if sg.kin == "slur":
                x = sg.extra
                if x["glide"] > 0:
                    p -= x["iv"] * (1.0 - raised((ts - (sg.t_a - x["glide"] / 2)) / x["glide"]))
                elif x["scoop"]:
                    p += x["scoop"] / 100.0 * np.exp(-np.maximum(ts - s_t0, 0.0) / 0.02)
            if nx is not None and nx.kin == "slur" and nx.extra["glide"] > 0:
                x = nx.extra
                p += x["iv"] * raised((ts - (nx.t_a - x["glide"] / 2)) / x["glide"])
            cents = np.interp(ts, tb, vcents) + float(e.params.get("detune", 0.0)) + (dr[2] - 0.5) * 3.0 * self.humanize
            p += cents / 100.0
            step = 2.0 ** ((p - sg.take.key) / 12.0)
            fast = (sg.kin == "attack" and (e.duration < 0.6 or fam == "trem") and "attack" not in e.params
                    and self.speak)                      # a short note and a tremolo speak at once
            soft = float(e.params.get("attack", 0.0)) if sg.kin == "attack" else 0.0
            if sg.kin == "attack":
                start = (sg.take.t_s if fast else 0.0) if soft <= 0 else sg.take.entry
            else:
                start = sg.take.entry + dr[4] * 0.25
            pos = D.positions(step, start * SR)
            src = self._src(sg.take, int(pos[-1]) + 4096)
            ic = int(round(sg.w_in / 2 * SR))
            if sg.kin != "attack" and sg.coherent and prev_y is not None:
                pos = pos + self._align(src, pos, ic, prev_y, int(round((sg.t_a - prev_t0) * SR)), sg.take.key)
            d = self.dyn(e, ts - e.start)
            mod = np.interp(ts, tb, vmod)
            y = self.read(src, pos, sg.take, d, e.pitch)
            y = D.tilt(y, self.dyn_shelf * (d - D_REF) + self.vib.bright_db * mod, self.shelf_fc(e.pitch))
            vc = np.interp(ts, tb, vcents)
            if self.body_kernel() is not None and float(np.max(np.abs(vc))) > 0.3:
                y = y + D.apply_kernel(y, self.body_kernel()) * vc
            if fast:
                b = np.asarray(sg.take.boost, dtype=float)
                s = 1.0 if fam == "trem" else 1.0 - float(smoothstep((e.duration - 0.3) / 0.3))
                y = y * 10 ** (s * np.interp(ts - s_t0, b[:, 0], b[:, 1], right=0.0) / 20)
            g = (REFERENCE_LUFS + level_db(d) - sg.take.level + self.resid("sus", sg.take, e.pitch, d)
                 + self.vib.am_db * mod + (dr[3] - 0.5) * 0.6 * self.humanize
                 + (self.double_db if double[sg.q] else 0.0) + (self.trem_offset_db if fam == "trem" else 0.0))
            y = y * 10 ** (g / 20)
            prev_y, prev_t0 = y, s_t0                     # the next segment is aligned to this one
            env = np.ones(n_seg)
            if sg.kin == "attack":
                m = min(n_seg, max(8, int((soft if soft > 0 else 0.003) * SR)))
                env[:m] = raised((np.arange(m) + 0.5) / m)
            else:
                m = min(n_seg, int(sg.w_in * SR))
                u = (np.arange(m) + 0.5) / m
                env[:m] = raised(u) if sg.coherent else np.sin(0.5 * np.pi * u) ** 1.4
                if sg.kin == "slur" and abs(sg.extra["iv"]) < 0.01:      # the same pitch again under one bow
                    dip = 10 ** (-2.5 * np.exp(-0.5 * ((ts - sg.t_a) / 0.03) ** 2) / 20)
                    env *= dip
            if nx is not None:
                m = min(n_seg, int(nx.w_in * SR))
                u = (np.arange(m) + 0.5) / m
                env[n_seg - m:] *= (1.0 - raised(u)) if nx.coherent else np.cos(0.5 * np.pi * u) ** 1.4
                if nx.kin == "slur" and abs(nx.extra["iv"]) < 0.01:
                    env *= 10 ** (-2.5 * np.exp(-0.5 * ((ts - nx.t_a) / 0.03) ** 2) / 20)
            else:
                g_off = int(round((last.end - s_t0) * SR))
                if g_off < n_seg:
                    env[max(0, g_off):] *= D.release_shape(n_seg - max(0, g_off), 6.0)
            y = y * env
            if fam == "trem":
                y = self._tremolo(y, sg, e, ts, pos, d, g, env, mod, dr, grid)
            self.used.append((sg.q, fam, sg.take.layer, sg.take.name))
            a = int(round(s_t0 * SR))
            if a < 0:
                y, a = y[-a:], 0
            m = min(len(y), len(out) - a)
            if m > 0:
                out[a: a + m] += y[:m]

    def _align(self, src: np.ndarray, pos: np.ndarray, ic: int, prev_y: np.ndarray, c_prev: int, key: float) -> float:
        """Shift (input samples, within half a period either way) that puts this segment in phase with the one
        before at the centre of their crossfade."""
        period = SR / D.hz(key)
        W = int(np.clip(1.5 * period, 0.002 * SR, 0.012 * SR))
        if ic - W < 0 or ic + W > len(pos) or c_prev - W < 0 or c_prev + W > len(prev_y):
            return 0.0
        ref = prev_y[c_prev - W: c_prev + W]
        rn = np.linalg.norm(ref) + 1e-12
        win = pos[ic - W: ic + W]
        best, bs = -2.0, 0.0
        for s in np.arange(-0.5, 0.5, 1 / 24) * period:
            yw = D.vresample(src, win + s)
            c = float(np.dot(yw, ref) / (np.linalg.norm(yw) * rn + 1e-12))
            if c > best:
                best, bs = c, float(s)
        return bs

    # ---- tremolo ------------------------------------------------------------------------------------
    def _trem_grid(self, head: NoteEvent, t0: float, t1: float, state: dict) -> tuple:
        """The bow strokes of a tremolo line: (stroke boundaries s, level of each stroke dB). trem_rate strokes a
        second (params.rate), each +-9 % long, +-0.8 dB loud; two lines that start together share them (one bow)."""
        rate = float(np.clip(float(head.params.get("rate", self.trem_rate)), 6.0, 18.0))
        rng = np.random.default_rng([state["seed"], int(round(head.start * 1000)), 911])
        nst = int(np.ceil((t1 - t0) * rate * 1.1)) + 3
        gaps = (1.0 + rng.uniform(-0.09, 0.09, nst) * self.humanize) / rate
        edges = t0 + np.concatenate([[0.0], np.cumsum(gaps)])
        edges[0] -= 1.0                                 # nothing dips in front of the first stroke
        return edges, rng.uniform(-0.8, 0.8, nst + 1) * self.humanize, t1

    def _tremolo(self, y, sg: Seg, e, ts, pos, d, g, env, mod, dr, grid) -> np.ndarray:
        """Bow strokes: the segment is cut into the line's strokes; every other stroke comes from a second take
        (the other bow direction on the cello, a neighbouring recording on the viola), so two strokes in a row
        are never the same sound. Between strokes the level dips by 16 dB for about 14 ms."""
        edges, lev, t_stop = grid
        tt = np.minimum(ts, t_stop)                     # the bow stops with the note: the last stroke rings out
        idx = np.clip(np.searchsorted(edges, tt, side="right") - 1, 0, len(edges) - 2)
        par = idx % 2
        nxt_edge = edges[idx + 1]                       # a stroke the note ends in has no closing dip
        dist = np.minimum(ts - edges[idx], np.where(nxt_edge <= t_stop, nxt_edge - tt, 1.0))
        dip = 10 ** (-16.0 * (1.0 - smoothstep(dist / 0.007)) / 20)
        acc = 10 ** ((lev[idx] + np.where(par == 0, 0.4, -0.4)) / 20)
        other = self._trem_other(sg.take, e.pitch)
        if other is not None:
            ratio = 2.0 ** ((sg.take.key - other.key) / 12.0)
            step = np.diff(pos, append=pos[-1] + (pos[-1] - pos[-2])) * ratio
            start = (other.entry + 0.3 + dr[6] * 0.2) * SR
            src = self._src(other, int(start + step.sum()) + 8192)
            y2 = self.read(src, D.positions(step, start), other, d, e.pitch)
            y2 = D.tilt(y2, self.dyn_shelf * (d - D_REF) + self.vib.bright_db * mod, self.shelf_fc(e.pitch))
            g2 = g + sg.take.level - other.level + self.resid("sus", other, e.pitch, d) - self.resid("sus", sg.take, e.pitch, d)
            y = np.where(par == 0, y, y2 * 10 ** (g2 / 20) * env)
        return y * dip * acc

    def _trem_other(self, take: Take, pitch: float) -> Take | None:
        return None

    # ---- short strokes ------------------------------------------------------------------------------
    def stroke_takes(self, pitch: float, d0: float, e: NoteEvent) -> tuple[list[Take], str]:
        """(the takes a stroke of this pitch and dynamic cycles through, which table holds their levels)."""
        raise NotImplementedError

    def _render_stroke(self, out, notes, q, dr, nxt, double: bool, state) -> None:
        e = notes[q]
        d0 = float(self.dyn(e, np.zeros(1))[0])
        forced = e.params.get("_take")
        if forced:
            take = self._by_name[forced]
        else:
            pool, _ = self.stroke_takes(e.pitch, d0, e)
            key = ("stroke", round(float(e.pitch)), pool[0].layer)
            k = state["rr"].get(key, int(dr[5] * len(pool)) if self.humanize else 0)
            state["rr"][key] = k + 1
            take = pool[k % len(pool)]
        self.used.append((q, "stroke", take.layer, take.name))
        src = take.audio()
        t_s = take.t_s if self.speak else (0.0 if take.kind == "stac" else 0.002)
        natural = (take.t_leave - t_s) if take.kind == "stac" else self.stroke_max
        body = float(np.clip(float(e.params.get("hold", e.duration)), 0.06, natural))
        ring = self.interp_pts(self.stroke_ring, e.pitch)
        cents = float(e.params.get("detune", 0.0)) + (dr[2] - 0.5) * 3.0 * self.humanize
        step = 2.0 ** ((e.pitch - take.root + cents / 100.0) / 12.0)
        whole = take.kind == "stac" and body >= natural - 1e-3          # the take's own ending
        avail = int((len(src) - t_s * SR) / step) - 64
        n = avail if whole else min(avail if take.kind == "stac" else 10 ** 9, int((body + 3.0 * ring) * SR))
        k = nxt[q]
        cut = None
        if k >= 0 and FAMILY[notes[k].articulation] != "pizz" and notes[k].start < e.start + n / SR:
            cut = max(int(0.05 * SR), int((notes[k].start - e.start + 0.03) * SR))     # the bow goes on
            n = min(n, cut)
        if n <= 64:
            return
        y = self.read(src, t_s * SR + np.arange(n) * step, take, d0, e.pitch)
        t = np.arange(n) / SR
        if self.speak:
            b = np.asarray(take.boost, dtype=float)
            y = y * 10 ** (np.interp(t * step, b[:, 0], b[:, 1], right=0.0) / 20)
        y = D.tilt(y, self.dyn_shelf * (d0 - D_REF), self.shelf_fc(e.pitch))
        g = (REFERENCE_LUFS + self.stroke_offset_db + float(level_db(d0)) - take.level
             + float(self.resid("stroke", take, e.pitch, d0)) + (dr[3] - 0.5) * 0.8 * self.humanize
             + (self.double_db if double else 0.0))
        env = np.ones(n)
        m = min(n, int(0.003 * SR))
        env[:m] = raised((np.arange(m) + 0.5) / m)
        if not whole:
            tr = t - body
            env *= np.where(tr > 0, 10 ** (-20.0 * np.maximum(tr, 0.0) / ring / 20), 1.0)
        f = min(n // 2, int((0.03 if cut else 0.02) * SR))
        env[n - f:] *= raised((np.arange(f) + 0.5) / f)[::-1]
        y = y * env * 10 ** (g / 20)
        a = int(round(e.start * SR))
        m = min(n, len(out) - a)
        if m > 0:
            out[a: a + m] += y[:m]

    # ---- plucks ---------------------------------------------------------------------------------------
    def pizz_takes(self, pitch: float) -> list[Take]:
        keys = sorted({t.key for t in self.pizz}, key=lambda k: (abs(k - pitch), k))
        return sorted([t for t in self.pizz if t.key == keys[0]], key=lambda t: t.rr)

    def takes_at(self, table: str, pitch: int) -> list[Take]:
        """Every take that can sound at this pitch (what the level tables must hold)."""
        raise NotImplementedError

    def pizz_level(self, d0: float) -> float:
        """The loudness law of a pluck: the bowed law up to the reference, a flatter top above it."""
        return float(level_db(min(d0, D_REF))) + self.pizz_top * max(0.0, d0 - D_REF)

    def _render_pizz(self, out, notes, q, dr, nxt, state) -> None:
        e = notes[q]
        d0 = float(self.dyn(e, np.zeros(1))[0])
        forced = e.params.get("_take")
        if forced:
            take = self._by_name[forced]
        else:
            pool = self.pizz_takes(e.pitch)
            key = ("pizz", round(float(e.pitch)))
            k = state["rr"].get(key, int(dr[5] * len(pool)) if self.humanize else 0)
            state["rr"][key] = k + 1
            take = pool[k % len(pool)]
        self.used.append((q, "pizz", take.layer, take.name))
        src = take.audio()
        cents = float(e.params.get("detune", 0.0)) + (dr[2] - 0.5) * 3.0 * self.humanize
        step = 2.0 ** ((e.pitch - take.root + cents / 100.0) / 12.0)
        n = int(len(src) / step) - 64
        hold = e.duration + float(np.clip(float(e.params.get("ring", self.pizz_ring)), 0.05, self.tail - 0.45))
        fade = 0.4
        if n > int((hold + fade) * SR):
            n = int((hold + fade) * SR)
        else:
            fade = 0.03
        k = nxt[q]
        if k >= 0 and FAMILY[notes[k].articulation] == "pizz" and abs(notes[k].pitch - e.pitch) < 0.5 \
                and notes[k].start < e.start + n / SR:                    # the same string is plucked again
            n = max(int(0.03 * SR), int((notes[k].start - e.start + 0.015) * SR))
            fade = 0.015
        if n <= 64:
            return
        y = D.vresample(src, np.arange(n) * step)
        y = D.tilt(y, self.pizz_tilt * (d0 - D_REF), float(np.clip(2.0 * D.hz(e.pitch), 400.0, 3000.0)))
        g = (REFERENCE_LUFS + self.pizz_offset_db + self.pizz_level(d0) - take.level
             + float(self.resid("pizz", take, e.pitch, d0)) + (dr[3] - 0.5) * 0.8 * self.humanize)
        f = min(n // 2, int(fade * SR))
        y[n - f:] *= D.release_shape(f, 4.0) if fade > 0.1 else raised((np.arange(f) + 0.5) / f)[::-1]
        a = int(round(e.start * SR))
        m = min(n, len(out) - a)
        if m > 0:
            out[a: a + m] += (y * 10 ** (g / 20))[:m]
