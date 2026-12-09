"""GRAVELUCK drums: taiko ensemble, concert bass drum (gran cassa), orchestral snare. Key-mapped (unpitched).

    from core.registry import create
    taiko = create("taiko"); audio = taiko.render([NoteEvent(36, 0.0, 0.5, 110, "hit")])

Key maps (CONTRACT section 4, fixed):
  taiko      36 o-daiko (hit, roll) | 38 chu-daiko centre (hit, roll) | 39 chu-daiko rim "ka" (hit)
             41 shime-daiko (hit, roll) | 43 ensemble hit: several drums at once (hit)
  bass_drum  35 gran cassa (hit, roll, choke)
  snare      38 snares on (hit, roll) | 40 rimshot (hit) | 37 snares off (hit, roll)

Event semantics: `hit` rings out naturally (duration ignored). `roll` lasts the event's duration, follows
velocity * expr (write crescendos with expr), then rings out. `choke` (bass drum) = hit, damped by hand at
the event end (~0.14 s). Params: none required. See README.md for sources, levels and measurements.
"""
from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

import numpy as np

_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE), str(_HERE.parents[1])):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import SR                                      # noqa: E402
from core.analysis import loudness_curve, lufs_momentary_max  # noqa: E402
from core.dsp import pan_stereo, release_curve                          # noqa: E402
from core.events import NoteEvent                        # noqa: E402

from drums_engine import (REF_LUFS, KeyedDrum, Layer, OneShotSet, Prep, RollLayer, SampleRoll,  # noqa: E402
                          cap_crest, prepare, stroke_times, vel_db)
from drums_synth import membrane_mode, resonator_bank, ring_roll  # noqa: E402

VSCO_GIANT = "VSCO 1 Percussion/drums/other/ethnic/giant"
VCSL_SM = "Membranophones/Struck Membranophones"


# ============================================================================================ helpers
class _Calibrated(KeyedDrum):
    """Per-key level trims, measured once per process on fixed-seed renders (deterministic): each key's
    velocity-96 hit lands on REF_LUFS + LEVEL_DB[key]; each roll's steady part on REF_LUFS + LEVEL_DB - 1."""
    LEVEL_DB: dict = {}
    ROLL_LEVEL_DB = -1.0

    def __init__(self, **options):
        super().__init__(**options)
        self._trim: dict = {}
        self._roll_trim: dict = {}
        self._calibrating = False

    def key_gain_db(self, key: int, vel) -> np.ndarray:
        return vel_db(vel) + self.LEVEL_DB.get(key, 0.0) + self._trim.get(key, 0.0)

    def calibrate(self) -> None:
        if self._trim or self._calibrating:
            return
        self._calibrating = True
        try:
            for k, spec in self.KEYMAP.items():
                if "hit" in spec["arts"]:
                    rng = np.random.default_rng(4242)
                    vals = []
                    for i in range(6):
                        buf, _ = self.render_event(NoteEvent(k, 0.0, 0.5, 96, "hit"), rng, {})
                        vals.append(lufs_momentary_max(buf))
                    self._trim[k] = REF_LUFS + self.LEVEL_DB.get(k, 0.0) - float(np.mean(vals))
            for k, spec in self.KEYMAP.items():
                if "roll" in spec["arts"]:
                    rng = np.random.default_rng(4343)
                    buf, _ = self.render_event(NoteEvent(k, 0.0, 4.0, 96, "roll"), rng, {})
                    _, lk = loudness_curve(buf[int(0.6 * SR): int(3.6 * SR)], 0.4, 0.05)
                    self._roll_trim[k] = (REF_LUFS + self.LEVEL_DB.get(k, 0.0) + self.ROLL_LEVEL_DB
                                          - float(np.median(lk)))
        finally:
            self._calibrating = False

    def render_notes(self, notes, n, rng):
        self.calibrate()
        return super().render_notes(notes, n, rng)

    def calibration(self) -> dict:
        self.calibrate()
        return {"hit_trim_db": {str(k): round(v, 3) for k, v in self._trim.items()},
                "roll_trim_db": {str(k): round(v, 3) for k, v in self._roll_trim.items()},
                "level_db": {str(k): v for k, v in self.LEVEL_DB.items()}}


