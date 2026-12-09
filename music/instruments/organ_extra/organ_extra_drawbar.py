"""organ_drawbar: a tonewheel organ in the manner of a Hammond, with its rotary speaker. Our own synthesis
(no samples); the parts are in organ_extra_tonewheel.py, the reasons and numbers in README.md.

Articulations: sustain, legato. `pitch` is the key (its 8' pitch), 36..96 = the manual's 61 keys.
params (per note; a named registration sets several at once, a param given beside it wins):
  registration  "default" | "full" | "jazz" | "gospel" | "flute"
  drawbars      nine digits 0..8 for 16' 5 1/3' 8' 4' 2 2/3' 2' 1 3/5' 1 1/3' 1', e.g. "88 8000 000" (or a list)
  percussion    "off" | "2nd" | "3rd"          perc_decay "fast" | "slow"      perc_volume "normal" | "soft"
  vibrato       "off" | "v1" "v2" "v3" | "c1" "c2" "c3"
  click         0..1 (key click; default 0.5)
  rotary        "slow" | "fast" | "stop" | "off", or [[seconds after the note's start, speed], ...]: the speaker
                is one for the whole instrument, so this switches it for every sounding note from that moment
  legato        bool, same as articulation "legato"
Velocity x expr is the swell pedal (level only): an organ key has no touch.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
from scipy.ndimage import uniform_filter1d

HERE = Path(__file__).resolve().parent
for _p in (str(HERE.parents[1]), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import SR  # noqa: E402
from core.events import NoteEvent  # noqa: E402
from core.instrument import Instrument  # noqa: E402

import organ_extra_common as C  # noqa: E402
import organ_extra_tonewheel as T  # noqa: E402

CAL_PATH = HERE / "calibration.json"

# ---- registrations ---------------------------------------------------------------------------------------
REGISTRATIONS = {
    "default": {"drawbars": "888000000"},                                # the three foundation drawbars
    "full": {"drawbars": "888888888"},                                   # full organ: every drawbar out
    "jazz": {"drawbars": "888000000", "percussion": "3rd", "perc_decay": "fast", "perc_volume": "soft",
             "vibrato": "c3"},                                           # the classic jazz setting
    "gospel": {"drawbars": "888000008", "vibrato": "c3"},                # foundation and the 1' on top, chorus
    "flute": {"drawbars": "008400000"},                                  # soft flute: 8' and a little 4'
}
DEFAULTS = {"registration": "default", "percussion": "off", "perc_decay": "fast", "perc_volume": "normal",
            "vibrato": "off", "click": 0.5, "rotary": "slow"}
VIBRATO_MODES = ("off", "v1", "v2", "v3", "c1", "c2", "c3")
ROTARY_ALIASES = {"chorale": "slow", "tremolo": "fast", "brake": "stop", "bypass": "off", "none": "off"}
ROTARY_MODES = ("slow", "fast", "stop", "off")
# ---- levels ----------------------------------------------------------------------------------------------
BASE = 0.057                  # raw scale of one drawbar at 8 before calibration
DRAWBAR_STEP_DB = 3.0         # one step of a drawbar
GAMMA = 1.75                  # swell pedal: level = (d / d at velocity 96) ** GAMMA, d = velocity/127 * expr
NIENTE_D = 0.06               # below this the level also fades to silence
# the passive mixing network: every key that is down loads the busbars a little more, so each added key lowers
# all of them. gain = (keys down) ** -KEY_COMPRESSION: 1.5 dB less for two keys, 3 for four, 5 for ten (our
# estimate of an effect that is described but that we have no measurement of)
KEY_COMPRESSION = 0.25
KEY_COMPRESSION_SMOOTH = 0.004   # s
CTRL = 64                     # control-rate block of the level curve (samples)
# ---- percussion (decay and level are estimates from descriptions of the circuit, see README) ---------------
PERC_SEMITONES = {"2nd": 12, "3rd": 19}
PERC_TAU = {"fast": 0.08, "slow": 0.35}          # s, amplitude falls by e in this time (-30 dB in 0.28 / 1.2 s)
PERC_LEVEL_DB = {"normal": 3.0, "soft": -3.0}    # re one drawbar at 8
PERC_DRAWBAR_CUT_DB = {"normal": -3.0, "soft": 0.0}   # "normal" turns the drawbars down
PERC_RECHARGE = 0.008         # s: the percussion recovers this fast once every key is up
PERC_CONTACT = 9              # the tenth contact gates the percussion tone
# ---- playing ---------------------------------------------------------------------------------------------
LEGATO_OVERLAP = 0.02         # s the previous key stays down under a slurred note
LEGATO_CLICK = 0.2            # a slurred note's key click, relative to its `click`
MIN_GATE = 0.02               # s


def parse_drawbars(v) -> np.ndarray:
    if isinstance(v, str):
        digits = [c for c in v if c.isdigit()]
    else:
        digits = list(v)
    if len(digits) != 9:
        raise ValueError(f"organ_drawbar: drawbars need nine values 0..8, got {v!r}")
    d = np.array([int(c) for c in digits], dtype=np.int64)
    if d.min() < 0 or d.max() > 8:
        raise ValueError(f"organ_drawbar: a drawbar goes from 0 to 8, got {v!r}")
    return d


def load_calibration() -> dict:
    try:
        return json.loads(CAL_PATH.read_text(encoding="utf-8")).get("organ_drawbar") or {}
    except (OSError, ValueError):
        return {}


class OrganDrawbar(Instrument):
    id = "organ_drawbar"
    name = "Drawbar organ (tonewheel, rotary speaker)"
    family = "keys"
    ranges = {"sustain": (36, 96), "legato": (36, 96)}
    max_polyphony = 10
    tail = 0.4

    def __init__(self, calibrated: bool = True, **options):
        super().__init__(**options)
        self.gen = T.Generator()
        self.defaults = dict(DEFAULTS)
        for k in DEFAULTS:
            if k in options:
                self.defaults[k] = options[k]
        if "drawbars" in options:
            self.defaults["drawbars"] = options["drawbars"]
        cal = load_calibration() if calibrated else {}
        self._cal_p = np.asarray(cal["pitch"], dtype=float) if cal else None
        self._cal_g = np.asarray(cal["gain_db"], dtype=float) if cal else None
        self.last_gain_reduction_db = 0.0
        self.last_rotor = {}

    # ---- settings ------------------------------------------------------------------------------------
    def settings(self, e: NoteEvent) -> dict:
        """What the organ is set to for this note: defaults, then the named registration, then the note's own
        params. Raises ValueError for a value the organ does not have."""
        p = e.params or {}
        reg = str(p.get("registration", self.defaults["registration"])).strip().lower()
        if reg not in REGISTRATIONS:
            raise ValueError(f"organ_drawbar: unknown registration {reg!r} (have {sorted(REGISTRATIONS)})")
        s = dict(self.defaults)
        if "registration" in p or "drawbars" not in s:
            s.update(REGISTRATIONS[reg])
        for k in ("drawbars", "percussion", "perc_decay", "perc_volume", "vibrato", "click"):
            if k in p:
                s[k] = p[k]
        s["drawbars"] = parse_drawbars(s["drawbars"])
        s["percussion"] = str(s["percussion"]).lower()
        s["vibrato"] = str(s["vibrato"]).lower()
        s["perc_decay"], s["perc_volume"] = str(s["perc_decay"]).lower(), str(s["perc_volume"]).lower()
        if s["percussion"] not in ("off", "2nd", "3rd"):
            raise ValueError(f"organ_drawbar: percussion is off, 2nd or 3rd, got {s['percussion']!r}")
        if s["vibrato"] not in VIBRATO_MODES:
            raise ValueError(f"organ_drawbar: vibrato is one of {VIBRATO_MODES}, got {s['vibrato']!r}")
        if s["perc_decay"] not in PERC_TAU or s["perc_volume"] not in PERC_LEVEL_DB:
            raise ValueError("organ_drawbar: perc_decay is fast or slow, perc_volume normal or soft")
        s["click"] = float(np.clip(float(s["click"]), 0.0, 1.0))
        return s

    @staticmethod
    def _rotary_mode(v) -> str:
        m = str(v).strip().lower()
        m = ROTARY_ALIASES.get(m, m)
        if m not in ROTARY_MODES:
            raise ValueError(f"organ_drawbar: rotary is one of {ROTARY_MODES}, got {v!r}")
        return m

    def rotary_plan(self, notes: list[NoteEvent]) -> list[tuple[float, str]]:
        """Every change of the speaker's speed in the notes, in time order. A note without `rotary` changes
        nothing; if no note says anything the instrument's default holds."""
        ch = []
        for e in notes:
            r = (e.params or {}).get("rotary")
            if r is None:
                continue
            if isinstance(r, str):
                ch.append((e.start, self._rotary_mode(r)))
            else:
                for t_rel, m in r:
                    ch.append((e.start + float(t_rel), self._rotary_mode(m)))
        ch.sort(key=lambda c: c[0])
        if not ch:
            ch = [(0.0, self._rotary_mode(self.defaults["rotary"]))]
        elif ch[0][0] > 0.0 and "rotary" in self.options:
            ch.insert(0, (0.0, self._rotary_mode(self.defaults["rotary"])))
        out = [ch[0]]
        for c in ch[1:]:
            if c[1] != out[-1][1]:
                out.append(c)
        return out

    def problems(self, notes: list[NoteEvent]) -> list[str]:
        out = super().problems(notes)
        for e in notes:
            try:
                self.settings(e)
                r = (e.params or {}).get("rotary")
                if r is not None:
                    for m in ([r] if isinstance(r, str) else [x[1] for x in r]):
                        self._rotary_mode(m)
            except (ValueError, TypeError, IndexError) as ex:
                out.append(f"{ex} at t={e.start:.2f}")
        return out

    def describe(self) -> dict:
        d = super().describe()
        d["registrations"] = {k: " ".join(("".join(str(c) for c in v["drawbars"])[a:b]) for a, b in ((0, 2), (2, 6), (6, 9)))
                              for k, v in REGISTRATIONS.items()}
        d["drawbars"] = list(T.DRAWBAR_FEET)
        return d

    # ---- levels --------------------------------------------------------------------------------------
    def cal_gain(self, pitch: float) -> float:
        if self._cal_p is None:
            return 1.0
        return float(10 ** (np.interp(pitch, self._cal_p, self._cal_g) / 20))

    @staticmethod
    def level(d: np.ndarray) -> np.ndarray:
        d = np.clip(d, 0.0, 1.0)
        return (np.maximum(d, 1e-4) / C.REF_DYN) ** GAMMA * np.clip(d / NIENTE_D, 0.0, 1.0) ** 2

    def _env(self, e: NoteEvent, s0: int, length: int) -> np.ndarray:
        """The swell pedal over the note's samples (expr held at its note-off value afterwards)."""
        nb = length // CTRL + 2
        ts = s0 + np.arange(nb) * CTRL
        tr = np.clip(ts / SR - e.start, 0.0, e.duration)
        if e.expr:
            pts = np.asarray(e.expr, dtype=float)
            ex = np.interp(tr, pts[:, 0], pts[:, 1])
        else:
            ex = np.ones(nb)
        g = self.level(float(e.velocity) / 127.0 * ex)
        return np.interp(s0 + np.arange(length), ts, g) * (self.cal_gain(e.pitch) * BASE)

    # ---- percussion ----------------------------------------------------------------------------------
    @staticmethod
    def percussion_plan(st: list[dict], gates: list[tuple[float, float]]) -> list:
        """Which notes hear the percussion and from which strike. The percussion is single-triggered: it strikes
        when a key goes down while every percussion key is up, and it recovers within a few milliseconds of the
        last key coming up. Notes that join while keys are held get what is left of the running decay.
        Returns per note None or (strike time s, strength 0..1, decay tau s, level)."""
        plan: list = [None] * len(st)
        busy_until = -1e9
        cur = None
        for i, s in enumerate(st):
            if s["percussion"] == "off":
                continue
            start, end = gates[i]
            gap = start - busy_until
            if cur is None or gap > 0.0:
                a = 1.0 if cur is None else 1.0 - math.exp(-gap / PERC_RECHARGE)
                cur = (start, a, PERC_TAU[s["perc_decay"]], 10 ** (PERC_LEVEL_DB[s["perc_volume"]] / 20))
            plan[i] = cur
            busy_until = max(busy_until, end)
        return plan

    @staticmethod
    def key_compression(gates: list[tuple[float, float]], n: int) -> np.ndarray:
        """Gain per sample from the number of keys down (smoothed over a few milliseconds)."""
        d = np.zeros(n + 1)
        for a, b in gates:
            d[min(n, max(0, int(round(a * SR))))] += 1.0
            d[min(n, max(0, int(round(b * SR))))] -= 1.0
        keys = np.cumsum(d)[:n]
        w = max(1, int(KEY_COMPRESSION_SMOOTH * SR))
        keys = uniform_filter1d(uniform_filter1d(keys, size=w, mode="nearest"), size=w, mode="nearest")
        return np.maximum(keys, 1.0) ** -KEY_COMPRESSION

    # ---- rendering -----------------------------------------------------------------------------------
    def _voices(self, pitch: int, drawbars: np.ndarray, scale: float, wheel_ph: np.ndarray):
        inc, ph, amp, con, wh = [], [], [], [], []
        for k in range(9):
            if drawbars[k] <= 0:
                continue
            a = scale * 10 ** (-DRAWBAR_STEP_DB * (8 - int(drawbars[k])) / 20)
            self._add(inc, ph, amp, con, wh, T.wheel_for(pitch, T.DRAWBAR_SEMITONES[k]), a, k, wheel_ph)
        return self._pack(inc, ph, amp, con, wh)

    def _add(self, inc, ph, amp, con, wh, w, a, contact, wheel_ph):
        G = self.gen
        for ww, aa in ((w, a), (T.partner(w), a * 10 ** (G.leak_db[w - 1] / 20))):
            if ww:
                inc.append(G.inc[ww - 1])
                ph.append(wheel_ph[ww - 1])
                amp.append(aa)
                con.append(contact)
                wh.append(ww - 1)

    @staticmethod
    def _pack(inc, ph, amp, con, wh):
        return (np.array(inc, dtype=np.float64), np.array(ph, dtype=np.float64), np.array(amp, dtype=np.float64),
                np.array(con, dtype=np.int64), np.array(wh, dtype=np.int64))

    def render_notes(self, notes, n, rng):
        G = self.gen
        wheel_ph = rng.random(T.N_WHEELS)                 # where every wheel stands at sample 0
        scan_ph = float(rng.random())
        rot_ph = (float(rng.random()), float(rng.random()))
        connected, extend = C.legato_links(notes)
        st = [self.settings(e) for e in notes]
        gates = [(e.start, e.start + max(MIN_GATE, e.duration + (LEGATO_OVERLAP if extend[i] else 0.0)))
                 for i, e in enumerate(notes)]
        perc = self.percussion_plan(st, gates)
        buses: dict[str, np.ndarray] = {}
        for i, e in enumerate(notes):
            u = rng.random(50)                            # a fixed number of draws per note
            s = st[i]
            click = s["click"] * (LEGATO_CLICK if connected[i] else 1.0)
            s0, e0, on, off = T.contact_edges(gates[i][0] * SR, gates[i][1] * SR, click, u, 10)
            length = e0 + T.EDGE_K - s0
            env = self._env(e, s0, length)
            bus = buses.get(s["vibrato"])
            if bus is None:
                bus = buses[s["vibrato"]] = np.zeros(n)
            pitch = int(round(e.pitch))
            db = s["drawbars"].copy()
            scale = 1.0
            if s["percussion"] != "off":
                db[8] = 0                                 # the 1' contact triggers the percussion instead
                scale = 10 ** (PERC_DRAWBAR_CUT_DB[s["perc_volume"]] / 20)
            v = self._voices(pitch, db, scale, wheel_ph)
            if len(v[0]):
                T.render_voices(bus, s0, length, env, on, off, *v, G.tables)
            if perc[i] is not None:
                t_strike, strength, tau, lvl = perc[i]
                t = (s0 + np.arange(length)) / SR
                penv = env * (strength * lvl) * np.exp(-np.maximum(t - t_strike, 0.0) / tau)
                lists = ([], [], [], [], [])
                self._add(*lists, T.wheel_for(pitch, PERC_SEMITONES[s["percussion"]]), 1.0, PERC_CONTACT, wheel_ph)
                T.render_voices(bus, s0, length, penv, on, off, *self._pack(*lists), G.tables)
        mono = np.zeros(n)
        for mode, bus in buses.items():
            mono += bus if mode == "off" else T.scanner_vibrato(bus, mode, scan_ph)
        if self.options.get("key_compression", True) and len(notes) > 1:
            mono *= self.key_compression(gates, n)
        plan = self.rotary_plan(notes)
        if all(m == "off" for _, m in plan):
            out = np.stack([mono, mono], axis=1)
            self.last_rotor = {}
        else:
            plan = [(t, "stop" if m == "off" else m) for t, m in plan]
            out, self.last_rotor = T.rotary(mono, plan, rot_ph)
        out, self.last_gain_reduction_db = C.safety_leveller(out)
        return out
