"""Solo strings: one cello and one viola, one player each.

    from core.registry import create
    vc = create("cello_solo")          # Karoryfer x bigcat cello (CC0): bowed, short strokes and plucks
    va = create("viola_solo")          # TinySOL viola (Ircam, CC BY 4.0): bowed; strokes and plucks are derived
    audio = vc.render(notes, seed=0)   # (n, 2) float32, dry, both channels alike (the sources are mono)

Articulations: sustain, legato, tremolo, staccato, pizzicato. README.md has the ranges, the params and every number.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if str(HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(HERE.parents[1]))

from solo_strings_engine import CAL, SoloString, Take, Vib  # noqa: E402

_PP, _MF, _FF = 0.25, 0.55, 0.90        # where TinySOL's three dynamics sit on the engine's dynamic axis


def _vib(name: str) -> Vib:
    """The engine's vibrato targets: what TinySOL's player of that instrument does (calibration.json, measured)."""
    m = CAL["measured"]["vibrato"][name]
    reg = sorted((int(k) + 5.5, v["depth_cents"]) for k, v in m["by_register"].items())     # octave bins: centres
    dyn = m["by_dynamic"]
    mf = dyn["mf"]["depth_cents"]
    return Vib(depth=tuple(reg),
               dyn=((_PP, dyn["pp"]["depth_cents"] / mf), (_MF, 1.0), (_FF, dyn["ff"]["depth_cents"] / mf)),
               rate=((_PP, dyn["pp"]["rate_hz"]), (_MF, dyn["mf"]["rate_hz"]), (_FF, dyn["ff"]["rate_hz"])))


def _release(name: str, share: float) -> tuple:
    """How fast a stopped note dies away: `share` of the ring measured on TinySOL's notes (those are left to ring
    at the end of a recording session's long note; a note inside a phrase is stopped sooner)."""
    m = CAL["measured"]["release"][name]
    return tuple(sorted((int(k) + 5.5, round(share * v["t20_s"], 3)) for k, v in m.items() if v["takes"] >= 5))


class CelloSolo(SoloString):
    id = "cello_solo"
    name = "Solo cello (Karoryfer x bigcat cello)"
    cal_id = "cello_solo"
    ranges = {"sustain": (36, 84), "legato": (36, 84), "tremolo": (36, 84), "staccato": (36, 84),
              "pizzicato": (36, 74)}
    sus_layers = (("p", 0.40), ("mp", 0.56), ("mf", 0.70), ("f", 0.84))
    stroke_layers = sus_layers
    vib = _vib("cello")
    rel_t20 = _release("cello", 0.5)
    stroke_ring = ((36, 0.16), (60, 0.10), (84, 0.06))
    open_low = 36
    _keys: dict = {}

    def zone_key(self, kind: str, pitch: float) -> int:
        """The recorded key that plays this pitch: the nearest (they are a minor third apart; a tie goes down)."""
        keys = self._keys.setdefault(kind, sorted({t.key for t in (self.sus if kind == "sus" else self.stac)}))
        return min(keys, key=lambda k: (abs(k - pitch), k))

    def sus_take(self, pitch, layer, var, exact=False):
        v = var if var in ("d", "g") else "d"
        k = self.zone_key("sus", pitch)
        return next(t for t in self.sus if t.key == k and t.layer == layer and t.var == v)

    def variants(self, pitch, layer, var):
        return [self.sus_take(pitch, layer, "d"), self.sus_take(pitch, layer, "g")]   # a re-bowed note changes direction

    def follow(self, pitch, layer, prev: Take, var):
        return self.sus_take(pitch, layer, prev.var)  # a slur stays on one bow

    def target_h(self, kind, pitch, layer, var):
        """Between two recorded keys (a minor third apart) the levels are interpolated in dB."""
        key = ("t", kind, round(pitch, 2), layer, var)
        if key not in self._hc:
            pool = [t for t in (self.sus if kind == "sus" else self.stac) if t.layer == layer
                    and (kind != "sus" or t.var == var)]
            keys = sorted({t.key for t in pool})
            k1 = max([k for k in keys if k <= pitch], default=keys[0])
            k2 = min([k for k in keys if k >= pitch], default=keys[-1])
            a = self._layer_h(next(t for t in pool if t.key == k1))
            if k1 == k2:
                self._hc[key] = a
            else:
                b = self._layer_h(next(t for t in pool if t.key == k2))
                w = (pitch - k1) / (k2 - k1)
                self._hc[key] = np.where((a > -130) & (b > -130), (1 - w) * a + w * b, np.where(a > -130, a, b))
        return self._hc[key]

    def stroke_takes(self, pitch, d0, e):
        names = [n for n, _ in self.stroke_layers]
        pos = np.array([p for _, p in self.stroke_layers])
        layer = names[int(np.argmin(np.abs(pos - d0)))]
        k = self.zone_key("stac", pitch)
        return sorted([t for t in self.stac if t.key == k and t.layer == layer], key=lambda t: t.rr), "stroke"

    def _trem_other(self, take, pitch):
        c = [t for t in self.sus if t.key == take.key and t.layer == take.layer and t.var != take.var]
        return c[0] if c else None

    def takes_at(self, table: str, pitch: int) -> list[Take]:
        if table == "sus":
            return [self.sus_take(pitch, layer, v) for layer, _ in self.sus_layers for v in ("d", "g")]
        if table == "stroke":
            return [t for t in self.stac if t.key == self.zone_key("stac", pitch)]
        return self.pizz_takes(pitch)