def _stereo(m: np.ndarray) -> np.ndarray:
    return np.stack([m, m], axis=1)


def _add(a: np.ndarray, b: np.ndarray, off: int = 0) -> np.ndarray:
    n = max(len(a), len(b) + off)
    out = np.zeros((n, 2))
    out[: len(a)] += a
    out[off: off + len(b)] += b
    return out


@lru_cache(maxsize=64)
def _mode_lufs(f0: float, t60: float, bloom: float) -> float:
    """Momentary-max loudness of a unit-amplitude membrane mode (to set synth levels in LU, not amplitude)."""
    y = membrane_mode(int(2.0 * SR), f0, t60, 0.0, 0.08, 0.003, bloom)
    return lufs_momentary_max(_stereo(y))


def _mode(n: int, f0: float, t60: float, rel_db: float, glide: float = 0.0, glide_tau: float = 0.08,
          bloom: float = 0.0, nominal: tuple | None = None) -> np.ndarray:
    """A mode scaled so that, alone, it would sound at REF_LUFS + rel_db (the sample layers are normalised to
    REF_LUFS, so rel_db is the mode's loudness relative to the sample). The scale is computed for the
    nominal (f0, t60): random per-stroke variation then also varies the level a little, as in a real drum."""
    nf, nt = nominal if nominal else (f0, t60)
    amp = 10.0 ** ((REF_LUFS + rel_db - _mode_lufs(round(nf, 1), round(nt, 2), bloom)) / 20.0)
    return _stereo(amp * membrane_mode(n, f0, t60, glide, glide_tau, 0.003, bloom))


# ============================================================================================ taiko
def _stick_set(name: str, semis: float, hp: float, hp_order: int, max_len: float, detune) -> OneShotSet:
    """The VSCO 1 'giant ethnic drum' struck with sticks: 11 takes in 4 dynamic layers."""
    layers = [(26, ("ppp_1", "ppp_2", "pp_1")), (52, ("p_1", "mp_1")), (80, ("mf_1", "mf_2")),
              (110, ("f_1", "f_2", "fff_1"))]
    return OneShotSet(name, [Layer(v, tuple(Prep("vsco2ce", f"{VSCO_GIANT}/sticks/EthnicLargeSticks_hit_{s}.wav",
                                                  semis=semis, hp=hp, hp_order=hp_order, max_len=max_len,
                                                  fade_db=(-40.0, -62.0), max_crest=13.0) for s in names))
                             for v, names in layers], detune=detune, tilt_db=2.5, color_db=1.0, spread=8.0)


