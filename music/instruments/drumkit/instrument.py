"""Drum kits: a big 1980s kit played with sticks (`drumkit`) or with brushes (`drumkit_brushes`), and a smaller
jazz kit played with sticks (`drumkit_jazz`). Key-mapped, unpitched.

    from core.registry import create
    kit = create("drumkit")
    audio = kit.render([NoteEvent(36, 0.0, 0.1, 104, "hit"), NoteEvent(42, 0.0, 0.1, 80, "hit"),
                        NoteEvent(38, 0.5, 0.1, 108, "hit"), NoteEvent(49, 1.0, 1.5, 110, "choke")])

`drumkit` and `drumkit_brushes` are one kit: Karoryfer Big Rusty Drums (CC0), a large early-1980s kit: 24 in kick,
14 in snare, toms of 14, 15, 18 and 22 in, 14 in hi-hat, 22 in ride, 17 in crash, 18 in china, two cymbals with
rivets, a stack. The pedals (kick, hi-hat pedal, foot splash) and the sidestick are the same recordings in both.

`drumkit_jazz` is another kit in another room: Versilian Studios and Karoryfer, Virtuosity Drums (CC0): an open
kick, a snare recorded in 36 dynamics (and with flams, buzz strokes and rolls), a rack and a floor tom, hi-hat,
ride, flat ride and a crash, on close microphones, overheads and a room pair (drumkit_jazz_prep.py). It has
drumkit's key map wherever the sounds correspond, so a part written for one kit plays on the other, and its own
sounds on keys 67 to 80.

The key map follows General MIDI where the kit has the sound (kick 36, sidestick 37, snare 38, rimshot 40, toms
41 43 45 47 48 50, closed hat 42, pedal 44, open hat 46, crash 49, ride 51, china 52, bell 53, splash 55, second
crash 57) and puts the rest above it (60 to 66: the hi-hat between closed and open, the foot splash, a second
ride, the stack). `describe()["keymap"]` names every key; README.md has the tables.

Articulations
  hit     one stroke; it rings out (the duration is ignored). Velocity sets the level AND which recorded takes
          are used (see drumkit_engine.Pool).
  choke   cymbals: a hit that a hand damps at the event's END. On a `hit`, params {"choke": seconds} does the
          same that many seconds after the stroke ({"choke": true}: at the event's end). A choke also damps the
          strokes still ringing on that cymbal.
  roll    sticks, snare 38: a closed (buzz) roll for the event's duration, built from single strokes and their
          rebounds; it follows velocity x expr, so a crescendo is written with expr.
          brushes, snare 38: the brush fluttered on the head (a recording), same rules.
          jazz, snare 38 and 73 (wires off): the recorded rolls (five dynamics), same rules: a press roll is a
          short one, a long crescendo moves through the recordings.
  swish   brushes, snare 38 and floor tom 43: one sweep of the brush for the event's duration (rises, then
          falls; with expr the level follows expr instead). A new swish on the same drum takes over smoothly.
The hi-hat is one instrument: a stroke on a more closed hat, or the pedal, stops what is still ringing.
Options: create("drumkit", perspective="drummer") turns the picture round (default: seen from the audience).
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

_HERE = Path(__file__).resolve().parent
for _p in (str(_HERE), str(_HERE.parents[1])):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import SR                                      # noqa: E402
from core.dsp import raised_cosine                       # noqa: E402
from core.events import NoteEvent                        # noqa: E402
from core.instrument import Instrument                   # noqa: E402

from drumkit_engine import (CEIL_DB, CHOKE_TAU, HAT_TAU, HEAD_TAU, JITTER_DB, KICK_TAU, REF_LUFS, ROLL_HOP,  # noqa: E402
                            VEL_TOP_DB, Plan, Stop, Voice, bus_limit, loop_texture, mix_voices, plan_cuts, pool,
                            recorded_roll, vel_db)
from drumkit_prep import PRE                             # noqa: E402

CREST_MARGIN_DB = 0.3      # room for the level scatter under the ceiling


def allowed_crest(level_lufs: float) -> float:
    """Peak minus momentary-max loudness a stroke may have at this level and still peak at the ceiling."""
    return float(np.round(4.0 * (CEIL_DB - CREST_MARGIN_DB - level_lufs)) / 4.0)


@dataclass(frozen=True)
class Key:
    name: str
    stroke: str               # the prepared stroke a `hit` plays
    drum: bool = False        # True: velocity 96 = REF_LUFS; False: the recorded relation to the kit's snare
    trim: float = 0.0         # dB on top: a short low drum sits lower instead of having its attack flattened
    group: str = ""           # "kick", "hat", or the cymbal it is struck on
    rank: float = 0.0         # hi-hat: how open (0 tight .. 5 open, 5.5 foot splash, -1 pedal)
    limit: int = 0            # most strokes of this kind ringing at once (the library player's limits)
    choke: bool = False       # a hand can damp it
    roll: str = ""            # "strokes" or the prepared recording a roll plays
    swish: str = ""           # the prepared recording a swish plays

    @property
    def arts(self) -> tuple:
        return ("hit",) + (("choke",) if self.choke else ()) + (("roll",) if self.roll else ()) \
            + (("swish",) if self.swish else ())


def _cym(name: str, stroke: str, group: str, limit: int) -> Key:
    return Key(name, stroke, group=group, limit=limit, choke=True)


# The CONTRACT wants a drum at -20 +-2 LUFS at velocity 96 AND a peak under -3 dBFS at velocity 127. A short, damped
# low drum has too much crest for both (kick: 18.5 dB between peak and momentary loudness; 14.5 dB would be allowed):
# holding both numbers took 9.9 dB of limiting on the kick's attack and 6.5 dB on the 22 in tom (measured). So these
# drums sit lower instead, by just enough that the four loudest takes need no more than 3 dB at velocity 127:
KICK_DB, KICK_OPEN_DB, TOM22_DB, TOM18_DB = -2.5, -2.0, -3.0, -1.0
# (the library's own mix has them at -2.0, -3.8, -2.5 and +0.2 dB re the snare: peak-matched, as an engineer would)
BRUSH_KIT_DB = -1.0           # the brush kit as a whole: its tap would need 5.6 dB at velocity 127; with -1 dB: 4.1 dB


def _shared(kit_db: float) -> dict:
    """The pedals and the sidestick: the same recordings in both kits; the kicks at the same level in both."""
    return {
        35: Key("kick, undamped (long boom)", "kick_open", drum=True, trim=KICK_OPEN_DB - kit_db, group="kick_open"),
        36: Key("kick", "kick", drum=True, trim=KICK_DB - kit_db, group="kick"),
        37: Key("sidestick (stick laid on the head, rim struck)", "sidestick"),
        44: Key("hi-hat pedal (chik)", "hat_pedal", group="hat", rank=-1.0),
        64: Key("hi-hat foot splash (pedal closed and let go)", "hat_splash", group="hat", rank=5.5, limit=2),
    }


KEYS_STICKS = {
    **_shared(0.0),
    38: Key("snare, centre", "snare", drum=True, roll="strokes"),
    39: Key("snare, off-centre near the edge (thinner, more ring)", "snare_edge"),
    40: Key("snare rimshot", "rimshot"),
    41: Key("floor tom 22 in (lowest)", "tom22", drum=True, trim=TOM22_DB),
    42: Key("hi-hat closed tight", "hat_tight", group="hat", rank=0.0),
    43: Key("floor tom 18 in", "tom18", drum=True, trim=TOM18_DB),
    45: Key("rack tom 15 in", "tom15", drum=True),
    46: Key("hi-hat open", "hat_open", group="hat", rank=5.0, limit=4),
    47: Key("rack tom 15 in (the same drum as 45)", "tom15", drum=True),
    48: Key("rack tom 14 in", "tom14", drum=True),
    49: _cym("crash 17 in", "crash", "crash", 4),
    50: Key("rack tom 14 in (the same drum as 48)", "tom14", drum=True),
    51: _cym("ride 22 in, bow", "ride", "ride", 5),
    52: _cym("china 18 in", "china", "china", 4),
    53: _cym("ride bell", "ride_bell", "ride", 4),
    55: _cym("splash (the crash tuned up a fifth: smaller, shorter; the kit has no splash cymbal)", "splash", "splash", 4),
    57: _cym("second crash 17 in, with rivets (sizzle)", "sizzle_crash", "sizzle_crash", 6),
    59: _cym("ride crashed on its edge (a big dark crash)", "ride_edge", "ride", 6),
    60: Key("hi-hat closed (a little looser than 42)", "hat_closed", group="hat", rank=1.0),
    61: Key("hi-hat loosely closed (sizzling)", "hat_loose", group="hat", rank=2.0),
    62: Key("hi-hat quarter open", "hat_quarter", group="hat", rank=3.0),
    63: Key("hi-hat half open", "hat_half", group="hat", rank=4.0, limit=4),
    65: _cym("second ride 19 in, with rivets (sizzle), bow", "sizzle_ride", "sizzle_ride", 5),
    66: Key("cymbal stack (short, trashy accent)", "stack", group="stack"),
}

KEYS_BRUSHES = {
    **_shared(BRUSH_KIT_DB),
    38: Key("snare, brush tap", "b_snare", drum=True, roll="b_flutter_snare", swish="b_stir_snare"),
    39: Key("snare, brush dig (pressed into the head, stays down)", "b_dig"),
    41: Key("floor tom 22 in (lowest), brush", "b_tom22", drum=True),
    42: Key("hi-hat closed tight, brush", "b_hat_tight", group="hat", rank=0.0),
    43: Key("floor tom 18 in, brush", "b_tom18", drum=True, swish="b_stir_tom18"),
    45: Key("rack tom 15 in, brush", "b_tom15", drum=True),
    46: Key("hi-hat open, brush", "b_hat_open", group="hat", rank=5.0, limit=4),
    47: Key("rack tom 15 in, brush (the same drum as 45)", "b_tom15", drum=True),
    48: Key("rack tom 14 in, brush", "b_tom14", drum=True),
    49: _cym("crash 17 in, brush on the bow (soft)", "b_crash", "crash", 4),
    50: Key("rack tom 14 in, brush (the same drum as 48)", "b_tom14", drum=True),
    51: _cym("ride 22 in, brush", "b_ride", "ride", 5),
    52: _cym("china 18 in, brush", "b_china", "china", 4),
    57: _cym("second crash 17 in with rivets, brush", "b_sizzle_crash", "sizzle_crash", 4),
    60: Key("hi-hat closed, brush (a little looser than 42)", "b_hat_closed", group="hat", rank=1.0),
    61: Key("hi-hat loosely closed, brush", "b_hat_loose", group="hat", rank=2.0),
    62: Key("hi-hat quarter open, brush", "b_hat_quarter", group="hat", rank=3.0),
    63: Key("hi-hat half open, brush", "b_hat_half", group="hat", rank=4.0, limit=4),
    65: _cym("second ride 19 in with rivets, brush", "b_sizzle_ride", "sizzle_ride", 5),
}


def _hat(name: str, stroke: str, rank: float, limit: int = 0) -> Key:
    return Key(name, stroke, group="hat", rank=rank, limit=limit)


# The jazz kit. Keys 35 to 65 are drumkit's wherever this kit has the sound; where it has fewer pieces a key plays
# the piece that stands for it (two toms on six keys; four hi-hat openings on drumkit's six keys, each on the key
# whose opening rings as long: README "drumkit_jazz: the key map"). No china (52) and no stack (66): refused.
# No drum of this kit sits under the others: its open kick and its toms have 13 to 14 dB between peak and loudness
# (Big Rusty's damped kick: 18.5 dB) and need no headroom limiting to speak of. The snare's hardest takes have 17 dB
# and would lose 4.2 dB at velocity 127 on the reference level, so the kit as a whole is set 0.75 dB lower (the
# brush kit: 1 dB): the snare's four loudest takes then lose 2.5 dB, and the drums stay inside the CONTRACT's window.
JAZZ_KIT_DB = -0.75
KEYS_JAZZ = {
    35: Key("kick with the snare's wires off (the same drum without their answer)", "j_kick_off", drum=True, group="kick"),
    36: Key("kick, open (a jazz kick rings; the snare's wires answer it, as in the room)", "j_kick", drum=True, group="kick"),
    37: Key("cross-stick (stick laid on the head, rim struck)", "j_cross"),
    38: Key("snare, centre", "j_snare", drum=True, roll="j_roll"),
    39: Key("snare, off-centre (thinner, more ring)", "j_snare_off"),
    40: Key("snare rimshot", "j_rimshot"),
    41: Key("floor tom", "j_tom_lo", drum=True, group="tom_lo"),
    42: _hat("hi-hat closed", "j_hat_closed", 0.0),
    43: Key("floor tom (the same drum as 41)", "j_tom_lo", drum=True, group="tom_lo"),
    44: _hat("hi-hat pedal (chick)", "j_hat_pedal", -1.0),
    45: Key("rack tom (the same drum as 48)", "j_tom_hi", drum=True, group="tom_hi"),
    46: _hat("hi-hat open", "j_hat_open", 5.0, 4),
    47: Key("rack tom (the same drum as 48)", "j_tom_hi", drum=True, group="tom_hi"),
    48: Key("rack tom", "j_tom_hi", drum=True, group="tom_hi"),
    49: _cym("crash", "j_crash", "crash", 4),
    50: Key("rack tom (the same drum as 48)", "j_tom_hi", drum=True, group="tom_hi"),
    51: _cym("ride, bow", "j_ride", "ride", 5),
    53: _cym("ride bell", "j_ride_bell", "ride", 4),
    55: _cym("splash (the crash tuned up a fifth: smaller, shorter; the kit has no splash cymbal)", "j_splash", "splash", 4),
    57: _cym("crash with a chain laid on it (sizzle; the same cymbal as 49)", "j_sizzle", "crash", 4),
    59: _cym("flat ride crashed on its edge (a dark crash; the same cymbal as 65)", "j_flat_crash", "flat", 4),
    60: _hat("hi-hat closed (the same as 42: this hat was recorded closed in one way)", "j_hat_closed", 0.0),
    61: _hat("hi-hat half open (the same as 62)", "j_hat_half", 3.0),
    62: _hat("hi-hat half open (it rings as long as drumkit's quarter open)", "j_hat_half", 3.0),
    63: _hat("hi-hat three-quarters open (it rings as long as drumkit's half open)", "j_hat_34", 4.0, 4),
    64: _hat("hi-hat foot splash (pedal closed and let go)", "j_hat_splash", 5.5, 2),
    65: _cym("flat ride (a second ride without a bell), bow", "j_flat", "flat", 5),
    # ---- what only this kit has
    67: Key("snare flam (a recording: the grace note sounds before the event, the main stroke on it)", "j_flam"),
    68: Key("snare buzz stroke (the stick pressed into the head: a very short roll)", "j_buzz"),
    69: Key("snare, hand-muted (the other hand lies on the head: a dead stroke)", "j_muted"),
    70: Key("snare, half-muted", "j_half"),
    71: Key("stick shot (one stick strikes the other, which rests on the head)", "j_stickshot"),
    72: Key("stick shot in the cross-stick position", "j_stickshot2"),
    73: Key("snare with the wires off, centre", "j_wo", roll="j_wo_roll"),
    74: Key("snare with the wires off, off-centre", "j_wo_off"),
    75: Key("rack tom, off-centre", "j_tom_hi_off", group="tom_hi"),
    76: Key("floor tom, off-centre", "j_tom_lo_off", group="tom_lo"),
    77: Key("floor tom rimshot", "j_tom_lo_rim", group="tom_lo"),
    78: Key("floor tom rim click (stick laid on the head, rim struck)", "j_tom_lo_cross", group="tom_lo"),
    79: Key("floor tom, hand-muted", "j_tom_lo_muted", group="tom_lo"),
    80: Key("floor tom, half-muted", "j_tom_lo_half", group="tom_lo"),
}


def _public(keys: dict) -> dict:
    return {k: {"name": v.name, "arts": list(v.arts)} for k, v in sorted(keys.items())}


class _Kit(Instrument):
    family = "percussion"
    unpitched = True
    max_polyphony = 8             # two hands, two feet, and notes held for a choke, a roll or a swish
    tail = 8.0                    # the longest prepared stroke (crash, ride edge)
    KEYS: dict = {}
    KEYMAP: dict = {}
    ANCHOR = ""                   # the stroke whose hardest takes define the kit's level
    KIT_DB = 0.0                  # the whole kit re REF_LUFS

    # the stick roll (README "The roll"): rate and rebound spacing measured on a recorded closed roll
    ROLL_HAND_RATE = 17.4         # strokes per second, both hands together (each hand 8.7)
    ROLL_BOUNCES = ((0.012, 0.80), (0.024, 0.66), (0.036, 0.55), (0.047, 0.46))   # (s after the stroke, velocity factor)
    ROLL_HANDS = (1.0, 0.86)      # the weaker hand: a faint pulse at half the stroke rate, as in the recording
    ROLL_VSCALE = 0.51            # stroke velocity re the written dynamic: 87 impacts a second add up, so the steady
                                  # roll sits 0.5 to 1.1 dB under a hit of the same velocity (measured)
    ROLL_DAMP_TAU = 0.020         # s: one head: a new impact takes the ring of the earlier ones away
    ROLL_JITTER = 0.0015          # s, 1 sigma of a stroke's timing
    SWISH_TAIL = 0.5              # the sweep runs out over this share of its length after the event (0.1-0.6 s)

    def __init__(self, **options):
        super().__init__(**options)
        persp = options.get("perspective", "audience")
        if persp not in ("audience", "drummer"):
            raise ValueError(f"{self.id}: perspective must be 'audience' or 'drummer', not {persp!r}")
        self.flip = persp == "drummer"
        self.last_gain_reduction_db = 0.0
        self.last_limited_share = 0.0

    # ---- validation ------------------------------------------------------------------------------------
    def problems(self, notes: list[NoteEvent]) -> list[str]:
        out = super().problems(notes)
        for e in notes:
            k = int(round(e.pitch))
            if abs(e.pitch - k) > 1e-9 or k not in self.KEYS:
                out.append(f"{self.id}: key {e.pitch} is not mapped (keys {sorted(self.KEYS)}) at t={e.start:.2f}")
            elif e.articulation not in self.KEYS[k].arts:
                out.append(f"{self.id}: key {k} ({self.KEYS[k].name}) has no '{e.articulation}' "
                           f"(has {list(self.KEYS[k].arts)}) at t={e.start:.2f}")
        return out

    def describe(self) -> dict:
        d = super().describe()
        d["keymap"] = {k: {"name": v["name"], "articulations": list(v["arts"])} for k, v in self.KEYMAP.items()}
        return d

    # ---- levels ----------------------------------------------------------------------------------------
    def offset_db(self, key: Key, stroke: str | None = None) -> float:
        """Level of a stroke at velocity 96 relative to REF_LUFS: the kit's level, the key's trim, and for
        everything that is not a drum what the recordings say about it relative to the snare (both played as
        hard as recorded, in the library player's microphone mix)."""
        base = self.KIT_DB + key.trim + (0.0 if key.drum else pool(key.stroke).top - pool(self.ANCHOR).top)
        if stroke and stroke != key.stroke:                 # a roll or swish: relative to the key's own hit
            base += pool(stroke).top - pool(key.stroke).top
        return base

    def level_lufs(self, k: int, vel: float) -> float:
        """Momentary-max loudness a `hit` on key k aims at."""
        return REF_LUFS + self.offset_db(self.KEYS[k]) + float(vel_db(vel))

    # ---- strokes ---------------------------------------------------------------------------------------
    def _stroke(self, plan: Plan, key: Key, start: int, vel: float, rng, group: str | None = None) -> Voice:
        p = pool(key.stroke)
        i = p.pick(p.natural(vel), rng, plan.state)
        jit = float(np.clip(rng.normal(0.0, JITTER_DB), -2 * JITTER_DB, 2 * JITTER_DB))
        off = self.offset_db(key)
        # headroom: the crest this stroke may keep to peak at CEIL_DB (in quarter-dB steps, so a take is solved a
        # few times at most); soft and medium strokes are far under it and stay untouched
        level = REF_LUFS + off + float(vel_db(vel))
        cap, lufs = p.capped(i, allowed_crest(level))
        g_db = level + jit - lufs
        lead = p.entries[i].get("lead", 0)                  # a recorded flam: its grace note sounds before the event
        v = Voice(start - lead, p.audio(i), 10.0 ** (g_db / 20.0), cap=cap, ceil=10.0 ** (CEIL_DB / 20.0),
                  group=key.group if group is None else group, stroke=key.stroke, rank=key.rank, limit=key.limit)
        plan.voices.append(v)
        plan.state.setdefault("takes", []).append((key.stroke, i))
        return v

    def _hit(self, plan: Plan, key: Key, e: NoteEvent, rng) -> None:
        s = int(round(e.start * SR))
        self._stroke(plan, key, s, float(e.velocity), rng)
        if key.group == "hat" and key.rank < 5.0:           # a more closed stroke, or the pedal, stops the rest
            plan.stops.append(Stop(s, "hat", below=key.rank if key.rank >= 0 else -1.0, tau_lo=HAT_TAU, tau_hi=HAT_TAU))
        elif key.group == "hat" and key.rank == 5.5:        # foot splash: the pedal closes first
            plan.stops.append(Stop(s, "hat", tau_lo=HAT_TAU, tau_hi=HAT_TAU))
        elif key.group in ("kick", "kick_open"):
            plan.stops.append(Stop(s, key.group, tau_lo=KICK_TAU, tau_hi=KICK_TAU))
        elif key.group in ("tom_hi", "tom_lo"):             # the jazz kit's toms ring long: a stroke re-strikes the head
            plan.stops.append(Stop(s, key.group, tau_lo=HEAD_TAU, tau_hi=HEAD_TAU))
        ch = e.params.get("choke") if e.params else None
        if key.choke and (e.articulation == "choke" or ch):
            after = e.duration if (e.articulation == "choke" and not ch) or ch is True else float(ch)
            at = s + max(int(0.01 * SR), int(round(after * SR)))
            plan.stops.append(Stop(at, key.group, tau_lo=CHOKE_TAU[0], tau_hi=CHOKE_TAU[1], before=at + 1))

    def _stick_roll(self, plan: Plan, key: Key, k: int, e: NoteEvent, rng) -> None:
        s0 = int(round(e.start * SR))
        period = 1.0 / self.ROLL_HAND_RATE
        group = f"roll{k}"
        t, i = 0.0, 0

        def impact(at: float, vel: float) -> None:
            s = s0 + int(round(at * SR))
            self._stroke(plan, key, s, vel, rng, group)
            if self.ROLL_DAMP_TAU > 0:                    # one head: a new stroke takes over from the last ones
                plan.stops.append(Stop(s, group, tau_lo=self.ROLL_DAMP_TAU, tau_hi=self.ROLL_DAMP_TAU))

        while t < e.duration - 0.012 or i == 0:
            dyn = float(np.clip(e.dynamic_at(t), 0.0, 1.0))
            hand = self.ROLL_HANDS[i % 2]
            v = float(np.clip(127.0 * dyn * self.ROLL_VSCALE * hand * (1.0 + rng.normal(0.0, 0.03)), 1.0, 127.0))
            jit = 0.0 if i == 0 else float(np.clip(rng.normal(0.0, self.ROLL_JITTER), -2 * self.ROLL_JITTER, 2 * self.ROLL_JITTER))
            impact(max(0.0, t + jit), v)
            for dt, f in self.ROLL_BOUNCES:
                tb = t + jit + dt * rng.uniform(0.9, 1.1)
                if tb < e.duration:
                    impact(tb, float(np.clip(v * f * (1.0 + rng.normal(0.0, 0.05)), 1.0, 127.0)))
            t += period
            i += 1

    def _loop(self, plan: Plan, key: Key, e: NoteEvent, rng, stroke: str, shape: np.ndarray | None, tail: float,
              group: str) -> None:
        """A stretch of continuous brush noise under a level curve: `shape` (0..1 over the event) or the
        event's own velocity x expr."""
        s = int(round(e.start * SR))
        n_d = max(1, int(round(e.duration * SR)))
        n_t = int(tail * SR)
        p = pool(stroke)
        if shape is None or e.expr:
            t = np.arange(n_d) / SR
            v = np.maximum(127.0 * np.clip(np.asarray(e.dynamic_at(t), dtype=float), 0.0, 1.0), 1.0)
            v_ref = float(v.max())
            amp = 10.0 ** ((vel_db(v) - float(vel_db(v_ref))) / 20.0)
            k = min(n_d, int(0.03 * SR))
            amp[:k] *= raised_cosine(k, True)
        else:
            v_ref = float(e.velocity)
            amp = shape
        env = np.concatenate([amp, amp[-1] * raised_cosine(n_t, False)])
        i = p.pick(p.natural(v_ref), rng, plan.state)
        g_db = REF_LUFS + self.offset_db(key, stroke) + float(vel_db(v_ref)) - p.lufs[i]
        buf = loop_texture(p.audio(i), n_d + n_t, rng)
        plan.stops.append(Stop(s, group, tau_lo=0.08, tau_hi=0.08))       # a new sweep takes over from the last
        plan.voices.append(Voice(s + PRE, buf, 10.0 ** (g_db / 20.0), group=group, stroke=stroke, env=env,
                                 ceil=10.0 ** (CEIL_DB / 20.0)))

    def _swish(self, plan: Plan, key: Key, k: int, e: NoteEvent, rng) -> None:
        n_d = max(1, int(round(e.duration * SR)))
        a = int(np.clip(0.35 * e.duration, 0.05, 0.5) * SR)
        a = min(a, n_d)
        shape = np.empty(n_d)
        shape[:a] = np.sin(0.5 * np.pi * (np.arange(a) + 0.5) / a) ** 2
        m = n_d - a
        shape[a:] = 0.3 + 0.7 * np.cos(0.5 * np.pi * (np.arange(m) + 0.5) / max(m, 1)) ** 2
        tail = float(np.clip(self.SWISH_TAIL * e.duration, 0.1, 0.6))
        self._loop(plan, key, e, rng, key.swish, shape, tail, f"swish{k}")

    def _roll(self, plan: Plan, key: Key, k: int, e: NoteEvent, rng) -> None:
        if key.roll == "strokes":
            self._stick_roll(plan, key, k, e, rng)
        else:
            self._loop(plan, key, e, rng, key.roll, None, 0.15, f"swish{k}")

    # ---- render ----------------------------------------------------------------------------------------
    def render_notes(self, notes, n, rng):
        plan = Plan()
        for e in notes:
            k = int(round(e.pitch))
            key = self.KEYS[k]
            if e.articulation == "roll":
                self._roll(plan, key, k, e, rng)
            elif e.articulation == "swish":
                self._swish(plan, key, k, e, rng)
            else:
                self._hit(plan, key, e, rng)
        plan_cuts(plan.voices, plan.stops)
        out = np.zeros((n, 2), dtype=np.float64)
        mix_voices(out, plan.voices)
        out, self.last_gain_reduction_db, self.last_limited_share = bus_limit(out)
        self.last_voices = len(plan.voices)
        self.last_takes = plan.state.get("takes", [])      # [(stroke, take)] in playing order, for the tests
        self.last_rolls = plan.state.get("rolls", [])      # jazz: [(sample, recorded dynamic)] per roll, for the tests
        return out[:, ::-1] if self.flip else out


class Drumkit(_Kit):
    id = "drumkit"
    name = "Drum kit, sticks (Big Rusty Drums: 24 in kick, four toms, hi-hat, ride, crashes, china)"
    KEYS = KEYS_STICKS
    KEYMAP = _public(KEYS_STICKS)
    ANCHOR = "snare"
    ranges = {"hit": (35, 66), "choke": (49, 65), "roll": (38, 38)}


class DrumkitBrushes(_Kit):
    id = "drumkit_brushes"
    name = "Drum kit, brushes (the same kit: taps, sweeps and flutters; pedals as with sticks)"
    KEYS = KEYS_BRUSHES
    KEYMAP = _public(KEYS_BRUSHES)
    ANCHOR = "b_snare"
    KIT_DB = BRUSH_KIT_DB
    ranges = {"hit": (35, 65), "choke": (49, 65), "roll": (38, 38), "swish": (38, 43)}


class DrumkitJazz(_Kit):
    id = "drumkit_jazz"
    name = "Drum kit, jazz, sticks (Virtuosity Drums: open kick, snare in 36 dynamics, two toms, hi-hat, ride, flat ride, crash)"
    KEYS = KEYS_JAZZ
    KEYMAP = _public(KEYS_JAZZ)
    ANCHOR = "j_snare"
    KIT_DB = JAZZ_KIT_DB
    ranges = {"hit": (35, 80), "choke": (49, 65), "roll": (38, 73)}
    ROLL_RELEASE = 0.12           # s: the roll runs out after the event's end (the last buzz and the drum's ring)

    def roll_levels(self, key: Key, v) -> tuple[np.ndarray, np.ndarray]:
        """For roll dynamics v (as velocities): the loudness to look for among the recorded rolls, and the
        loudness to play it at. A roll keeps the level it was recorded at relative to a single stroke: its
        loudest recording is velocity 127, as the loudest takes of a hit are."""
        top = float(pool(key.roll).lufs[-1])
        natural = top + vel_db(v) - VEL_TOP_DB
        return natural, REF_LUFS + self.offset_db(key) + (top - pool(key.stroke).top) + vel_db(v)

    def _roll(self, plan: Plan, key: Key, k: int, e: NoteEvent, rng) -> None:
        """The recorded roll for the event's duration; it follows velocity x expr."""
        s = int(round(e.start * SR))
        n_d = max(1, int(round(e.duration * SR)))
        n_t = int(self.ROLL_RELEASE * SR)
        t = np.minimum(np.arange(0, n_d + n_t + ROLL_HOP, ROLL_HOP) / SR, e.duration)
        v = np.maximum(127.0 * np.clip(np.asarray(e.dynamic_at(t), dtype=float), 0.0, 1.0), 1.0)
        natural, target = self.roll_levels(key, v)
        buf, changes = recorded_roll(pool(key.roll), natural, target, n_d, n_t, rng)
        group = f"roll{k}"
        plan.stops.append(Stop(s, group, tau_lo=0.03, tau_hi=0.03))        # a new roll takes over from the last
        plan.voices.append(Voice(s, buf, 1.0, group=group, stroke=key.roll, ceil=10.0 ** (CEIL_DB / 20.0)))
        plan.state.setdefault("rolls", []).append(changes)


KEYMAP = {"drumkit": Drumkit.KEYMAP, "drumkit_brushes": DrumkitBrushes.KEYMAP, "drumkit_jazz": DrumkitJazz.KEYMAP}

INSTRUMENTS = {
    "drumkit": lambda **kw: Drumkit(**kw),
    "drumkit_brushes": lambda **kw: DrumkitBrushes(**kw),
    "drumkit_jazz": lambda **kw: DrumkitJazz(**kw),
}
