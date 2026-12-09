"""bagpipe: the FreePats bagpipe in G (CC0; not a Highland pipe): chanter F4..A5 as the melody, two drones.

Articulations:
  sustain, legato   the chanter. A bagpipe has no tongue: notes that follow each other are finger changes on the
                    sounding reed whatever the articulation says (a gap in the score stops the chanter). The two
                    recorded takes of a note alternate.
  drone             the drones as their own keys: 43 (G2) and 55 (G3) are the two pipes as recorded; 36..47 is the
                    low pipe and 48..59 the high pipe transposed (as the library's own mapping does), so a piece
                    can hold them under a tune in another key. Hold them as long notes under the chanter.
                    At the same velocity the drones sit under the chanter as the library's author balanced them
                    (calibration.json "drone_balance_db": the low pipe about 15 dB, the high pipe about 6 dB down).
params:
  scale    "equal" (default: every note at equal temperament, A4 = 440) | "own" (the chanter's own intonation
           against its G, measured: calibration.json "own_scale")
  level    drones only: dB added to that drone (0 = the library's balance; +15 on the low pipe makes it as loud
           as the chanter)
  detune   cents (static)
Velocity and expr set the level only: a bagpipe has one loudness and one colour, and keeps them.
"""
from __future__ import annotations

import numpy as np

from core import SR
from core.dsp import mix_into

from reeds_engine import ReedInstrument

CHANTER = ("sustain", "legato")


class Bagpipe(ReedInstrument):
    id = "bagpipe"
    name = "Bagpipe"
    section = "bagpipe"
    ranges = {"sustain": (65, 81), "legato": (65, 81), "drone": (36, 59)}
    max_polyphony = 3            # the chanter and two drones
    tail = 0.7
    line = True
    LEVEL_EXP = 1.0              # velocity is a plain gain
    TILT_K = 0.0                 # ... and never changes the colour
    SPEAK_SOFT = 0.0
    ATTACK_FADE = 0.004
    JOIN = 0.012                 # a finger change
    FLATTEN = 0.5                # half of the bag's slow level wobble is kept
    HP = 0.5
    CHANTER_T60 = 0.16           # the reed stopping when the piper lets the chanter go (not on the recordings)
    DRONE_T60 = 0.30
    DRONE_FADE = 0.12            # a drone comes in over this time

    def problems(self, notes):
        out = super().problems(notes)
        for label, arts, most in (("chanter", CHANTER, 1), ("drone", ("drone",), 2)):
            sel = [e for e in notes if e.articulation in arts]
            pts = sorted([(e.start, 1) for e in sel] + [(e.end - 1e-4, -1) for e in sel], key=lambda p: (p[0], p[1]))
            cur = peak = 0
            at = 0.0
            for t, d in pts:
                cur += d
                if cur > peak:
                    peak, at = cur, t
            if peak > most:
                out.append(f"{self.id}: {peak} {label} notes at once at t={at:.2f} (max {most})")
        return out

    def own_cents(self, e, key: int) -> float:
        if str(e.params.get("scale", self.options.get("scale", "equal"))).lower() != "own":
            return 0.0
        return float(self.cal.get("own_scale", {}).get(str(key), 0.0))

    def render_notes(self, notes, n, rng):
        out = np.zeros(n)
        draws = rng.uniform(0.0, 1.0, (max(len(notes), 1), 2))
        rr: dict[int, int] = {}
        X = int(self.JOIN * SR)
        ch = [i for i, e in enumerate(notes) if e.articulation in CHANTER]
        for chain in self.chains(notes, ch, always=True):
            for j, i in enumerate(chain):
                e = notes[i]
                first, last = j == 0, j == len(chain) - 1
                key = int(np.clip(round(e.pitch), 65, 81))
                ids = self.cal["chanter"][str(key)]
                forced = e.params.get("_take")
                tid = forced if forced else ids[rr.get(key, 0) % len(ids)]
                rr[key] = rr.get(key, 0) + 1
                src = self.source(tid)
                pitch = float(e.pitch) + (float(e.params.get("detune", 0.0)) + self.own_cents(e, key)) / 100.0
                s0 = int(round(e.start * SR))
                x = int(min(X, 0.8 * e.duration * SR))
                lead = 0 if first else x // 2
                if last:
                    gate = int(round(e.duration * SR))
                    n_out = lead + gate + int((self.tail - 0.02) * SR)
                    out_fade = None
                else:
                    nx = notes[chain[j + 1]]
                    xn = int(min(X, 0.8 * nx.duration * SR, 0.8 * e.duration * SR))
                    gate = int(round(nx.start * SR)) - s0
                    n_out = lead + gate + (xn - xn // 2)
                    out_fade = (lead + gate - xn // 2, xn)
                n_out = min(n_out, n - (s0 - lead))
                if n_out <= 8:
                    continue
                span = max(0.0, src.loop["ls"] - src.full - 0.1)
                read = src.start if first else src.full + 0.1 + span * draws[i, 0]
                y = self.voice(src, pitch, n_out, read)
                y = self.shape(y, e, pitch, lead, gate, self.CHANTER_T60, self.ATTACK_FADE if first else x / SR,
                               "cos" if first else "sin", out_fade, gain_db=self.trim_db(tid))
                mix_into(out, y if out_fade is not None else self.end_fade(y, n_out), s0 - lead)
        for i, e in enumerate(notes):
            if e.articulation != "drone":
                continue
            which = "low" if e.pitch < 48 else "high"
            tid = self.cal["drones"][which]
            src = self.source(tid)
            level = float(self.cal.get("drone_balance_db", {}).get(which, 0.0)) + float(e.params.get("level", 0.0))
            pitch = float(e.pitch) + float(e.params.get("detune", 0.0)) / 100.0
            s0 = int(round(e.start * SR))
            gate = int(round(e.duration * SR))
            n_out = min(gate + int((self.tail - 0.02) * SR), n - s0)
            if n_out <= 8:
                continue
            read = src.start + draws[i, 1] * 0.2
            y = self.voice(src, pitch, n_out, read)
            y = self.shape(y, e, pitch, 0, gate, self.DRONE_T60, self.DRONE_FADE, gain_db=self.trim_db(tid) + level)
            mix_into(out, self.end_fade(y, n_out), s0)
        return self.finish(out)
