"""harmonica: a single line on a Hohner Super 64 (chromatic) or a Special 20 (diatonic), VCSL (CC0).

Articulations: sustain (tongued), legato (the breath carries on into the next note: no second attack), marcato
(a breath accent), staccato (short).
params:
  model          "chromatic" (default; Super 64, C3..D7) | "diatonic" (Special 20 in C and in F, C4..D7)
  vibrato        0..1 (default 0.6): the player's throat vibrato on held notes: level, colour and a little pitch
                 at about 5 Hz, blooming after a quarter of a second (measured on the library's own vibrato takes)
  vibrato_rate   Hz (default 5.0)
  bend           [[t_seconds, semitones], ...]: a pitch curve over the note (0 = the written pitch; a blues bend
                 is a dip of -0.5 .. -2). NOT recorded: the libraries hold no bends; the take is read slower and
                 darkened in proportion.
  detune         cents (static)
"""
from __future__ import annotations

import numpy as np

from core import SR
from core.dsp import mix_into

import reeds_dsp as D
from reeds_engine import CTRL, ReedInstrument

MODELS = {"chromatic": (48, 98), "diatonic": (60, 98)}


class Harmonica(ReedInstrument):
    id = "harmonica"
    name = "Harmonica"
    section = "harmonica"
    ranges = {a: (48, 98) for a in ("sustain", "legato", "marcato", "staccato")}
    max_polyphony = 1
    tail = 0.6
    line = True
    LEVEL_EXP = 1.1
    TILT_K = 0.45                # Special 20 soft vs normal takes: the band above 3 f0 moves 1.45 dB per dB
    TILT_FC = 3.0
    SPEAK_SOFT = 0.05
    ATTACK_FADE = 0.004
    JOIN = 0.030
    STAC_MAX = 0.13
    VIB_RATE = 5.0               # Hz (measured 4.4 .. 5.5 on 32 vibrato takes, median 5.0)
    VIB_LEVEL_DB = 2.6           # low-band level swing (peak) at vibrato = 1; with the colour moving too the
                                 # rendered note swings 6.5 dB peak to peak, the median of the measured takes
    VIB_DELAY, VIB_RISE = 0.25, 0.35
    VIB_PHASE = np.deg2rad(-150.0)   # pitch against level (measured median: the reed goes flat as it gets loud)
    BEND_DARK_DB = 2.5           # high band lost per semitone of bend

    def model_of(self, e) -> str:
        m = str(e.params.get("model", self.options.get("model", "chromatic"))).strip().lower()
        return m if m in MODELS else "chromatic"

    def problems(self, notes):
        out = super().problems(notes)
        for e in notes:
            lo, hi = MODELS[self.model_of(e)]
            if e.articulation in self.ranges and not (lo <= e.pitch <= hi) and self.ranges[e.articulation][0] <= e.pitch <= self.ranges[e.articulation][1]:
                out.append(f"{self.id}: pitch {e.pitch} outside the {self.model_of(e)} model's range {lo}..{hi} at t={e.start:.2f}")
        return out

    def take_for(self, model: str, pitch: float) -> str:
        """The model's take nearest to the pitch (ties: the lower one, read faster)."""
        tab = self.cal["models"][model]
        k = min(tab, key=lambda s: (abs(float(s) - pitch), float(s) > pitch))
        return tab[k]

    @staticmethod
    def vib_pitch_peak(pitch: float) -> float:
        """Peak pitch swing in cents at vibrato = 1 (measured: 16-21 cents peak to peak below E4, 3-7 above C5)."""
        return float(np.interp(pitch, [48.0, 60.0, 72.0, 96.0], [9.0, 8.0, 2.8, 2.0]))

    def render_notes(self, notes, n, rng):
        out = np.zeros(n)
        if not notes:
            return self.finish(out)
        nc_all = n // CTRL + 4
        rate = float(self.options.get("vibrato_rate", self.VIB_RATE))
        wander = D.smooth_noise(nc_all, 0.7, SR / CTRL, rng)
        draws = rng.uniform(0.0, 1.0, (len(notes), 3))
        X = int(self.JOIN * SR)
        for chain in self.chains(notes, list(range(len(notes))), always=False):
            t_spoken = notes[chain[0]].start
            for j, i in enumerate(chain):
                e = notes[i]
                first, last = j == 0, j == len(chain) - 1
                model = self.model_of(e)
                pitch = float(e.pitch) + float(e.params.get("detune", 0.0)) / 100.0 + (draws[i, 0] - 0.5) * 0.02
                tid = e.params.get("_take") or self.take_for(model, e.pitch)     # _take: calibration hook
                src = self.source(tid)
                s0 = int(round(e.start * SR))
                dur = float(e.duration)
                stac = e.articulation == "staccato"
                if stac:
                    dur = float(np.clip(0.5 * dur, 0.05, self.STAC_MAX))
                x = int(min(X, 0.8 * dur * SR))
                lead = 0 if first else x // 2
                if last:
                    gate = int(round(dur * SR))
                    n_out = lead + gate + int((self.tail - 0.02) * SR)
                    out_fade = None
                else:
                    nx = notes[chain[j + 1]]
                    xn = int(min(X, 0.8 * nx.duration * SR, 0.8 * dur * SR))
                    gate = int(round(nx.start * SR)) - s0
                    n_out = lead + gate + (xn - xn // 2)
                    out_fade = (lead + gate - xn // 2, xn)
                n_out = min(n_out, n - (s0 - lead))
                if n_out <= 8:
                    continue
                # pitch curve: vibrato + bend (control rate, absolute time so a slurred line keeps one vibrato)
                nc = n_out // CTRL + 2
                c0 = max(0, (s0 - lead) // CTRL)
                t_abs = (np.arange(nc) * CTRL + (s0 - lead)) / SR
                amount = 0.0 if stac else float(np.clip(e.params.get("vibrato", self.options.get("vibrato", 0.6)), 0.0, 1.5))
                vrate = float(e.params.get("vibrato_rate", rate))
                ph = 2 * np.pi * vrate * t_abs + 0.9 * np.cumsum(wander[c0: c0 + nc]) * (CTRL / SR) * 2 * np.pi * 0.25
                bloom = np.clip((t_abs - t_spoken - self.VIB_DELAY) / self.VIB_RISE, 0.0, 1.0)
                bloom = bloom * bloom * (3 - 2 * bloom)
                # short notes carry little vibrato; the last 60 ms of the line let go of it
                if last:
                    bloom = bloom * np.clip((e.start + dur - t_abs) / 0.06, 0.0, 1.0)
                dep = amount * bloom * float(np.clip((notes[chain[-1]].end - t_spoken) / 0.6, 0.0, 1.0))
                am = self.VIB_LEVEL_DB * dep * np.sin(ph)
                cents = self.vib_pitch_peak(pitch) * dep * np.sin(ph + self.VIB_PHASE)
                bend = e.params.get("bend")
                dark = None
                if bend:
                    pts = np.asarray(bend, dtype=float)
                    b = np.clip(np.interp(t_abs - e.start, pts[:, 0], pts[:, 1]), -3.0, 1.0)
                    b = D.smooth_ctrl(b, 0.012, SR / CTRL)
                    cents = cents + 100.0 * b
                    dark = -self.BEND_DARK_DB * np.abs(b)
                moving = amount > 0 or bend
                read = src.start if first else min(src.full + 0.06 + 0.25 * draws[i, 1], src.loop["ls"])
                y = self.voice(src, pitch, n_out, read, cents if moving else None)
                # a key made from a neighbour: its colour is graded between its two recorded neighbours
                key = str(int(round(e.pitch)))
                graded = "_take" not in e.params and self.options.get("grade", True)
                shelf = float(self.cal.get("key_shelf_db", {}).get(model, {}).get(key, 0.0)) if graded else 0.0
                trim = self.cal.get("key_trim_db", {}).get(model, {}).get(key) if graded and self.options.get("trims", True) else None
                gain = (self.trim_db(tid) if trim is None else float(trim)) + (draws[i, 2] - 0.5) * 0.5
                y = self.shape(y, e, pitch, lead, gate, self.release_t60(pitch),
                               self.spoken_fade(e) if first else x / SR, "cos" if first else "sin", out_fade,
                               gain_db=gain, am_db=am if amount > 0 else None, hi_db=shelf)
                if dark is not None:
                    hi = 10 ** (D.upsample_ctrl(dark, len(y), CTRL) / 20.0)
                    y = D.tilt(y, float(np.clip(2.0 * 440.0 * 2 ** ((pitch - 69) / 12), 250.0, 9000.0)), np.ones(len(y)), hi)
                mix_into(out, y if out_fade is not None else self.end_fade(y, n_out), s0 - lead)
        return self.finish(out)