class Taiko(_Calibrated):
    id = "taiko"
    name = "Taiko ensemble (o-daiko, chu-daiko, shime-daiko, ka)"
    KEYMAP = {
        36: {"name": "o-daiko (big low drum, centre)", "arts": ["hit", "roll"]},
        38: {"name": "chu-daiko centre", "arts": ["hit", "roll"]},
        39: {"name": "chu-daiko rim click (ka)", "arts": ["hit"]},
        41: {"name": "shime-daiko (small, high, tight)", "arts": ["hit", "roll"]},
        43: {"name": "ensemble hit (several drums at once)", "arts": ["hit"]},
    }
    ranges = {"hit": (36, 43), "roll": (36, 41)}
    max_polyphony = 8
    tail = 3.0
    LEVEL_DB = {36: 0.0, 38: 0.0, 39: -8.0, 41: -1.0, 43: 0.0}
    KA_KNOCK = 0.8                # wood-body knock energy relative to the click (first 60 ms)
    CREST_DB = {36: 14.0, 38: 13.5, 39: 21.0, 41: 13.5, 43: 12.0}   # peak cap re the stroke's own loudness

    # o-daiko: giant drum -4 st (its (1,1) mode lands on F2 87.3 Hz); its own weak low mode is filtered and
    # replaced by a synthesised (0,1) mode on A1 = 55 Hz (ratio 1.59 = ideal membrane), long and gliding.
    O_SEMIS, O_SUB_HZ, O_SUB_T60, O_RING_HZ = -4.0, 55.0, 2.4, 87.3
    CHU_RING_HZ = 110.0           # chu-daiko at the take's own pitch: main mode A2

    def __init__(self, **options):
        super().__init__(**options)
        det = (-14.0, -5.0, 5.0, 14.0)
        self.o_shots = _stick_set("o", self.O_SEMIS, 72.0, 4, 2.9, det)
        self.chu_shots = _stick_set("chu", 0.0, 45.0, 2, 1.9, det)
        # the ensemble's second chu-daiko and second big drum are other drums: other sizes, other pitches
        # (identical pitches struck 4-20 ms apart would cancel or add at random: level wander between hits)
        self.chu2_shots = _stick_set("chu2", 1.5, 45.0, 2, 1.9, det)
        self.big2_shots = _stick_set("big2", self.O_SEMIS - 1.5, 72.0, 4, 2.9, det)
        self.ka_shots = OneShotSet("ka", [Layer(100, tuple(
            Prep("vsco2ce", f"{VSCO_GIANT}/EthnicLargeStick_rimshot_{i}.wav", hp=350.0, lp=10000.0, hold=0.006,
                 tau=0.03, max_len=0.35, fade_db=(-36.0, -60.0), max_crest=19.5) for i in (1, 2, 3)))],
            detune=(-40.0, -15.0, 10.0, 35.0), tilt_db=9.0, tilt_hz=2000.0, color_db=1.5)
        # shime: two small snares-off drums tuned to F4 (~349 Hz) and tightened. The Modern 1 snare's two
        # round robins per layer are near-identical takes (attack correlation 0.95), so the Legacy drum1's
        # 14 distinct snares-off strokes join the pool (each its own source group): no machine gun.
        sn = f"{VCSL_SM}/Snare Drum, Modern 1"
        lg = f"{VCSL_SM}/Legacy Snares/drum1"
        sh = dict(hp=160.0, hold=0.02, tau=0.07, max_len=0.7, fade_db=(-40.0, -62.0), max_crest=13.0)
        legacy = {30: ("ppp_rr1", "ppp_rr2", "ppp_rr3", "pp_rr1"), 64: ("mp_rr1", "mp_rr2", "mf_rr1"),
                  96: ("mf_rr2", "f_rr2", "f_rr3"), 122: ("ff_rr1", "fff_rr1", "fff_rr2", "fff_rr3")}
        shime_layers = []
        for v, k in ((30, 2), (64, 4), (96, 5), (122, 6)):
            preps = [Prep("vcsl", f"{sn}/Snare2_HitNS_v{k}_rr{r}_Mid.wav", semis=8.0, **sh) for r in (1, 2)]
            preps += [Prep("vcsl", f"{lg}/snare1_nosnare_{x}.wav", semis=10.2, **sh) for x in legacy[v]]
            shime_layers.append(Layer(v, tuple(preps), groups=("s2", "s2") + tuple(range(len(legacy[v])))))
        self.shime_shots = OneShotSet("shime", shime_layers, detune=(-12.0, -4.0, 4.0, 12.0), tilt_db=3.0,
                                      color_db=1.5, spread=8.0)

    # ---- single strokes (normalised: unity = REF_LUFS at v96 before the key gain) -----------------------
    def _o_hit(self, vel, rng, state, sub: bool = True) -> np.ndarray:
        y = self.o_shots.render(vel, rng, state)
        if not sub:
            return y
        d = min(vel, 127.0) / 127.0
        n = int(2.9 * SR)
        glide = 0.03 + 0.10 * d ** 1.5
        f0 = self.O_SUB_HZ * (1.0 + rng.normal(0.0, 0.003))
        t60 = self.O_SUB_T60 * rng.uniform(0.92, 1.08)
        boom = _mode(n, f0, t60, -1.0 + 2.0 * (1.0 - d), glide, 0.07,
                     nominal=(self.O_SUB_HZ, self.O_SUB_T60))
        ring = _mode(n, self.O_RING_HZ * (1.0 + rng.normal(0.0, 0.003)), 1.3, -9.0, glide * 0.5, 0.07, bloom=0.05,
                     nominal=(self.O_RING_HZ, 1.3))
        return _add(y, boom + ring)

    def _chu_hit(self, vel, rng, state) -> np.ndarray:
        y = self.chu_shots.render(vel, rng, state)
        d = min(vel, 127.0) / 127.0
        # the shell/air ring blooms (tau 0.1 s) while the head's own A2 mode fades: less overlap with the
        # take's mode, whose random phase relation made hit levels wander (RR std 0.62 -> 0.46 dB at v50)
        ring = _mode(int(1.9 * SR), self.CHU_RING_HZ * (1.0 + rng.normal(0.0, 0.003)), 1.0, -8.0,
                     0.02 + 0.04 * d, 0.07, bloom=0.10, nominal=(self.CHU_RING_HZ, 1.0))
        return _add(y, ring)

    def _ka_hit(self, vel, rng, state) -> np.ndarray:
        """Stick on the wooden rim: the recorded rim click plus the shell's few short bending modes
        (procedural 'knock', excited by the click itself). Knock energy re the click: KA_KNOCK x (1.3 - 0.6 d):
        a soft stroke is duller (more body, less click), a hard one cracks."""
        y = self.ka_shots.render(vel, rng, state)
        ne = int(0.003 * SR)
        exc = y[:ne].mean(axis=1) * np.hanning(ne)
        j = rng.uniform(0.96, 1.04)
        modes = [(620.0 * j, 0.030, 1.0), (1150.0 * j, 0.022, 0.7), (1780.0 * j, 0.015, 0.5), (2600.0 * j, 0.010, 0.3)]
        knock = resonator_bank(exc, modes, int(0.25 * SR))
        w = int(0.06 * SR)
        e_click = float(np.mean(y[:w] ** 2))
        e_knock = float(np.mean(knock[:w] ** 2)) + 1e-20
        ratio = self.KA_KNOCK * (1.3 - 0.6 * min(vel, 127.0) / 127.0)
        return _add(y, _stereo(knock * np.sqrt(ratio * e_click / e_knock)))

    def _shime_hit(self, vel, rng, state) -> np.ndarray:
        return self.shime_shots.render(vel, rng, state)

    def _stroke(self, key, vel, rng, state) -> np.ndarray:
        if key == 36:
            return self._o_hit(vel, rng, state)
        if key == 38:
            return self._chu_hit(vel, rng, state)
        if key == 39:
            return self._ka_hit(vel, rng, state)
        if key == 41:
            return self._shime_hit(vel, rng, state)
        raise KeyError(key)

    def _ensemble(self, vel, rng, state) -> np.ndarray:
        """Unison stroke of the group: o-daiko (centre, first, on the grid), shime, two chu-daiko (left and
        right) and a second big drum (no synth boom), 4..20 ms apart, panned across the stage."""
        comps = [(0.0, 0.0, 36, 1.0), (rng.uniform(0.004, 0.009), -0.35, 41, 0.72),
                 (rng.uniform(0.006, 0.011), -0.6, 38, 0.95), (rng.uniform(0.010, 0.016), 0.6, "chu2", 0.92),
                 (rng.uniform(0.013, 0.020), 0.25, "big2", 0.85)]
        out = np.zeros((int(3.0 * SR), 2))
        for dt, pan, key, vs in comps:
            v = float(np.clip(vel * vs * rng.uniform(0.98, 1.02), 1, 127))
            rel = float(vel_db(v) - vel_db(vel))
            if key == "big2":     # second big drum: the take only (one sub boom is enough for the group)
                y = self.big2_shots.render(v, rng, state) * 10 ** ((rel - 2.0) / 20)
            elif key == "chu2":
                y = self.chu2_shots.render(v, rng, state) * 10 ** (rel / 20)
            else:
                y = self._stroke(key, v, rng, state) * 10 ** ((rel + self.LEVEL_DB.get(key, 0.0)) / 20)
            if pan:
                y = pan_stereo(y, pan, 0.7)
            off = int(round(dt * SR))
            m = min(len(y), len(out) - off)
            out[off: off + m] += y[:m]
        return out

    # ---- rolls --------------------------------------------------------------------------------------------
    # strokes/s, stroke velocity scale, damping time constant of each stroke once the next one lands (the
    # stick and the new impact damp the previous vibration; also keeps overlapping same-pitch tails from
    # adding with random phases, which made the level wander), timing scatter (ms, 1 sigma)
    ROLL = {36: (10.5, 0.82, 0.30, 2.5), 38: (13.0, 0.85, 0.07, 1.8), 41: (18.0, 0.85, 0.0, 1.5)}

    def _roll(self, e: NoteEvent, rng, state) -> np.ndarray:
        key = int(e.pitch)
        rate, vscale, damp, jit = self.ROLL[key]
        times = stroke_times(e.duration, rate, rng, jit)
        n = int((e.duration + 2.9) * SR)
        out = np.zeros((n, 2))
        amps = []
        for i, t in enumerate(times):
            d = float(np.clip(e.dynamic_at(t), 0.0, 1.0))
            hand = 1.0 if i % 2 == 0 else 0.94
            v = float(np.clip(127.0 * d * vscale * hand * (1.0 + rng.normal(0.0, 0.025)), 1.0, 127.0))
            shots = {36: self.o_shots, 38: self.chu_shots, 41: self.shime_shots}[key]
            # detune kept small inside a roll: overlapping tails of the same mode would beat slowly
            y = shots.render(v, rng, state, color=0.5, sharp=4.0, attack_norm=True, detune_scale=0.3)
            if damp > 0:
                tt = np.arange(len(y)) / SR - 1.0 / rate
                y = y * np.where(tt < 0, 1.0, np.exp(-np.maximum(tt, 0) / damp))[:, None]
            g = 10.0 ** (float(vel_db(v)) / 20.0)
            amps.append(g)
            s = int(round(t * SR))
            m = min(len(y), n - s)
            out[s: s + m] += y[:m] * g
        if key == 36:    # one continuous membrane ring under the strokes (see drums_synth.ring_roll)
            f0, tau, rel = self.O_SUB_HZ, 0.45, -3.0
            ring = ring_roll(n, times, np.array(amps), f0, tau)
            ring_lufs = _mode_lufs(round(f0, 1), 2.4, 0.0)
            amp = 10.0 ** ((REF_LUFS + rel - ring_lufs) / 20.0) * 0.35
            out += _stereo(ring * amp)
        return out

    # ---- dispatch -----------------------------------------------------------------------------------------
    def render_event(self, e: NoteEvent, rng, state):
        key = int(round(e.pitch))
        if e.articulation == "roll":
            y = self._roll(e, rng, state)
            return y * 10.0 ** ((self.LEVEL_DB[key] + self._roll_trim.get(key, 0.0)) / 20.0), 0
        if key == 43:
            y = self._ensemble(e.velocity, rng, state)
        else:
            y = self._stroke(key, e.velocity, rng, state)
        y = cap_crest(y, self.CREST_DB[key])
        return y * 10.0 ** (float(self.key_gain_db(key, e.velocity)) / 20.0), 0