class ViolaSolo(SoloString):
    id = "viola_solo"
    name = "Solo viola (TinySOL, Ircam)"
    cal_id = "viola_solo"
    ranges = {"sustain": (48, 93), "legato": (48, 93), "tremolo": (48, 93), "staccato": (48, 93),
              "pizzicato": (48, 86)}
    sus_layers = (("pp", _PP), ("mf", _MF), ("ff", _FF))
    stroke_layers = sus_layers
    vib = _vib("viola")
    rel_t20 = _release("viola", 0.5)
    stroke_ring = ((48, 0.13), (72, 0.09), (93, 0.06))
    zone_reach = 1.1
    rr_random_start = False
    open_low = 48
    OPEN = {"1c": 69, "2c": 62, "3c": 55, "4c": 48}             # TinySOL's names: 1c is the A string
    NAMES = {"a": "1c", "d": "2c", "g": "3c", "c": "4c", "1": "1c", "2": "2c", "3": "3c", "4": "4c",
             "i": "1c", "ii": "2c", "iii": "3c", "iv": "4c"}

    def norm_var(self, e):
        s = e.params.get("string")
        if s is None:
            return None
        s = str(s).strip().lower()
        return s if s in self.OPEN else self.NAMES.get(s, "?")

    def string_ok(self, pitch, s) -> bool:
        return any(t.var == s and abs(t.key - pitch) < 0.51 for t in self.sus)

    def default_var(self, pitch):
        """The string a player takes without thinking: the highest one on which the note is stopped (so that it
        can carry vibrato), i.e. the lowest position; the open C only where nothing else has the note."""
        for s in ("1c", "2c", "3c", "4c"):
            if self.OPEN[s] < pitch - 0.5 and self.string_ok(pitch, s):
                return s
        return "4c"

    def variants(self, pitch, layer, var):
        s = var or self.default_var(pitch)
        own = self.sus_take(pitch, layer, s)
        nb = [t for dk in (1, -1) for t in self.sus if t.layer == layer and t.var == own.var and t.key == own.key + dk
              and not t.d.get("open") and abs(t.key - pitch) <= self.zone_reach]
        if len(nb) == 2:
            return [own, nb[0], own, nb[1]]           # own, the take a semitone above, own, the one below
        return [own] + nb                             # one neighbour only (an open string or the string's end)

    def follow(self, pitch, layer, prev: Take, var):
        return self.sus_take(pitch, layer, var or self.default_var(pitch))

    def target_h(self, kind, pitch, layer, var):
        """The levels of the played note's own take on that string (a borrowed take is put on them)."""
        own = self.sus_take(pitch, layer, var)
        return self._layer_h(own)

    def stroke_takes(self, pitch, d0, e):
        names = [n for n, _ in self.stroke_layers]
        pos = np.array([p for _, p in self.stroke_layers])
        layer = names[int(np.argmin(np.abs(pos - d0)))]
        return self.variants(pitch, layer, self.norm_var(e)), "stroke"

    def _trem_other(self, take, pitch):
        c = [t for t in self.sus if t.layer == take.layer and t.var == take.var and abs(t.key - take.key) == 1
             and not t.d.get("open") and abs(t.key - pitch) <= 1.6]
        return min(c, key=lambda t: (abs(t.key - pitch), t.key)) if c else None

    def takes_at(self, table: str, pitch: int) -> list[Take]:
        if table == "pizz":
            return self.pizz_takes(pitch)
        out = {}
        for layer, _ in self.sus_layers:
            for st in self.OPEN:
                if self.string_ok(pitch, st):
                    for t in self.variants(pitch, layer, st):
                        out[t.name] = t
                    for t in self.sus:                      # the tremolo's second take
                        if t.layer == layer and t.var == st and abs(t.key - pitch) == 1 and not t.d.get("open"):
                            out[t.name] = t
        return list(out.values())


INSTRUMENTS = {"cello_solo": lambda **kw: CelloSolo(**kw), "viola_solo": lambda **kw: ViolaSolo(**kw)}
