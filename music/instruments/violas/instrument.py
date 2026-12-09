"""violas: the viola section (VSCO 2 CE ensemble samples, calibrated), see README.md.

Articulations: sustain, legato, staccato (spiccato), pizzicato, tremolo, marcato.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy import signal

HERE = Path(__file__).resolve().parent
for _p in (str(HERE.parents[1]), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import SR  # noqa: E402
from core.dsp import biquad, mix_into, raised_cosine, release_curve  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.paths import library  # noqa: E402
from core.sampler import CTRL, ArtSpec, Sampler, Zone  # noqa: E402
from core.samples import load_sample  # noqa: E402

import violas_calib  # noqa: E402
from violas_engine import level_source, position_track, read_at, sustain_source  # noqa: E402

LAYER_POS = {"v1": 0.40, "v2": 0.85}       # where the two recorded dynamics sit on the 0..1 dynamic axis
# onset accent kept by the levelled sustained sources (dB over the steady level): a firm bow start for the
# loud layers, none for the soft ones (they start softly anyway)
ACCENT_MAX = {("sustain", "v1"): 1.5, ("sustain", "v2"): 2.5, ("tremolo", "v1"): 1.5, ("tremolo", "v2"): 3.0}
# soft takes swell in over 0.5-1.2 s; they are started 0.1 s before their speak point (fade-in 0.06 s) and their
# rise is reshaped to this time constant (s). The loud takes speak in 0.05-0.15 s as recorded.
ATTACK_TAU = {("sustain", "v1"): 0.15, ("tremolo", "v1"): 0.12}
_SOURCES: dict = {}


def _source(z: "VZone") -> np.ndarray:
    """The recording a zone plays: one-shots as recorded; sustained zones levelled (violas_engine.level_source)
    and tone-matched (a 1.2 kHz shelf of z.tilt_db, loudness-compensated on the body)."""
    if z.loop_b <= 0:
        return load_sample(z.path)
    ck = (z.key, round(z.tilt_db, 3), z.attack_tau, z.accent_max_db, z.speak_t)
    if ck not in _SOURCES:
        x = level_source(load_sample(z.path), z.steady_t, z.sus_end, z.accent_max_db,
                         speak_t=z.speak_t, attack_tau=z.attack_tau)
        if abs(z.tilt_db) > 0.05:
            from core.analysis import lufs_integrated
            y = signal.sosfilt(biquad("highshelf", 1200.0, 0.6, z.tilt_db), x.astype(np.float64), axis=0)
            body = slice(int(1.0 * SR), int(min(5.0, z.sus_end) * SR))
            comp = lufs_integrated(x[body]) - lufs_integrated(y[body])
            x = (y * 10 ** (comp / 20.0)).astype(np.float32)
        _SOURCES[ck] = x
    return _SOURCES[ck]


def tone_corrections(cal_zones: list[dict], amount: float = 0.75, layer_gap_db: float = 2.0,
                     limit_db: float = 6.0) -> dict[str, float]:
    """Per sustained sample: the shelf gain (dB) that moves its brightness `amount` of the way onto a straight
    trend across the keyboard (fitted per articulation and layer), with the soft layer's trend held at least
    `layer_gap_db` darker than the loud layer's. Neighbouring samples then no longer jump in tone (up to 8-12 dB
    of HF tilt between adjacent semitones in the raw library) and pp is always darker than ff at the same pitch."""
    out: dict[str, float] = {}
    for art in violas_calib.SUSTAINED:
        trend = {}
        for lay in ("v1", "v2"):
            zs = [z for z in cal_zones if z["art"] == art and z["layer"] == lay]
            k = np.polyfit([z["sfz_root"] for z in zs], [z["hf_tilt_db"] for z in zs], 1)
            trend[lay] = (zs, k)
        for lay in ("v1", "v2"):
            zs, k = trend[lay]
            for z in zs:
                tgt = float(np.polyval(k, z["sfz_root"]))
                if lay == "v1":
                    tgt = min(tgt, float(np.polyval(trend["v2"][1], z["sfz_root"])) - layer_gap_db)
                out[z["file"]] = float(np.clip(amount * (tgt - z["hf_tilt_db"]), -limit_db, limit_db))
    return out


@dataclass
class VZone(Zone):
    steady_t: float = 0.3       # s into the file where the envelope first comes within 2 dB of steady
    loop_a: float = 1.5         # steady region used to extend long notes (s)
    loop_b: float = 0.0         # end of the usable sustain (bow end - 0.6 s); 0 = one-shot
    sus_end: float = 0.0        # where the recorded bow stops (s)
    legato_t: float = 0.3       # legato entry point: after the onset accent has settled (s)
    accent_max_db: float = 3.0  # onset accent allowed above the steady level (levelled source)
    end: float = 0.0            # one-shots: where the usable stroke ends (s; stray transients cut off)
    speak_t: float = 0.0        # sustained: first moment within 9 dB of the steady level (s)
    attack_tau: float | None = None   # soft sustained takes: reshaped rise time constant (s)
    fade_in: float = 0.0        # fade at a note start (s), on top of the articulation's attack
    tilt_db: float = 0.0        # sustained: tone-matching shelf gain at 1.2 kHz (tone_corrections)
    sfz_root: int = 60          # the key the library maps the sample to (groups round robins)
    key: str = ""


@dataclass
class VArt(ArtSpec):
    bowed: bool = True                  # held for the note's duration (else one-shot)
    gamma: float = 1.7                  # level = 20*gamma*log10(d) dB: velocity/expression -> loudness
    pseudo_rr: bool = False             # also use the second-nearest sample root (<= 3 semitones) as a round robin
    level_jitter_db: float = 0.0        # deterministic per-note level variation (+-)
    detune_jitter: float = 0.0          # deterministic per-note detune (+- cents)
    legato_release: float = 0.12        # release of a note that slurs into the next one
    glide_frac: float = 0.3             # legato portamento: start this fraction of the interval away ...
    glide_max: float = 1.5              # ... at most this many semitones ...
    glide_time: float = 0.09            # ... and arrive after this many seconds
    dark_below: float = 0.40            # dynamic below which the tone darkens progressively (pp: less bow, fewer highs)
    bright_above: float = 0.80          # dynamic above which the tone gains bite (ff: more bow pressure)
    accent: bool = False                # marcato: spiccato head layered over the sustain
    tone: str = "bow"                   # which dark/bright filter pair (TONE_FILTERS)


def _sos(*rows):
    return np.concatenate(rows, axis=0)


# dynamic tone filters (dark = softest, bright = loudest), mixed in by the dynamic. Bowed: pp loses the highs
# above ~1.3 kHz, ff gains 2-4 kHz bite. Plucked: a soft pluck (flesh of the finger) has fewer harmonics from
# the 2nd up, a hard pluck snaps: the tilt starts lower.
TONE_FILTERS = {
    "bow": (_sos(biquad("highshelf", 1300.0, 0.6, -9.0), biquad("lowpass", 5500.0, 0.6)),
            _sos(biquad("peak", 2800.0, 0.8, 3.0), biquad("highshelf", 6500.0, 0.7, 2.0))),
    "pluck": (_sos(biquad("highshelf", 550.0, 0.6, -9.0), biquad("lowpass", 3500.0, 0.6)),
              _sos(biquad("highshelf", 1200.0, 0.6, 3.5))),
}


class Violas(Sampler):
    id = "violas"
    name = "Viola section"
    family = "strings"
    ranges = {"sustain": (48, 88), "legato": (48, 88), "marcato": (48, 88), "tremolo": (48, 88),
              "staccato": (48, 88), "pizzicato": (48, 86)}
    max_polyphony = 3
    tail = 2.0

    def __init__(self, **options):
        super().__init__(**options)
        cal = violas_calib.load()
        lib = library(cal["library"])
        zones: dict[str, list[VZone]] = {"sustain": [], "tremolo": [], "staccato": [], "pizzicato": []}
        tones = tone_corrections(cal["zones"]) if self.options.get("tone_match", True) else {}
        for z in cal["zones"]:
            if z.get("exclude"):
                continue
            kw = {"end": z.get("end", 0.0)}
            if z["art"] in violas_calib.SUSTAINED:
                tau = ATTACK_TAU.get((z["art"], z["layer"]))
                kw = {"steady_t": z["steady_t"], "loop_a": z["loop_a"], "loop_b": z["loop_b"],
                      "sus_end": z["sus_end"], "legato_t": z["legato_t"], "speak_t": z["speak_t"],
                      "accent_max_db": ACCENT_MAX[(z["art"], z["layer"])], "attack_tau": tau,
                      "tilt_db": tones.get(z["file"], 0.0)}
                if tau:
                    kw["fade_in"] = 0.06
                z = dict(z, onset=z["play_start"])
            zones[z["art"]].append(VZone(path=lib / z["file"], root=z["sfz_root"] + z["cents"] / 100.0,
                                         lokey=z["lokey"], hikey=z["hikey"], layer=LAYER_POS[z["layer"]],
                                         gain_db=z["gain_db"], rr=z["rr"], start=z["onset"], key=z["file"],
                                         sfz_root=z["sfz_root"], **kw))
        self.tone_corrections = tones
        sus = VArt(zones=zones["sustain"], attack=0.004, release=0.45, release_shape=4.0, legato_attack=0.06,
                   legato_overlap=0.06, legato_release=0.18, gain_db=3.1)
        self.arts = {
            "sustain": sus,
            "legato": sus,
            "marcato": VArt(zones=zones["sustain"], attack=0.003, release=0.40, release_shape=4.0, accent=True,
                            legato_attack=0.10, gain_db=2.0),
            "tremolo": VArt(zones=zones["tremolo"], attack=0.004, release=0.40, release_shape=4.0, gain_db=2.9),
            "staccato": VArt(zones=zones["staccato"], bowed=False, attack=0.0015, release=0.12, max_len=1.6,
                             gamma=1.5, pseudo_rr=True, level_jitter_db=0.3, detune_jitter=0.0, gain_db=2.0,
                             dark_below=0.85, xfade_layers=False),
            "pizzicato": VArt(zones=zones["pizzicato"], bowed=False, attack=0.0015, release=0.15, max_len=2.6,
                              gamma=1.5, pseudo_rr=True, level_jitter_db=0.3, detune_jitter=0.0, gain_db=-0.4,
                              dark_below=0.85, xfade_layers=False, tone="pluck"),
        }
        self._spic = self.arts["staccato"]

    # ---- levels ------------------------------------------------------------------------------------
    def dyn_gain_db(self, d, spec):
        return 20.0 * spec.gamma * np.log10(np.maximum(d, 0.02))

    # ---- zone choice ------------------------------------------------------------------------------
    def _variants(self, spec: VArt, pitch: float, layer: float) -> list[VZone]:
        """Zones of one layer that may play `pitch`, in round-robin order."""
        pool = [z for z in spec.zones if round(z.layer, 4) == layer]
        roots = sorted({z.sfz_root for z in pool}, key=lambda r: abs(r - pitch))
        cov = [z for z in pool if z.covers(pitch)]
        r1 = min({z.sfz_root for z in cov} or set(roots[:1]), key=lambda r: abs(r - pitch))
        use = [r1]
        if spec.pseudo_rr:
            r2 = [r for r in roots if r != r1 and abs(r - pitch) <= 3.0]
            if r2:
                use.append(r2[0])
        out = []
        for r in use:
            out += sorted([z for z in pool if z.sfz_root == r], key=lambda z: z.rr)
        return out

    def _rr_index(self, art: str, pitch: float, rng_u: float) -> int:
        """Round-robin position of this note: advances by one per note on the same (articulation, pitch),
        starting at a seed-dependent place. All layers of the note use the same position."""
        key = (art, round(pitch, 2))
        i = self._rr_counter.get(key, int(rng_u * 997))
        self._rr_counter[key] = i + 1
        return i

    def _pick(self, spec: VArt, pitch: float, layer: float, idx: int) -> VZone:
        vs = self._variants(spec, pitch, layer)
        return vs[idx % len(vs)]

    # ---- audio ------------------------------------------------------------------------------------
    def _play(self, z: VZone, pitch: float, n_out: int, skip: float, spec: VArt, cents: float,
              glide: float, seed: int) -> np.ndarray:
        x = _source(z)
        step = 2.0 ** ((pitch - z.root + cents / 100.0) / 12.0)
        start = (skip if skip > 0 else z.start) * SR       # skip: absolute entry point (legato / marcato body)
        fade = 0
        if not spec.bowed:      # one-shot: never longer than the usable recording; fade its last 60 ms
            end = min(len(x) - 1, int((z.end or len(x) / SR) * SR))
            n_nat = max(0, int((end - start) / step) - 1)
            if n_nat <= n_out:
                n_out, fade = n_nat, min(n_nat, int(0.06 * SR))
        pos, smax = position_track(n_out, start, step, glide, spec.glide_time)
        if spec.bowed and len(pos):
            need = int(pos[-1]) + 64
            x = sustain_source(x, (z.key, round(z.tilt_db, 3), z.attack_tau), z.loop_a, z.loop_b, need, seed)
        y = read_at(x, pos, smax)
        if z.fade_in > 0 and skip <= 0:
            k = min(len(y), int(z.fade_in * SR))
            y[:k] *= raised_cosine(k, True)[:, None].astype(np.float32)
        if fade:
            y[-fade:] *= raised_cosine(fade, False)[:, None].astype(np.float32)
        return y

    def _legato_links(self, notes: list[NoteEvent]) -> dict[int, int]:
        """note index -> index of the note it slurs from (the nearest pitch among notes ending within 40 ms)."""
        links: dict[int, int] = {}
        used: set[int] = set()
        for i, e in enumerate(notes):
            if not self.is_legato(e) or not self.arts[e.articulation].bowed or e.articulation == "tremolo":
                continue
            cands = [j for j, p in enumerate(notes) if j != i and j not in used and abs(p.end - e.start) < 0.04
                     and p.start < e.start and p.articulation in ("sustain", "legato", "marcato")]
            if cands:
                j = min(cands, key=lambda j: (abs(notes[j].pitch - e.pitch), -notes[j].end))
                links[i] = j
                used.add(j)
        return links

    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        self._rr_counter = {}
        links = self._legato_links(notes)
        followed = set(links.values())
        for i, e in enumerate(notes):
            u = rng.random(6)            # fixed number of draws per note: deterministic whatever the articulation
            s0 = int(round(e.start * SR))
            prev = notes[links[i]] if i in links else None
            buf = self._render_note(e, self.arts[e.articulation], prev, i in followed, n - s0, u)
            mix_into(out, buf, s0)
        return out

    def _dyn_curve(self, e: NoteEvent, spec: VArt, n_note: int) -> tuple[np.ndarray, np.ndarray]:
        nb = n_note // CTRL + 2
        tb = np.arange(nb) * CTRL / SR
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            ex = np.interp(np.minimum(tb, e.duration), pts[:, 0], pts[:, 1])
        else:
            ex = np.ones(nb)
        d = np.clip((float(e.velocity) / 127.0) ** spec.vel_curve * ex, 0.0, 1.0)
        return tb, d

    def _render_note(self, e: NoteEvent, spec: VArt, prev: NoteEvent | None, followed: bool, room: int,
                     u: np.ndarray) -> np.ndarray:
        connected = prev is not None
        if spec.bowed:
            gate = e.duration + (spec.legato_overlap if followed else 0.0)
            rel = spec.legato_release if followed else spec.release
        else:
            gate = max(0.05, min(spec.max_len, room / SR - spec.release))
            rel = spec.release
        n_note = min(int(np.ceil((gate + rel) * SR)), max(room, 1))
        gate_s = min(int(round(gate * SR)), n_note)
        tb, d = self._dyn_curve(e, spec, n_note)
        cents = float(e.params.get("detune", 0.0)) + spec.detune_jitter * (2 * u[0] - 1)
        level_db = self.dyn_gain_db(d, spec) + spec.gain_db + spec.level_jitter_db * (2 * u[1] - 1)
        zs = self.candidates(spec, e.pitch)
        levels = self.layers(zs)
        weights = self._weights(d, levels, spec, u[5])
        glide = 0.0
        if connected:
            # slow, singing notes slide (portamento); fast passage-work changes fingers cleanly
            pace = float(np.clip((min(prev.duration, e.duration) - 0.2) / 0.4, 0.3, 1.0))
            g = float(e.params.get("glide", 1.0)) * pace
            glide = float(np.clip(spec.glide_frac * g * (prev.pitch - e.pitch), -spec.glide_max, spec.glide_max))
        seed = int(u[3] * 2 ** 31)
        rr = self._rr_index(e.articulation, e.pitch, u[2])
        buf = np.zeros((n_note, 2), dtype=np.float64)
        for li, lv in enumerate(levels):
            w = weights[li]
            if w.max() < 1e-3:
                continue
            z = self._pick(spec, e.pitch, lv, rr)
            skip = z.legato_t if (connected or spec.accent) else 0.0     # marcato: the body enters under the head
            y = self._play(z, e.pitch, n_note, skip, spec, cents, glide, seed + li).astype(np.float64)
            g = w * 10.0 ** ((level_db + z.gain_db) / 20.0)
            gs = np.interp(np.arange(len(y)), tb * SR, g)
            buf[:len(y)] += y * gs[:, None]
        if spec.accent:
            buf += self._accent(e, d, tb, n_note, self._rr_index("marcato_head", e.pitch, u[4]))
        buf = self._timbre(buf, d, tb, spec)
        env = np.ones(n_note)
        a = max(1, int((spec.legato_attack if (connected or spec.accent) else spec.attack) * SR))
        a = min(a, n_note)
        env[:a] = raised_cosine(a, True)
        r = n_note - gate_s
        if r > 0:
            env[gate_s:] *= release_curve(r, spec.release_shape if not followed else 3.0)
        return buf * env[:, None]

    def _weights(self, d: np.ndarray, levels: list[float], spec: VArt, u: float) -> list[np.ndarray]:
        """Bowed notes crossfade the layers continuously (a crescendo morphs the tone). One-shots switch: two
        different plucks/strokes summed would flam and comb (and blur the pitch), so a stroke uses one take; the
        switch point between the layers is varied by +-0.08 per note so the timbre change is gradual on average."""
        if spec.xfade_layers or len(levels) < 2:
            return self._layer_weights(d, levels, True)
        split = 0.5 * (levels[0] + levels[1]) + 0.08 * (2.0 * u - 1.0)
        hi = float(d[0]) >= split
        return [np.zeros_like(d) + (1.0 if (j == 1) == hi else 0.0) for j in range(2)]

    def _accent(self, e, d, tb, n_note, rr: int) -> np.ndarray:
        """Marcato head: the spiccato stroke of the same dynamic, layered over the sustain's own attack."""
        spec = self._spic
        n_acc = min(n_note, int(0.6 * SR))
        zs = self.candidates(spec, e.pitch)
        levels = self.layers(zs)
        dd = np.full(len(tb), d[0])
        weights = self._weights(dd, levels, spec, 0.5)
        level_db = self.dyn_gain_db(d[0], spec) + spec.gain_db + self.marcato_head_db
        out = np.zeros((n_note, 2))
        for li, lv in enumerate(levels):
            if weights[li].max() < 1e-3:
                continue
            z = self._pick(spec, e.pitch, lv, rr)
            y = self._play(z, e.pitch, n_acc, 0.0, spec, 0.0, 0.0, 0).astype(np.float64)
            out[:len(y)] += y * (weights[li][0] * 10 ** ((level_db + z.gain_db) / 20.0))
        fade = int(0.25 * SR)
        k = min(fade, n_acc)
        out[n_acc - k:n_acc] *= raised_cosine(k, False)[:, None]
        out[n_acc:] = 0.0
        return out

    marcato_head_db = -2.5

    def _timbre(self, buf: np.ndarray, d: np.ndarray, tb: np.ndarray, spec: VArt) -> np.ndarray:
        """Dynamics change the tone beyond the two recorded layers: below `dark_below` the highs roll off
        (pp, less bow), above `bright_above` the 2-4 kHz bite rises (ff, more bow pressure)."""
        wd = np.clip((spec.dark_below - d) / spec.dark_below, 0.0, 1.0)
        wb = np.clip((d - spec.bright_above) / (1.0 - spec.bright_above), 0.0, 1.0)
        n = len(buf)
        out = buf
        if wd.max() > 1e-3:
            dark = signal.sosfilt(TONE_FILTERS[spec.tone][0], buf, axis=0)
            w = np.interp(np.arange(n), tb * SR, wd)[:, None]
            out = out + w * (dark - buf)
        if wb.max() > 1e-3:
            bright = signal.sosfilt(TONE_FILTERS[spec.tone][1], buf, axis=0)
            w = np.interp(np.arange(n), tb * SR, wb)[:, None]
            out = out + w * (bright - buf)
        return out


INSTRUMENTS = {"violas": lambda **kw: Violas(**kw)}
