"""Contrabass section ("basses") for the GRAVELUCK orchestra. See README.md.

Articulations  sustain, legato, tremolo, staccato (spiccato), pizzicato. Range E1 (28) .. C4 (60), 2 voices.
Params         nv: true      sustain/legato without vibrato (dark, still pedals; default: vibrato grows with
                             the dynamic, the softest layer is already non-vibrato)
               legato: true  same as articulation "legato"
Built on VSCO 2 CE "Solo Contrabass" (CC0), made into a section here: every note is played by up to three
"desks" (different recordings, delayed, detuned) that share the partials from the 4th up, while desk 0 alone
carries the fundamental and the body (mono, levelled). Calibration: basses_calib.py, basses_levels.py.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(HERE.parents[1]))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import numpy as np
from scipy import signal

from core import SR
from core.dsp import biquad, mix_into, pan_stereo, raised_cosine, release_curve, smooth_noise
from core.instrument import Instrument
from core.theory import midi_to_hz

from basses_engine import (CTRL, apply_zone_eq, extend_chain, flat_gain, layer_weights, load_zones, lr4,
                           partial_levels, prepared, smoothstep, tremolo_am, vr_resample)

LO, HI = 28, 60
ZONE_REF_LUFS = -20.0          # every recording is first normalised to this (2 s note / whole short file)

# kind: "sus" (bowed, extended when long), "short" (spiccato), "pluck" (pizzicato)
# tilt_db: brightness (> 450 Hz) change per unit of dynamic, 0 at d = 0.75 (velocity 96)
ARTS = {
    "sustain":   dict(kind="sus", layers=[("susnv", 1, 0.16), ("susvib", 1, 0.50), ("susvib", 3, 0.92)],
                      release=0.50, gain_db=7.6, dyn_db=26.0, tilt_db=22.0),
    "tremolo":   dict(kind="sus", layers=[("trem", 1, 0.30), ("trem", 2, 0.88)],
                      release=0.45, gain_db=7.5, dyn_db=24.0, tilt_db=22.0),
    "staccato":  dict(kind="short", layers=[("spic", 1, 0.35), ("spic", 3, 0.90)],
                      release=0.22, gain_db=6.1, dyn_db=22.0, tilt_db=8.0),
    "pizzicato": dict(kind="pluck", layers=[("pizz", 1, 0.35), ("pizz", 3, 0.90)],
                      release=0.40, gain_db=5.0, dyn_db=24.0, tilt_db=8.0),
}
# the body of the tremolo below ~20 f0: non-vibrato sustain recordings carrying the real tremolo's strokes
TREM_BODY = [("susnv", 1, 0.30), ("susnv", 3, 0.88)]
ARTS["legato"] = ARTS["sustain"]
NV_LAYERS = [("susnv", 1, 0.22), ("susnv", 3, 0.90)]
FALLBACK = {"susvib": "susnv"}            # E1 (28) exists only without vibrato


def fund_target(f0: float) -> float:
    """Fundamental level vs. partials 2..6 (dB) for a section: -7 dB at E1 (41 Hz), 0 dB at 65 Hz,
    +5 dB at 110 Hz (log-frequency interpolation)."""
    return float(np.interp(np.log2(f0), np.log2([41.2, 65.4, 110.0]), [-7.0, 0.0, 5.0]))


_KW = np.concatenate([biquad("highshelf", 1500.0, 1 / np.sqrt(2), 4.0), biquad("highpass", 38.0, 0.5, 0.0)])


def steady_band(x: np.ndarray, plan: np.ndarray, gate: float, amount: float = 0.8) -> np.ndarray:
    """Remove `amount` of the slow (0.8 s RMS) level deviation of x from its planned gain curve `plan`
    between 0.6 s and the gate (attack and release untouched, 0.3 s ramps)."""
    m = x.mean(axis=1)
    hop, win = int(0.1 * SR), int(0.8 * SR)
    n = len(m)
    sq = np.concatenate([[0.0], np.cumsum(m ** 2)])
    cs = np.arange(0, n, hop)
    a, b = np.clip(cs - win // 2, 0, n), np.clip(cs + win // 2, 0, n)
    rms = np.sqrt((sq[b] - sq[a]) / np.maximum(b - a, 1) + 1e-30)
    rel = rms / np.maximum(plan[cs], 1e-12)
    t = cs / SR
    inside = (t >= 0.6) & (t <= gate - 0.5)          # windows that see neither the attack nor the release
    if inside.sum() < 5:
        return x
    target = float(np.median(rel[inside]))
    corr = np.clip((target / np.maximum(rel, 1e-12)) ** amount, 0.5, 2.0)
    last = np.nonzero(inside)[0][-1]
    corr[last + 1:] = corr[last]                      # held through the end of the note and its release
    w = np.clip((t - 0.3) / 0.3, 0.0, 1.0)            # attack untouched, ramped in by 0.6 s
    corr = 1.0 + (corr - 1.0) * w
    corr = np.convolve(np.pad(corr, 2, mode="edge"), np.ones(5) / 5, mode="valid")
    return x * np.interp(np.arange(n), cs, corr)[:, None]


def kpow(x: np.ndarray) -> float:
    """K-weighted mean power (BS.1770 weighting, channels summed): what LUFS sees."""
    if len(x) == 0:
        return 0.0
    return float((signal.sosfilt(_KW, x, axis=0) ** 2).sum(axis=1).mean())


LEGATO_IN = 0.07       # s, fade-in of a slurred note (it starts after its recording's bow attack)
LEGATO_OUT = 0.12      # s, fade-out of the note it continues (longer: no hole in the slur)
ATTACK = 0.004


class Basses(Instrument):
    id = "basses"
    name = "Contrabass section"
    family = "strings"
    ranges = {"sustain": (LO, HI), "legato": (LO, HI), "tremolo": (LO, HI), "staccato": (LO, HI),
              "pizzicato": (LO, HI)}
    max_polyphony = 2
    tail = 1.3

    def __init__(self, players: int = 3, trim: bool = True, shape: bool = True, **options):
        """players: desks per note (1 = the solo recording, for comparisons). trim / shape: apply the per-key
        loudness trims / timbre corrections of basses_levels.py (off only while measuring them)."""
        super().__init__(**options)
        self.players = max(1, int(players))
        import json
        from basses_engine import CAL_PATH
        cal = json.loads(CAL_PATH.read_text(encoding="utf-8"))
        self.key_trim = cal.get("key_trim_db", {}) if trim else {}
        self.key_shape = cal.get("key_shape_db", {}) if shape else {}
        self.by_key: dict[tuple, list] = {}
        self.roots: dict[str, list[int]] = {}
        for z in load_zones():
            self.by_key.setdefault((z.family, z.vl, z.root), []).append(z)
            self.roots.setdefault(z.family, [])
            if z.root not in self.roots[z.family]:
                self.roots[z.family].append(z.root)
        for v in self.by_key.values():
            v.sort(key=lambda z: z.rr)
        for f in self.roots:
            self.roots[f].sort()

    # ------------------------------------------------------------------------------------ choices
    def layer_spec(self, e) -> list:
        if e.articulation in ("sustain", "legato") and (e.params.get("nv") or e.params.get("vib") is False):
            return NV_LAYERS
        return ARTS[e.articulation]["layers"]

    def desk_roots(self, family: str, p: float, rng, short: bool = False) -> list[tuple[int, int]]:
        """[(recorded key, take offset), ...] for the desks. Desk 0: nearest recording. Other desks: other
        recordings, never the same take twice (a copy of one take a few ms late is a comb filter, not a
        player). Sustains: the next keys within 5 semitones, preferring the other side of the note
        (other instruments' body resonances). Short notes: the other round-robin take of the nearest key
        first, then keys within 3 (5 if needed) semitones: a shifted short note is also time-stretched.
        May return fewer desks than self.players when the recordings run out."""
        roots = self.roots[family]
        n_takes = {r: min(len(v) for v in [self.by_key.get((family, vl, r), []) for vl in (1, 2, 3)] if v)
                   for r in roots}
        order = sorted(roots, key=lambda r: (abs(r - p), r))
        out = [(order[0], 0)]
        if short and n_takes[order[0]] > 1:
            out.append((order[0], 1))
        side = np.sign(order[0] - p)
        for radius in ((3.0, 5.0) if short else (5.0, 6.0)):
            rest = [r for r in order[1:] if abs(r - p) <= radius and all(r != o[0] for o in out)]
            rest.sort(key=lambda r: (np.sign(r - p) == side and side != 0, abs(r - p)))
            out += [(r, 0) for r in rest]
            if len(out) >= self.players:
                break
        return out[: self.players]

    def stack(self, layers, root: int, rr_pick: int) -> list[tuple]:
        """[(zone, position), ...] available at this root, with fallbacks for missing families."""
        out = []
        for fam, vl, pos in layers:
            zs = self.by_key.get((fam, vl, root)) or self.by_key.get((FALLBACK.get(fam, fam), vl, root))
            if not zs:
                continue
            out.append((zs[rr_pick % len(zs)], pos))
        # identical positions would make the crossfade degenerate
        seen, uniq = set(), []
        for z, pos in out:
            if pos not in seen:
                uniq.append((z, pos)); seen.add(pos)
        return uniq

    # ------------------------------------------------------------------------------------ rendering
    def render_notes(self, notes, n, rng):
        out = np.zeros((n, 2), dtype=np.float64)
        base_seed = int(rng.integers(0, 2 ** 31 - 1))
        N = len(notes)
        # legato links: note i continues note j if i is legato and j (bowed) ends within 40 ms of i's start
        prev_of = [-1] * N
        next_of = [-1] * N
        for i, e in enumerate(notes):
            if not (e.articulation == "legato" or e.params.get("legato")):
                continue
            best, bd = -1, 1e9
            for j, f in enumerate(notes):
                if j == i or f.articulation not in ("sustain", "legato") or next_of[j] != -1:
                    continue
                gap = abs(f.end - e.start)
                if gap < 0.04 and f.start < e.start:
                    score = gap + 0.001 * abs(f.pitch - e.pitch) + (0.0 if f.track == e.track else 1.0)
                    if score < bd:
                        best, bd = j, score
            if best >= 0:
                prev_of[i] = best
                next_of[best] = i
        rr_count: dict = {}
        for i, e in enumerate(notes):
            nrng = np.random.default_rng([base_seed, i])
            spec = ARTS[e.articulation]
            # one-shot ring length (choked by the next note of the same track)
            choke = None
            if spec["kind"] != "sus":
                for f in notes[i + 1:]:
                    if f.start > e.start + 0.03 and f.track == e.track:
                        choke = f.start - e.start
                        break
            key = (e.articulation, round(e.pitch))
            rr = rr_count.get(key, int(nrng.integers(0, 2)))
            rr_count[key] = rr + 1
            j_prev = prev_of[i]
            j_next = next_of[i]
            buf = self.render_note(e, spec, nrng, rr,
                                   prev=notes[j_prev] if j_prev >= 0 else None,
                                   nxt=notes[j_next] if j_next >= 0 else None, choke=choke)
            mix_into(out, buf, int(round(e.start * SR)))
        return out

    def render_note(self, e, spec, rng, rr, prev=None, nxt=None, choke=None) -> np.ndarray:
        kind = spec["kind"]
        p = float(e.pitch)
        f0 = midi_to_hz(p)
        connected = prev is not None
        # ---- timing: gate (s, note-local) and what happens after it
        if kind == "sus":
            gate = e.duration
            if nxt is not None:
                gate = min(gate, nxt.start - e.start)
                after = LEGATO_OUT
            else:
                after = spec["release"]
        elif kind == "short":
            gate = float(np.clip(0.5 * e.duration + 0.25, 0.25, 0.6))
            after = spec["release"]
            if choke is not None and choke < gate:
                gate, after = max(0.06, choke), 0.04
        else:  # pluck
            gate = float(np.clip(e.duration + 0.6, 0.8, 2.2))
            after = spec["release"]
            if choke is not None and choke < gate:
                gate, after = max(0.08, choke), 0.12
        gate = max(gate, 0.02)
        n_note = int(np.ceil((gate + after) * SR))
        gate_s = int(round(gate * SR))
        nb = n_note // CTRL + 2
        tb = np.arange(nb) * CTRL / SR
        # ---- dynamics
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            ex = np.interp(np.minimum(tb, e.duration), pts[:, 0], pts[:, 1])
        else:
            ex = np.ones(nb)
        if kind != "sus":
            ex = np.full(nb, ex[0])
        d = np.clip(float(e.velocity) / 127.0 * ex, 0.0, 1.0)
        art_t = "sustain" if e.articulation == "legato" else e.articulation
        trim = float(self.key_trim.get(art_t, {}).get(str(int(round(p))), 0.0))
        level_db = (spec["dyn_db"] * (d - 1.0) + spec["gain_db"] + trim
                    + 20 * np.log10(np.clip(d / 0.08, 1e-4, 1.0)))
        # ---- envelope (note-local)
        env = np.ones(n_note)
        if connected:
            a = int(LEGATO_IN * SR)
            env[:a] = np.sin(0.5 * np.pi * (np.arange(a) + 0.5) / a)
        else:
            a = int(ATTACK * SR)
            env[:a] = raised_cosine(a, True)
        r = n_note - gate_s
        if r > 0:
            if kind == "sus" and nxt is not None:
                env[gate_s:] *= np.cos(0.5 * np.pi * (np.arange(r) + 0.5) / r)
            else:
                env[gate_s:] *= release_curve(r, 4.5)
        # ---- desks
        layers = self.layer_spec(e)
        family = layers[-1][0]
        roots = self.desk_roots(family, p, rng, short=kind != "sus")
        if kind != "sus":
            roots = roots[:2]           # two takes: a third, transposed desk only blurs a short note
        trem = e.articulation == "tremolo"
        body_roots = self.desk_roots("susnv", p, rng) if trem else None
        K = min(len(roots), len(body_roots)) if trem else len(roots)
        if kind == "sus":
            delays = [0.0] + list(rng.uniform(0.006, 0.026, K - 1))
            # desk 0 varies too (a bowed sustain has one take per key: repeated notes would be copies):
            # +-1 cent, and its recording entered 0-25 ms later (a slightly different bow attack)
            dets = [rng.uniform(-1.0, 1.0)] + [(-1) ** k * rng.uniform(0.5, 1.5) for k in range(1, K)]
        else:
            delays = [0.0] + list(rng.uniform(0.002, 0.008, K - 1))
            dets = [0.0] * K           # two different takes already differ; detuning them only blurs the pitch
        pans = [0.0] + [(-1) ** k * 0.25 for k in range(1, K)]
        maxd = int(max(delays) * SR) + 1
        n_buf = n_note + maxd
        g0 = 0.8 if kind == "sus" else 0.9     # desk 0 leads; a short note's second take only thickens
        gains = [1.0] if K == 1 else [g0] + [float(np.sqrt((1 - g0 ** 2) / (K - 1)))] * (K - 1)
        lo_part = np.zeros((n_buf, 2))
        hi_sum = np.zeros((n_buf, 2))
        others = np.zeros((n_buf, 2))
        fund_cal = 0.0
        entry = float(rng.uniform(0.0, 0.025)) if kind == "sus" and not connected and not trem else 0.0
        # analysis window for the fundamental level (steady part, at most 1 s)
        if kind == "sus":
            w0, w1 = min(0.25, 0.3 * gate), min(gate, 1.25)
        else:
            w0, w1 = 0.03, min(0.6, gate + after)
        for k in range(K):
            pitch = np.full(nb, p + dets[k] / 100.0)
            if kind == "sus" and k > 0 and e.duration > 1.0:
                # slow independent wander (+-1.5 cents): the desks' beating never settles into a period
                pitch += 0.015 * smooth_noise(nb, 0.3, rng, sr=SR / CTRL)
            if connected:
                Tg = min(0.12, 0.045 + 0.004 * abs(p - prev.pitch))
                pitch += (prev.pitch - p) * (1.0 - smoothstep(tb / Tg))
            if kind == "sus" and nxt is not None:
                pitch += 0.5 * (nxt.pitch - p) * smoothstep((tb - gate) / LEGATO_OUT)
            y, fr = self.render_desk(layers, roots[k][0], rr + roots[k][1], pitch, d, tb, n_note, connected, kind, rng,
                                     offset=entry if k == 0 else 0.0)
            if trem:
                # hybrid tremolo: the real recording above ~20 f0 (0.7-1.5 kHz: bow scrub, stroke transients);
                # below it a sustain recording of the same key modulated by the real strokes (clean, in-tune
                # partials: the real takes' upper partials are 10-40 cents off and pulled the pitch). When the
                # bow stops (after the gate) the strokes are taken out of both: the string rings, not flutters.
                ys, fr = self.render_desk(TREM_BODY, body_roots[k][0], 0, pitch, d, tb, n_note, connected, kind, rng)
                am, r1 = tremolo_am(y)
                prog = smoothstep((np.arange(n_note) - gate_s) / (0.08 * SR))
                fct = float(np.clip(20.0 * f0, 700.0, 1500.0))
                body = ys * (am ** (1.0 - prog))[:, None]
                hyb = (signal.sosfilt(lr4(fct, "low"), body, axis=0)
                       + signal.sosfilt(lr4(fct, "high"), y * (r1 ** (-prog))[:, None], axis=0))
                # the two recordings were normalised as whole sounds, the hybrid uses a part of each: give it
                # the loudness of its body (a bowed sustain of this key) so the tremolo is even across keys
                a0, a1 = int(w0 * SR), max(int(w0 * SR) + 2400, int(w1 * SR))
                y = hyb * np.sqrt(kpow(body[a0:a1]) / max(kpow(hyb[a0:a1]), 1e-30))
            if k == 0:
                fund_cal = fr
            g = 10 ** ((level_db + (rng.uniform(-0.7, 0.7) if k else 0.0)) / 20.0)
            gs = np.interp(np.arange(n_note), tb * SR, g) * env
            y = y * gs[:, None]
            off = int(delays[k] * SR)
            if k == 0:
                lo_part[:n_note] += y
            if pans[k] != 0.0:
                y = pan_stereo(y, pans[k], 0.8)
            if k == 0:
                hi_sum[off:off + n_note] += gains[k] * y
            else:
                others[off:off + n_note] += gains[k] * y
        # desk crossover: sustains share the partials from the 4th up (partials 1-3 carry the body of the
        # sound: other recordings' copies of them beat against desk 0's and cut 10+ dB holes into a long
        # pedal's 3rd partial); a short note's second take only
        # thickens the partials above ~4.5 f0 (below, two takes' gliding partials interfere and blur the pitch)
        fc = float(np.clip(3.5 * f0, 120.0, 800.0)) if kind == "sus" else float(np.clip(4.5 * f0, 180.0, 1000.0))
        if K > 1:
            lo = signal.sosfilt(lr4(fc, "low"), lo_part, axis=0)
            # the other desks get an extra 4th-order high-pass at fc: an octave below it they are 50 dB
            # down, so they cannot beat against (and cancel) desk 0's lower partials in a long pedal
            hi = signal.sosfilt(lr4(fc, "high"), hi_sum + signal.sosfilt(lr4(fc, "high"), others, axis=0), axis=0)
        else:
            lo, hi = lo_part, np.zeros_like(lo_part)
        # the low band is mono: spaced microphones put parts of the lowest partials in anti-phase (E2/F2 lost
        # 6-7 dB when summed to mono), and a section's low end has no direction in a hall anyway
        lo = np.repeat(lo.mean(axis=1, keepdims=True), 2, axis=1)
        # rumble: everything below 0.7 f0 is room noise, not bass
        hp = signal.butter(4, 0.7 * f0, "high", fs=SR, output="sos")
        lo = signal.sosfilt(hp, lo, axis=0)
        # fundamental levelling. One instrument's fundamental is very uneven (main air resonance ~70 Hz:
        # D2 fundamental 10-14 dB above partials 2-6; E2 26-35 dB below them; E1 28-37 dB below). A section
        # of different instruments averages that out, so below ~120 Hz the fundamental is moved towards a
        # smooth target vs. partials 2..6 (all the way up, 75 % of the way down), measured on this note's
        # sound (steady part, <= 1 s), with a peaking EQ on f0 (it only lives in the desk-0 low band).
        # The note's K-weighted loudness is kept: the balance changes, not the calibrated level.
        if f0 < 120.0:
            if w1 - w0 >= 0.15:
                lv = partial_levels(lo + hi, f0, w0 + 0.03, w1 + 0.03)
                P = 10 ** (lv / 10.0)
                fvu = float(10 * np.log10(P[0] / max(P[1:6].sum(), 1e-30)))
            else:
                fvu = fund_cal
            dt = fund_target(f0) - fvu
            gain = float(np.clip(dt if dt > 0 else 0.75 * dt, -8.0, 16.0))
            gain *= float(np.clip((120.0 - f0) / 20.0, 0.0, 1.0))
            if abs(gain) > 0.3:
                a0, a1 = int((w0 + 0.03) * SR), int((w1 + 0.03) * SR)
                k_before = kpow(lo[a0:a1] + hi[a0:a1])
                lo = signal.sosfilt(biquad("peak", f0, 2.5, gain), lo, axis=0)
                comp = np.sqrt(k_before / max(kpow(lo[a0:a1] + hi[a0:a1]), 1e-30))
                lo, hi = lo * comp, hi * comp
        # long notes: a section holds a pedal steadier than one player. Slow (0.8 s) level wander that the
        # written dynamics do not ask for (bow changes in the recording, a quieter extension segment, a
        # tremolo take whose strokes get shallower) is taken out of each band, 80 % of it
        if kind == "sus" and gate > 3.0:
            plan = np.interp(np.arange(len(lo)), tb * SR, 10 ** (level_db / 20.0))
            lo = steady_band(lo, plan, gate)
            hi = steady_band(hi, plan, gate)
        buf = lo + hi
        # centre: the desks are recordings of different keys, panned +-0.25; their sum can lean 2 dB to one
        # side. Equal channel power over the steady part (at most +-3 dB of correction)
        a0, a1 = int((w0 + 0.03) * SR), max(int((w0 + 0.03) * SR) + 2400, int((w1 + 0.03) * SR))
        pw = (buf[a0:a1] ** 2).mean(axis=0) + 1e-30
        bal = np.clip(np.sqrt(pw.mean() / pw), 10 ** (-3 / 20), 10 ** (3 / 20))
        buf = buf * bal[None, :]
        # per-key spectral shape (basses_levels.py): smooths the upper spectrum across zone changes
        shape = self.key_shape.get(art_t, {}).get(str(int(round(p))))
        if shape:
            sos = [biquad("peak", k * f0, 2.5 * k, g) for k, g in zip(range(2, 7), shape["partials"])
                   if abs(g) > 0.2 and k * f0 < 0.45 * SR]
            if sos:
                buf = signal.sosfilt(np.concatenate(sos), buf, axis=0)
            buf = apply_zone_eq(buf, shape["envelope"])
        # dynamics -> brightness (bow pressure): complementary split at 450 Hz, upper part tilted with d
        tilt = 10 ** (spec["tilt_db"] * (d - 0.75) / 20.0)
        if np.any(np.abs(tilt - 1.0) > 1e-3):
            yh = signal.sosfilt(signal.butter(1, 450.0, "high", fs=SR, output="sos"), buf, axis=0)
            gt = np.interp(np.arange(len(buf)), tb * SR, tilt)
            buf = buf + yh * (gt - 1.0)[:, None]
        return buf

    def render_desk(self, layers, root, rr, pitch, d, tb, n_note, legato, kind, rng, offset: float = 0.0):
        """One desk: the layer stack of one recorded key, mixed BEFORE the pitch shift (all prepared files
        sound exactly at their key), then one variable-rate sinc pass following `pitch` (MIDI per control
        block). A legato note starts after the bow attack of its recordings."""
        st = self.stack(layers, root, rr)
        pos_layers = [pz for _, pz in st]
        if kind == "sus":
            w = layer_weights(d, pos_layers)
        else:
            # short notes switch layers (nearest one) instead of crossfading: two different takes summed
            # inside one desk blur a short note's attack and its pitch (their partials interfere)
            j = int(np.argmin(np.abs(np.asarray(pos_layers) - d[0])))
            w = [np.ones_like(d) if i == j else np.zeros_like(d) for i in range(len(st))]
        skip = offset
        if legato:
            att = max([z.attack for (z, _), wl in zip(st, w) if wl.max() >= 1e-3] or [0.0])
            skip = float(np.clip(att + 0.05, 0.12, 0.5))
        step_c = 2.0 ** ((pitch - root) / 12.0)
        step = np.interp(np.arange(n_note), tb * SR, step_c)
        pos = skip * SR + np.concatenate([[0.0], np.cumsum(step[:-1])])
        need = int(pos[-1]) + 96
        pos_c = np.interp(tb * SR, np.arange(n_note), pos)
        src = np.zeros((need, 2), dtype=np.float32)
        jj = np.arange(need)
        f_root = midi_to_hz(root)
        fr_num = fr_den = 0.0
        for (z, _), wl in zip(st, w):
            if wl.max() < 1e-3:
                continue
            fr_num += z.fvu_db * float(wl.mean())
            fr_den += float(wl.mean())
            x = prepared(z)
            if kind == "sus" and z.loop is not None:
                x = extend_chain(x, need, z.loop, f_root, rng, gain=flat_gain(z))
            elif len(x) < need:
                x = np.concatenate([x, np.zeros((need - len(x), 2), dtype=np.float32)])
            gz = 10 ** ((ZONE_REF_LUFS - z.lufs) / 20.0)
            ws = np.interp(jj, pos_c, wl * gz).astype(np.float32)
            src += x[:need] * ws[:, None]
        fund_rel = fr_num / fr_den if fr_den > 0 else 0.0
        return vr_resample(src, pos, float(step.max())).astype(np.float64), fund_rel


INSTRUMENTS = {"basses": lambda **kw: Basses(**kw)}
