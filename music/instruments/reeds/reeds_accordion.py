"""accordion: a concert accordion from TinySOL's single notes (Ircam, CC BY 4.0), E1..C#8, real polyphony.

One reed per key: calibration.json names, for every key, the take that makes the smoothest series along the
keyboard and a second take of the same pitch (another reed) for the musette. Bellows pressure = velocity x expr.

Articulations: sustain, legato (the same sound: every key has its own reed, a slur is fingers only), marcato
(a bellows accent), staccato (a short key stroke: the written length is not held).
params:
  musette   False (default: one reed, dry) | True or "musette" | "tremolo" | "swing" | a number of cents:
            a second reed of the same pitch tuned sharp. True uses the tuning measured on the FreePats Hohner
            button accordion (about 22 cents in the middle, calibration.json "musette"); "tremolo" is 0.7 and
            "swing" 0.35 of it; a number is the detuning at A4 in cents, following the same curve.
  detune    cents (static)
"""
from __future__ import annotations

import numpy as np

from core import SR
from core.dsp import mix_into

from reeds_engine import ReedInstrument

MUSETTE = {"musette": 1.0, "tremolo": 0.7, "swing": 0.35}
SECOND_DB = -1.0                 # the sharp reed sits this far under the first (measured median on the Hohner)


class Accordion(ReedInstrument):
    id = "accordion"
    name = "Accordion"
    section = "accordion"
    ranges = {"sustain": (28, 109), "legato": (28, 109), "marcato": (28, 109), "staccato": (28, 109)}
    max_polyphony = 12
    tail = 0.8
    LEVEL_EXP = 1.5              # pp to ff is 20 dB on the recordings (TinySOL medians -46 / -36 / -26 LUFS)
    TILT_K = 0.2                 # measured median 0.10 (quartiles -0.11 .. 0.41) on pp/mf/ff takes: small, uncertain
    TILT_FC = 2.5
    SPEAK_SOFT = 0.20            # pp takes speak about 0.1 s later than mf takes of the same key (TinySOL)
    ACCENT_DB, ACCENT_TAU = 5.0, 0.14
    ATTACK_FADE = 0.003
    STAC_MAX = 0.11              # s a staccato key stays down at most
    FLATTEN = 1.0
    SPOKEN_DB = -3.0             # a reed's own speaking time is kept (low reeds take up to 0.4 s)

    def musette_cents(self, e, pitch: float) -> float:
        m = e.params.get("musette", self.options.get("musette", False))
        if m is False or m is None or m == 0:
            return 0.0
        cur = self.cal.get("musette", {"a4": 21.6, "slope": 0.0})
        base = float(np.clip(cur["a4"] + cur["slope"] * (pitch - 69.0), 6.0, 40.0))
        if m is True:
            return base
        if isinstance(m, str):
            return base * MUSETTE.get(m.strip().lower(), 1.0)
        return base * float(m) / max(cur["a4"], 1e-6)

    def render_notes(self, notes, n, rng):
        out = np.zeros(n)
        for e in notes:
            key = int(np.clip(round(e.pitch), *self.ranges["sustain"]))
            pitch = float(e.pitch) + float(e.params.get("detune", 0.0)) / 100.0
            tid = e.params.get("_take") or self.cal["main"][str(key)]      # _take: calibration hook
            dur = float(e.duration)
            if e.articulation == "staccato":
                dur = float(np.clip(0.5 * dur, 0.05, self.STAC_MAX))
            gate = int(round(dur * SR))
            t60 = self.release_t60(pitch)
            n_out = min(gate + int((self.tail - 0.02) * SR), n - int(round(e.start * SR)))
            if n_out <= 0:
                continue
            fade = min(self.spoken_fade(e), 0.6 * dur)       # a short soft note still speaks
            cents = self.musette_cents(e, pitch)
            src = self.source(tid)
            y = self.voice(src, pitch, n_out, src.start)
            g = self.trim_db(tid)
            if cents > 0:
                tid2 = self.cal["second"][str(key)]
                s2 = self.source(tid2)
                y2 = self.voice(s2, pitch + cents / 100.0, n_out, s2.start)
                mg = float(self.cal.get("musette", {}).get("trim_db", -2.5))
                y = y * 10 ** ((g + mg) / 20.0) + y2 * 10 ** ((self.trim_db(tid2) + mg + SECOND_DB) / 20.0)
                g = 0.0
            y = self.shape(y, e, pitch, 0, gate, t60, fade, gain_db=g)
            mix_into(out, self.end_fade(y, n_out), int(round(e.start * SR)))
        return self.finish(out)