# ============================================================================================ bass drum
class BassDrum(_Calibrated):
    id = "bass_drum"
    name = "Concert bass drum (gran cassa)"
    KEYMAP = {35: {"name": "concert bass drum (gran cassa)", "arts": ["hit", "roll", "choke"]}}
    ranges = {"hit": (35, 35), "roll": (35, 35), "choke": (35, 35)}
    max_polyphony = 2
    tail = 6.0
    LEVEL_DB = {35: 0.0}
    CHOKE_S = 0.14

    def __init__(self, **options):
        super().__init__(**options)
        bd = f"{VCSL_SM}/Bass Drum 2"
        hit = lambda s: Prep("vcsl", f"{bd}/bassdrum_hit_{s}.wav", hp=25.0, hold=0.8, tau=2.6, max_len=5.8,
                             fade_db=(-40.0, -62.0), max_crest=13.5)
        # f and ff have one take each: they form one top layer with two round robins (ff a little brighter)
        self.shots = OneShotSet("bd", [Layer(28, (hit("pp1"), hit("pp2"))), Layer(56, (hit("mp1"), hit("mp2"))),
                                       Layer(82, (hit("mf1"), hit("mf2"))), Layer(114, (hit("f"), hit("ff")))],
                                detune=(-18.0, -6.0, 6.0, 18.0), tilt_db=2.0, tilt_hz=800.0, color_db=1.2, spread=12.0)
        roll = lambda s: RollLayer(0, Prep("vcsl", f"{bd}/bassdrum_roll_{s}.wav", hp=25.0, max_len=0,
                                           trim_tail=False),
                                   rel=Prep("vcsl", f"{bd}/bassdrum_roll_{s}_rel.wav", hp=25.0, hold=0.4,
                                            tau=2.2, max_len=5.6, fade_db=(-40.0, -62.0), pre_ms=0.0))
        layers = []
        for v, s in ((30, "pp"), (58, "mp"), (84, "mf"), (118, "ff")):
            L = roll(s)
            L.vel = v
            layers.append(L)
        self.roller = SampleRoll("bd_roll", layers, seg=(0.6, 1.4), xfade=0.09, end_xfade=0.05, level_out=1.0, level_win=0.2)

    def render_event(self, e: NoteEvent, rng, state):
        key = 35
        if e.articulation == "roll":
            y = self.roller.render(e, rng, lambda v: vel_db(v), state)
            return y * 10.0 ** ((self.LEVEL_DB[key] + self._roll_trim.get(key, 0.0)) / 20.0), 0
        y = cap_crest(self.shots.render(e.velocity, rng, state), 13.5)
        if e.articulation == "choke":
            g = int(round(e.duration * SR))
            if g < len(y):
                r = min(len(y) - g, int(self.CHOKE_S * SR))
                y = y[: g + r].copy()
                y[g:] *= release_curve(r, 4.0)[:, None]
        return y * 10.0 ** (float(self.key_gain_db(key, e.velocity)) / 20.0), 0


# ============================================================================================ snare
class Snare(_Calibrated):
    id = "snare"
    name = "Orchestral snare drum"
    KEYMAP = {
        38: {"name": "snare, snares on", "arts": ["hit", "roll"]},
        40: {"name": "rimshot", "arts": ["hit"]},
        37: {"name": "snares off (field-drum / tom-like)", "arts": ["hit", "roll"]},
    }
    ranges = {"hit": (37, 40), "roll": (37, 38)}
    max_polyphony = 2
    tail = 1.5
    LEVEL_DB = {38: 0.0, 40: 0.0, 37: 0.0}
    CREST_DB = {38: 12.8, 40: 12.8, 37: 12.8}

    def __init__(self, **options):
        super().__init__(**options)
        s1 = f"{VCSL_SM}/Snare Drum, Modern 1"
        s3 = f"{VCSL_SM}/Snare Drum, Modern 3"
        det = (-8.0, -2.5, 2.5, 8.0)
        hp = lambda rel: Prep("vcsl", rel, hp=40.0, max_len=1.4, fade_db=(-40.0, -62.0), max_crest=13.5)
        self.sn = OneShotSet("sn", [Layer(v, tuple(hp(f"{s1}/Snare2_HitSN_v{k}_rr{r}_Mid.wav") for r in (1, 2)))
                                    for v, k in ((30, 3), (54, 5), (76, 6), (100, 7), (124, 9))], detune=det, tilt_db=2.5)
        # snares off: the Modern 1 rr1/rr2 takes are near-identical (attack correlation 0.95); the same drum's
        # VSCO 2 CE 'Sum' takes (same session, mic sum) differ (0.28) and alternate with them (source groups)
        sumv = {2: 1, 4: 3, 5: 5, 6: 6}
        self.ns = OneShotSet("ns", [Layer(v, tuple([hp(f"{s1}/Snare2_HitNS_v{k}_rr{r}_Mid.wav") for r in (1, 2)]
                                                   + [Prep("vsco2ce", f"Percussion/Snare2-HitNS_v{sumv[k]}_rr{r}_Sum.wav",
                                                           hp=40.0, max_len=1.4, fade_db=(-40.0, -62.0), max_crest=13.5)
                                                      for r in (1, 2)]), groups=("mid", "mid", "sum", "sum"))
                                    for v, k in ((30, 2), (64, 4), (96, 5), (122, 6))], detune=det, tilt_db=2.5, spread=8.0)
        self.rim = OneShotSet("rim", [Layer(v, tuple(hp(f"{s3}/Snare4_rimshot_v{k}_rr{r}_Mid.wav") for r in (1, 2)))
                                      for v, k in ((70, 2), (118, 4))], detune=det, tilt_db=3.0)
        rl = lambda v, f: RollLayer(v, Prep("vcsl", f"{s1}/{f}", hp=40.0, max_len=0, trim_tail=False))
        self.roll_sn = SampleRoll("sn_roll", [rl(36, "Snare2_rollSN_v2_rr1_Mid.wav"), rl(82, "Snare2_rollSN_v4_rr1_Mid.wav"),
                                              rl(116, "Snare2_rollSN_v5_rr2_Mid.wav")],
                                  max_end=self.tail - 0.1, start_shot=self.sn, start_db=-6.0, level_out=0.6)
        self.roll_ns = SampleRoll("ns_roll", [rl(30, "Snare2_rollNS_v2_rr1_Mid.wav"), rl(52, "Snare2_rollNS_v3_rr1_Mid.wav"),
                                              rl(80, "Snare2_rollNS_v4_rr1_Mid.wav"), rl(112, "Snare2_rollNS_v5_rr1_Mid.wav")],
                                  max_end=self.tail - 0.1, start_shot=self.ns, start_db=-6.0, level_out=1.0,
                                  level_win=0.15)

    def render_event(self, e: NoteEvent, rng, state):
        key = int(round(e.pitch))
        if e.articulation == "roll":
            roller = self.roll_sn if key == 38 else self.roll_ns
            y = roller.render(e, rng, lambda v: vel_db(v), state)
            return y * 10.0 ** ((self.LEVEL_DB[key] + self._roll_trim.get(key, 0.0)) / 20.0), 0
        shots = {38: self.sn, 37: self.ns, 40: self.rim}[key]
        y = cap_crest(shots.render(e.velocity, rng, state), self.CREST_DB[key])
        return y * 10.0 ** (float(self.key_gain_db(key, e.velocity)) / 20.0), 0


# ============================================================================================ export
KEYMAP = {"taiko": Taiko.KEYMAP, "bass_drum": BassDrum.KEYMAP, "snare": Snare.KEYMAP}

INSTRUMENTS = {
    "taiko": lambda **kw: Taiko(**kw),
    "bass_drum": lambda **kw: BassDrum(**kw),
    "snare": lambda **kw: Snare(**kw),
}
